from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST
from django.views.generic import ListView

from .forms_pacotes import PacoteFormSet, ResultadoPacoteForm
from .models import Pacote, Veiculo, Viagem
from .services.pacotes import pode_registrar_resultado, registrar_resultado


class CadastroViagemComPacotes:
    """Integra os pacotes ao formulário existente, sem afetar as recorrências."""

    def _habilitar_pacotes(self):
        usuario = self.request.user
        viagem = self.object
        recorrente = viagem and viagem.programacao_recorrente_id
        existentes = bool(viagem and viagem.pk and viagem.pacotes.exists())
        permissao_viagem = 'frota.change_viagem' if viagem and viagem.pk else 'frota.add_viagem'
        habilitado = (
            not recorrente
            and usuario.has_perms(('frota.view_pacote', permissao_viagem))
            and (existentes or usuario.has_perm('frota.add_pacote'))
        )
        dados_pacotes = any(chave.startswith('pacotes-') for chave in self.request.POST)
        if (existentes or dados_pacotes) and not habilitado:
            raise PermissionDenied
        return habilitado

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['permitir_sem_passageiros'] = self._habilitar_pacotes()
        return kwargs

    def get_pacotes(self):
        if not self._habilitar_pacotes():
            return None
        if hasattr(self, '_pacotes_formset'):
            return self._pacotes_formset
        dados = self.request.POST if self.request.method == 'POST' else None
        viagem = self.object
        # Compatibilidade com clientes anteriores, apenas se realmente não há
        # pacotes nem campos do formset no POST.
        if dados is not None and not any(k.startswith('pacotes-') for k in dados):
            if not (viagem and viagem.pk and viagem.pacotes.exists()):
                dados = dados.copy()
                dados.update({'pacotes-TOTAL_FORMS': '0', 'pacotes-INITIAL_FORMS': '0'})
        self._pacotes_formset = PacoteFormSet(
            dados, instance=viagem, prefix='pacotes', usuario=self.request.user,
        )
        return self._pacotes_formset

    def get_context_data(self, **kwargs):
        kwargs.setdefault('pacotes_formset', self.get_pacotes())
        return super().get_context_data(**kwargs)

    def form_valid(self, form):
        pacotes = self.get_pacotes()
        if pacotes is None:
            return super().form_valid(form)
        if not pacotes.is_valid():
            return self.render_to_response(self.get_context_data(form=form, pacotes_formset=pacotes))
        if not form.cleaned_data['passageiros'] and not pacotes.tem_pacotes_ativos():
            form.add_error(None, 'Adicione pelo menos um passageiro ou um pacote à viagem.')
            return self.render_to_response(self.get_context_data(form=form, pacotes_formset=pacotes))
        with transaction.atomic():
            resposta = super().form_valid(form)
            pacotes.instance = self.object
            pacotes.save()
        return resposta


def _data_valida(valor):
    try:
        return parse_date(valor) if valor else None
    except ValueError:
        return None


def _id_valido(valor):
    return valor.isdecimal() and len(valor) <= 19 and 0 < int(valor) <= 2**63 - 1


class PacoteLista(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    permission_required = 'frota.view_pacote'
    model = Pacote
    template_name = 'frota/pacotes/lista.html'
    paginate_by = 20

    def get_queryset(self):
        qs = super().get_queryset().select_related(
            'viagem', 'viagem__motorista', 'viagem__veiculo', 'viagem__rota',
        ).order_by('-viagem__data_hora_partida', '-pk')
        self.filtros = {k: self.request.GET.get(k, '').strip()[:200] for k in (
            'q', 'status', 'inicio', 'fim', 'viagem', 'veiculo',
        )}
        f = self.filtros
        if f['q']:
            qs = qs.filter(Q(descricao__icontains=f['q']) | Q(destinatario__icontains=f['q']))
        if f['status'] == 'EM_TRANSPORTE':
            qs = qs.filter(status=Pacote.Status.PENDENTE, viagem__status=Viagem.Status.EM_ANDAMENTO)
        elif f['status'] == Pacote.Status.PENDENTE:
            qs = qs.filter(status=Pacote.Status.PENDENTE).exclude(viagem__status=Viagem.Status.EM_ANDAMENTO)
        elif f['status'] in Pacote.Status.values:
            qs = qs.filter(status=f['status'])
        if inicio := _data_valida(f['inicio']):
            qs = qs.filter(viagem__data_hora_partida__date__gte=inicio)
        if fim := _data_valida(f['fim']):
            qs = qs.filter(viagem__data_hora_partida__date__lte=fim)
        if _id_valido(f['viagem']):
            qs = qs.filter(viagem_id=int(f['viagem']))
        if _id_valido(f['veiculo']):
            qs = qs.filter(viagem__veiculo_id=int(f['veiculo']))
        return qs

    def get_context_data(self, **kwargs):
        contexto = super().get_context_data(**kwargs)
        contexto.update(
            filtros=self.filtros,
            status_choices=[*Pacote.Status.choices, ('EM_TRANSPORTE', 'Em transporte')],
            veiculos=Veiculo.objects.order_by('placa'),
        )
        return contexto


def _contexto_pacote(pacote, usuario, formulario=None):
    pode = (
        pode_registrar_resultado(usuario)
        and pacote.status == Pacote.Status.PENDENTE
        and pacote.viagem.status in (Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO)
    )
    if formulario is None:
        formulario = ResultadoPacoteForm()
    if pacote.viagem.status == Viagem.Status.AGENDADA:
        formulario.fields['resultado'].choices = [(Pacote.Status.CANCELADO, 'Cancelado')]
    return {'pacote': pacote, 'pode_registrar': pode, 'form': formulario}


@login_required
@permission_required('frota.view_pacote', raise_exception=True)
def pacote_detalhe(request, pk):
    pacote = get_object_or_404(Pacote.objects.select_related(
        'viagem', 'viagem__veiculo', 'viagem__motorista', 'viagem__rota', 'resultado_por',
    ), pk=pk)
    return render(request, 'frota/pacotes/detalhe.html', _contexto_pacote(pacote, request.user))


@login_required
@require_POST
def pacote_resultado(request, viagem_id, pk):
    if not pode_registrar_resultado(request.user):
        raise PermissionDenied
    pacote = get_object_or_404(Pacote.objects.select_related(
        'viagem', 'viagem__veiculo', 'viagem__motorista', 'viagem__rota', 'resultado_por',
    ), pk=pk, viagem_id=viagem_id)
    form = ResultadoPacoteForm(request.POST)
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
            return redirect('pacote_detalhe', pk=pk)
    pacote.refresh_from_db()
    return render(
        request, 'frota/pacotes/detalhe.html', _contexto_pacote(pacote, request.user, form),
        status=400,
    )
