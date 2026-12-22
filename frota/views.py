import json
import re
from decimal import Decimal, ROUND_HALF_UP

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.db import transaction
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Q
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.db.models.deletion import ProtectedError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_GET, require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from .forms import (
    EnderecoForm, EnderecoFormSet, MotoristaForm, PassageiroForm, RotaForm, VeiculoForm, ViagemForm,
)
from .models import Endereco, Motorista, Pacote, Passageiro, PontoRota, Rota, Veiculo, Viagem
from .views_pacotes import CadastroViagemComPacotes
from .forms_pacotes import ResultadoPacoteForm
from .services.pacotes import pode_registrar_resultado, registrar_resultado
from .services.roteamento import ErroRoteamento, calcular_percurso, coordenada_valida, coordenadas_endereco

def valor_campo(obj, campo):
    display = getattr(obj, f'get_{campo}_display', None)  
    valor = display() if display else getattr(obj, campo)
    if valor is True:
        return 'Sim'
    if valor is False:
        return 'Não'
    if valor is None or valor == '':
        return '—'
    return valor


class ContextoModelo:

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        meta = self.model._meta
        contexto['url_base'] = meta.model_name
        contexto['nome'] = meta.verbose_name
        contexto['nome_plural'] = meta.verbose_name_plural
        return contexto


class ListaBase(LoginRequiredMixin, ContextoModelo, ListView):
    template_name = 'frota/lista.html'
    paginate_by = 20    
    colunas = []        
    campos_busca = []   

    def get_queryset(self):
        queryset = super().get_queryset()
        self.q = self.request.GET.get('q', '').strip()
        if self.q and self.campos_busca:
            filtro = Q()
            for campo in self.campos_busca:
                filtro |= Q(**{f'{campo}__icontains': self.q})
            queryset = queryset.filter(filtro)
        return queryset

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['q'] = self.q
        contexto['status'] = ''
        contexto['cabecalhos'] = [titulo for _, titulo in self.colunas]
        contexto['linhas'] = [
            (obj, [valor_campo(obj, campo) for campo, _ in self.colunas])
            for obj in contexto['object_list']
        ]
        return contexto


class DetalheBase(LoginRequiredMixin, ContextoModelo, DetailView):
    template_name = 'frota/detalhe.html'
    campos_extra = []   
    campos_ocultos = ('id',)

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        obj = self.object
        dados = [
            (campo.verbose_name, valor_campo(obj, campo.name))
            for campo in obj._meta.fields if campo.name not in self.campos_ocultos
        ]
        dados += [(titulo, valor_campo(obj, campo)) for campo, titulo in self.campos_extra]
        contexto['dados'] = dados
        return contexto


class FormularioBase(LoginRequiredMixin, ContextoModelo, SuccessMessageMixin):
    template_name = 'frota/form.html'

    def get_success_url(self):
        return reverse(f'{self.model._meta.model_name}_lista')


class CriarBase(FormularioBase, CreateView):
    success_message = 'Registro criado com sucesso.'


class EditarBase(FormularioBase, UpdateView):
    success_message = 'Registro atualizado com sucesso.'


class CadastroComEnderecos:
    def get_enderecos(self):
        dados = self.request.POST if self.request.method == 'POST' else None
        return EnderecoFormSet(dados, instance=self.object, prefix='enderecos')

    def get_context_data(self, **kwargs):
        if 'enderecos' not in kwargs:
            kwargs['enderecos'] = self.get_enderecos()
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        enderecos = self.get_enderecos()
        if not enderecos.is_valid():
            return self.render_to_response(self.get_context_data(form=form, enderecos=enderecos))
        with transaction.atomic():
            resposta = super().form_valid(form)
            enderecos.instance = self.object
            enderecos.save()
            for endereco, campos in enderecos.changed_objects:
                if 'titulo' in campos:
                    PontoRota.objects.filter(endereco=endereco).update(nome=endereco.titulo)
                    Rota.objects.filter(endereco_origem=endereco).update(origem=endereco.titulo)
                    Rota.objects.filter(endereco_destino=endereco).update(destino=endereco.titulo)
        return resposta


class ExcluirBase(LoginRequiredMixin, ContextoModelo, DeleteView):
    template_name = 'frota/confirmar_exclusao.html'

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        url_base = self.model._meta.model_name
        try:
            with transaction.atomic():
                if isinstance(self.object, (Motorista, Passageiro)):
                    self.object.enderecos.filter(
                        pk__in=PontoRota.objects.values('endereco_id'),
                    ).update(content_type=None, object_id=None)
                self.object.delete()
        except ProtectedError as erro:
            possui_historico_gps = any(
                obj._meta.label_lower == 'rastreamento.historicoassociacaogps'
                for obj in erro.protected_objects
            )
            messages.error(
                request,
                'Não é possível excluir: existem vínculos GPS históricos. Inative-o pela edição.'
                if possui_historico_gps else
                'Não é possível excluir: existem viagens vinculadas a este registro. Inative-o pela edição.',
            )
            return redirect(f'{url_base}_detalhe', pk=self.object.pk)
        messages.success(request, 'Registro excluído com sucesso.')
        return redirect(f'{url_base}_lista')


# —————————————————————————————————————————————————————————————————————————————
# Rotas
# —————————————————————————————————————————————————————————————————————————————
class RotaLista(ListaBase):
    model = Rota
    colunas = [('nome', 'Nome'), ('origem', 'Origem'), ('destino', 'Destino'),
               ('distancia_km', 'Distância (km)'), ('ativa', 'Ativa')]
    campos_busca = ['nome', 'origem', 'destino']


def dados_endereco(endereco):
    return {
        'id': str(endereco.pk),
        **{campo: getattr(endereco, campo) for campo in EnderecoForm.Meta.fields},
    }


@require_GET
@login_required
def buscar_enderecos(request):
    termo = request.GET.get('q', '').strip()[:100]
    if len(termo) < 2:
        return JsonResponse({'enderecos': []})

    cep = termo.replace('-', '')
    if re.fullmatch(r'[0-9]{2,8}', cep) and len(cep) > 5:
        cep = f'{cep[:5]}-{cep[5:]}'
    limite = 15
    resultados = {}
    filtros = [('titulo', termo), ('logradouro', termo), ('cidade', termo)]
    if re.fullmatch(r'[0-9]{2,5}(?:-[0-9]{1,3})?', cep):
        filtros.insert(0, ('cep', cep))
    for campo, prefixo in filtros:
        lote = Endereco.objects.filter(**{f'{campo}__startswith': prefixo}).exclude(
            pk__in=resultados,
        ).order_by(campo, 'pk')[:limite - len(resultados)]
        resultados.update((endereco.pk, dados_endereco(endereco)) for endereco in lote)
        if len(resultados) == limite:
            break
    return JsonResponse({'enderecos': list(resultados.values())})


@require_POST
@login_required
def calcular_rota(request):
    try:
        dados = json.loads(request.body)
        pontos = dados.get('pontos') if isinstance(dados, dict) else None
        if not isinstance(pontos, list) or not all(
            ponto is None or coordenada_valida(ponto) for ponto in pontos
        ):
            raise ValueError
    except ValueError:
        return JsonResponse({'erro': 'Informe coordenadas válidas para calcular o percurso.'}, status=400)

    try:
        return JsonResponse(calcular_percurso(pontos))
    except ErroRoteamento as erro:
        return JsonResponse({'erro': str(erro)}, status=erro.status)


class RotaDetalhe(DetalheBase):
    model = Rota
    template_name = 'frota/rota_detalhe.html'
    campos_ocultos = (*DetalheBase.campos_ocultos, 'origem', 'destino', 'endereco_origem', 'endereco_destino')

    def get_queryset(self):
        return super().get_queryset().select_related('endereco_origem', 'endereco_destino')

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        pontos = self.object.pontos_percurso()
        contexto['pontos'] = pontos
        contexto['tem_localizacoes'] = any(
            ponto.endereco_id and ponto.endereco.latitude is not None
            for ponto in pontos
        )
        return contexto


class CadastroRota:
    model = Rota
    form_class = RotaForm
    template_name = 'frota/rota_form.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['endereco_form'] = EnderecoForm(prefix='ponto')
        try:
            pontos = json.loads(contexto['form']['percurso'].value())
        except (TypeError, ValueError):
            pontos = []
        ids = set()
        for ponto in pontos if isinstance(pontos, list) else []:
            endereco_id = str(ponto.get('endereco_id', '')) if isinstance(ponto, dict) else ''
            if re.fullmatch(r'[0-9]{1,19}', endereco_id) and int(endereco_id) <= 2**63 - 1:
                ids.add(int(endereco_id))
        contexto['enderecos_percurso'] = [
            dados_endereco(endereco) for endereco in Endereco.objects.filter(pk__in=ids)
        ]
        return contexto

    def form_valid(self, form):
        pontos = form.pontos_validados
        rota = form.instance
        if pontos is not None and rota.distancia_km is None:
            coordenadas = [coordenadas_endereco(endereco) for _, endereco in pontos]
            erro_calculo = None
            if all(coordenadas):
                try:
                    resultado = calcular_percurso(coordenadas)
                    total = resultado['distancia_total_m']
                    rota.distancia_km = (Decimal(str(total)) / 1000).quantize(
                        Decimal('0.1'), rounding=ROUND_HALF_UP,
                    )
                except ErroRoteamento as erro:
                    erro_calculo = str(erro)
            if rota.distancia_km is None:
                form.add_error(
                    'distancia_km',
                    erro_calculo or 'Marque a localização de todos os pontos ou informe a distância total.',
                )
                return self.form_invalid(form)

        with transaction.atomic():
            if rota.pk:
                Rota.objects.select_for_update().only('pk').get(pk=rota.pk)

            if pontos is None:
                if rota.pk and rota.pontos.count() > 2:
                    form.add_error('percurso', 'Use a lista de pontos para editar este percurso.')
                    return self.form_invalid(form)
                pontos = []
                for campo, nome in (('endereco_origem', rota.origem), ('endereco_destino', rota.destino)):
                    endereco = getattr(rota, campo)
                    if endereco is None:
                        latitude, longitude = form.pontos_marcados.get(campo, (None, None))
                        endereco = Endereco.objects.create(titulo=nome, latitude=latitude, longitude=longitude)
                    pontos.append((endereco.titulo, endereco))
            else:
                for _, endereco in pontos:
                    if endereco.pk is None:
                        endereco.save()
            rota.origem, rota.endereco_origem = pontos[0]
            rota.destino, rota.endereco_destino = pontos[-1]

            resposta = super().form_valid(form)
            rota.pontos.all().delete()
            PontoRota.objects.bulk_create([
                PontoRota(rota=rota, ordem=ordem, nome=nome, endereco=endereco)
                for ordem, (nome, endereco) in enumerate(pontos, start=1)
            ])
            return resposta


class RotaCriar(CadastroRota, CriarBase):
    pass


class RotaEditar(CadastroRota, EditarBase):
    pass


class RotaExcluir(ExcluirBase):
    model = Rota


# —————————————————————————————————————————————————————————————————————————————
# Motoristas
# ————————————————————————————————————————————————————————————————————————————
class MotoristaLista(ListaBase):
    model = Motorista
    colunas = [('nome', 'Nome'), ('cpf', 'CPF'), ('cnh_categoria', 'CNH'),
               ('cnh_validade', 'Validade da CNH'), ('ativo', 'Ativo')]
    campos_busca = ['nome', 'cpf', 'cnh_numero']


class MotoristaDetalhe(DetalheBase):
    model = Motorista


class MotoristaCriar(CadastroComEnderecos, CriarBase):
    model = Motorista
    form_class = MotoristaForm


class MotoristaEditar(CadastroComEnderecos, EditarBase):
    model = Motorista
    form_class = MotoristaForm


class MotoristaExcluir(ExcluirBase):
    model = Motorista


# —————————————————————————————————————————————————————————————————————————————
# Veículos
# —————————————————————————————————————————————————————————————————————————————
class VeiculoLista(ListaBase):
    model = Veiculo
    colunas = [('placa', 'Placa'), ('nome', 'Nome'), ('marca', 'Marca'), ('modelo', 'Modelo'),
               ('capacidade', 'Capacidade'), ('situacao', 'Situação')]
    campos_busca = ['placa', 'nome', 'marca', 'modelo']


class VeiculoDetalhe(DetalheBase):
    model = Veiculo


class VeiculoCriar(CriarBase):
    model = Veiculo
    form_class = VeiculoForm


class VeiculoEditar(EditarBase):
    model = Veiculo
    form_class = VeiculoForm


class VeiculoExcluir(ExcluirBase):
    model = Veiculo


# —————————————————————————————————————————————————————————————————————————————
# Passageiros
# —————————————————————————————————————————————————————————————————————————————
class PassageiroLista(ListaBase):
    model = Passageiro
    colunas = [('nome', 'Nome'), ('documento', 'CPF'),
               ('telefone', 'Telefone'), ('ativo', 'Ativo')]
    campos_busca = ['nome', 'documento']


class PassageiroDetalhe(DetalheBase):
    model = Passageiro
    template_name = 'frota/passageiro_detalhe.html'

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        enderecos = list(self.object.enderecos.all())
        contexto['enderecos'] = enderecos
        contexto['tem_localizacoes'] = any(
            endereco.latitude is not None and endereco.longitude is not None
            for endereco in enderecos
        )
        return contexto


class PassageiroCriar(CadastroComEnderecos, CriarBase):
    model = Passageiro
    form_class = PassageiroForm


class PassageiroEditar(CadastroComEnderecos, EditarBase):
    model = Passageiro
    form_class = PassageiroForm
    extra_context = {'enderecos_em_acordeao': True}


class PassageiroExcluir(ExcluirBase):
    model = Passageiro


# —————————————————————————————————————————————————————————————————————————————
# Viagens (agendamento)
# —————————————————————————————————————————————————————————————————————————————
class ViagemLista(ListaBase):
    model = Viagem
    colunas = [('data_hora_partida', 'Partida'), ('rota', 'Rota'), ('veiculo', 'Veículo'),
               ('motorista', 'Motorista'), ('total_passageiros', 'Passageiros'),
               ('status', 'Status')]
    campos_busca = ['rota__nome', 'veiculo__placa', 'motorista__nome']

    def get_queryset(self):
        queryset = super().get_queryset().select_related('rota', 'veiculo', 'motorista')
        queryset = queryset.prefetch_related('passageiros')
        self.status = self.request.GET.get('status', '')
        self.data_filtro = self.request.GET.get('data', '').strip()
        self.pendente = self.request.GET.get('pendente', '') == '1'
        self.rota_filtro = self.request.GET.get('rota', '').strip()
        if self.status in Viagem.Status.values:
            queryset = queryset.filter(status=self.status)
        if self.data_filtro:
            data = parse_date(self.data_filtro)
            if data:
                queryset = queryset.filter(data_hora_partida__date=data)
        if self.rota_filtro.isdecimal():
            queryset = queryset.filter(rota_id=int(self.rota_filtro))
        if self.pendente:
            queryset = queryset.filter(
                programacao_recorrente__isnull=False,
                status=Viagem.Status.AGENDADA,
                confirmado_em__isnull=True,
            )
        return queryset

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto['status'] = self.status
        contexto['status_choices'] = Viagem.Status.choices
        contexto['data_filtro'] = self.data_filtro
        contexto['rota_filtro'] = self.rota_filtro
        contexto['pendente'] = self.pendente
        contexto['rotas_filtro'] = Rota.objects.filter(ativa=True).order_by('nome')
        return contexto


class ViagemDetalhe(DetalheBase):
    model = Viagem
    template_name = 'frota/viagem_detalhe.html'
    campos_extra = [('passageiros_texto', 'Passageiros previstos'),
                    ('total_passageiros', 'Quantidade de passageiros previstos')]

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        if self.request.user.has_perm('frota.view_pacote'):
            autorizado = pode_registrar_resultado(self.request.user)
            pacotes = []
            for pacote in self.object.pacotes.select_related('viagem', 'resultado_por'):
                pode = (
                    autorizado and pacote.status == Pacote.Status.PENDENTE
                    and self.object.status in (Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO)
                )
                formulario = None
                if pacote.pk == kwargs.get('resultado_pacote_id'):
                    formulario = kwargs.get('resultado_form')
                elif pode:
                    formulario = ResultadoPacoteForm(auto_id=f'pacote-{pacote.pk}-%s')
                if formulario is not None and self.object.status == Viagem.Status.AGENDADA:
                    formulario.fields['resultado'].choices = [(Pacote.Status.CANCELADO, 'Cancelado')]
                pacotes.append({'pacote': pacote, 'form': formulario, 'pode_registrar': pode})
            contexto['pacotes_viagem'] = pacotes
        return contexto


class ViagemResultadoPacote(ViagemDetalhe):
    http_method_names = ['post']
    pk_url_kwarg = 'viagem_id'

    def post(self, request, viagem_id, pk):
        if not pode_registrar_resultado(request.user):
            raise PermissionDenied
        self.object = self.get_object()
        pacote = get_object_or_404(Pacote, pk=pk, viagem=self.object)
        form = ResultadoPacoteForm(request.POST, auto_id=f'pacote-{pacote.pk}-%s')
        if form.is_valid():
            try:
                registrar_resultado(
                    pacote_id=pk, viagem_id=viagem_id, usuario=request.user,
                    resultado=form.cleaned_data['resultado'],
                    recebido_por=form.cleaned_data['recebido_por'], motivo=form.cleaned_data['motivo'],
                )
            except ValidationError as exc:
                form.add_error(None, exc)
            else:
                messages.success(request, 'Resultado do pacote registrado.')
                return redirect('viagem_detalhe', pk=viagem_id)
        self.object.refresh_from_db()
        return self.render_to_response(
            self.get_context_data(resultado_pacote_id=pk, resultado_form=form), status=400,
        )


class ViagemCriar(CadastroViagemComPacotes, CriarBase):
    model = Viagem
    form_class = ViagemForm
    template_name = 'frota/viagem_form.html'


class ViagemEditar(CadastroViagemComPacotes, EditarBase):
    model = Viagem
    form_class = ViagemForm
    template_name = 'frota/viagem_form.html'

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.method == 'POST':
            return queryset.select_for_update()
        return queryset

    def dispatch(self, request, *args, **kwargs):
        if request.method == 'POST':
            with transaction.atomic():
                return self._dispatch_validado(request, *args, **kwargs)
        return self._dispatch_validado(request, *args, **kwargs)

    def _dispatch_validado(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            viagem = self.get_object()
            if viagem.programacao_recorrente_id and not request.user.is_staff:
                raise PermissionDenied('Apenas gestores podem alterar viagens recorrentes.')
            if viagem.status != Viagem.Status.AGENDADA or viagem.confirmado_em:
                messages.error(request, 'Somente viagens agendadas e ainda não confirmadas podem ser editadas.')
                return redirect('viagem_detalhe', pk=viagem.pk)
        return super().dispatch(request, *args, **kwargs)


class ViagemExcluir(ExcluirBase):
    model = Viagem

    def post(self, request, *args, **kwargs):
        with transaction.atomic():
            viagem = get_object_or_404(Viagem.objects.select_for_update(), pk=kwargs['pk'])
            if viagem.pacotes.exists():
                messages.error(request, 'Viagens com pacotes vinculados não podem ser excluídas. Remova os pacotes pendentes antes do início ou cancele a viagem.')
                return redirect('viagem_detalhe', pk=viagem.pk)
            if viagem.programacao_recorrente_id:
                messages.error(request, 'Viagens recorrentes devem ser canceladas, não excluídas. Histórico preservado.')
                return redirect('viagem_detalhe', pk=viagem.pk)
            return super().post(request, *args, **kwargs)



TRANSICOES = {
    'iniciar': ([Viagem.Status.AGENDADA], Viagem.Status.EM_ANDAMENTO),
    'concluir': ([Viagem.Status.EM_ANDAMENTO], Viagem.Status.CONCLUIDA),
    'cancelar': ([Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO], Viagem.Status.CANCELADA),
}


@login_required
@require_POST
def mudar_status(request, pk, acao):
    if acao not in TRANSICOES:
        raise Http404
    with transaction.atomic():
        viagem = get_object_or_404(Viagem.objects.select_for_update(), pk=pk)
        origens, destino = TRANSICOES[acao]
        # O mesmo bloqueio da viagem serializa transições e confirmações.
        tem_pacotes = viagem.pacotes.exists()
        if tem_pacotes and not pode_registrar_resultado(request.user):
            raise PermissionDenied
        pendentes = viagem.pacotes.filter(status=Pacote.Status.PENDENTE)
        if viagem.programacao_recorrente_id and not request.user.is_staff:
            raise PermissionDenied('Apenas gestores podem alterar viagens recorrentes.')

        if viagem.status not in origens:
            messages.error(
                request,
                f'Não é possível executar "{acao}" numa viagem {viagem.get_status_display().lower()}.',
            )
            return redirect('viagem_detalhe', pk=pk)

        if (destino == Viagem.Status.EM_ANDAMENTO
                and viagem.programacao_recorrente_id and not viagem.confirmado_em):
            messages.error(request, 'Confirme o motorista, o veículo e o embarque antes de iniciar.')
            return redirect('viagem_detalhe', pk=pk)

        if destino == Viagem.Status.CONCLUIDA and pendentes.exists():
            messages.error(request, 'Registre o resultado dos pacotes pendentes antes de concluir a viagem.')
            return redirect('viagem_detalhe', pk=pk)
        if (destino == Viagem.Status.EM_ANDAMENTO and tem_pacotes
                and not viagem.passageiros.exists() and not pendentes.exists()):
            messages.error(request, 'A viagem não possui passageiros nem pacotes pendentes.')
            return redirect('viagem_detalhe', pk=pk)

        veiculo = Veiculo.objects.select_for_update().get(pk=viagem.veiculo_id)
        agora = timezone.now()
        campos = ['status']
        if destino == Viagem.Status.EM_ANDAMENTO:
            if veiculo.situacao != Veiculo.Situacao.DISPONIVEL:
                messages.error(request, f'O veículo {veiculo.placa} não está disponível.')
                return redirect('viagem_detalhe', pk=pk)
            veiculo.situacao = Veiculo.Situacao.EM_VIAGEM
            viagem.iniciada_em = agora
            viagem.finalizada_em = None
            campos.extend(['iniciada_em', 'finalizada_em'])
            veiculo.save(update_fields=['situacao'])
        elif viagem.status == Viagem.Status.EM_ANDAMENTO:
            if viagem.iniciada_em and agora < viagem.iniciada_em:
                messages.error(request, 'Horário do servidor anterior ao início da viagem. Verifique o relógio.')
                return redirect('viagem_detalhe', pk=pk)
            veiculo.situacao = Veiculo.Situacao.DISPONIVEL
            viagem.finalizada_em = agora
            campos.append('finalizada_em')
            veiculo.save(update_fields=['situacao'])

        if destino == Viagem.Status.CANCELADA:
            pendentes.update(
                status=Pacote.Status.CANCELADO, motivo_nao_entrega='Viagem cancelada.',
                resultado_em=agora, resultado_por=request.user,
            )
        viagem.status = destino
        viagem.save(update_fields=campos)

    messages.success(request, f'Viagem atualizada: {viagem.get_status_display()}.')
    return redirect('viagem_detalhe', pk=pk)
