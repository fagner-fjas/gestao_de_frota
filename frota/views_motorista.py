from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .forms_pacotes import ResultadoPacoteForm
from .models import Motorista, Pacote, PresencaViagem, Viagem
from .services.pacotes import pode_registrar_resultado, registrar_resultado
from .services.viagens import acesso_motorista, gestor_painel, transicionar_viagem


def escopo(request):
    acesso = acesso_motorista(request.user)
    if acesso:
        if not acesso.motorista.ativo:
            raise PermissionDenied('O acesso deste motorista está inativo.')
        return acesso.motorista, False
    if gestor_painel(request.user):
        return None, True
    raise PermissionDenied


def viagens_do_dia(hoje):
    return Viagem.objects.filter(
        Q(data_hora_partida__date=hoje) | Q(status=Viagem.Status.EM_ANDAMENTO)
        | Q(finalizada_em__date=hoje)
    )


def viagem_do_painel(request, pk, *, bloquear=False):
    motorista, gestor = escopo(request)
    qs = viagens_do_dia(timezone.localdate())
    if not gestor:
        qs = qs.filter(motorista=motorista)
    qs = qs.select_for_update() if bloquear else qs.select_related('motorista', 'rota', 'veiculo').prefetch_related('passageiros')
    return get_object_or_404(qs, pk=pk), gestor


def contexto_base(motorista, gestor):
    nome = motorista.nome if motorista else 'Motorista'
    return {
        'motorista_painel': motorista, 'gestor': gestor,
        'iniciais': ''.join(t[0].upper() for t in nome.split()[:2]),
        'hoje': timezone.localdate(),
    }


@login_required
@require_GET
def lista(request):
    motorista, gestor = escopo(request)
    do_dia = viagens_do_dia(timezone.localdate())
    motoristas = Motorista.objects.none()
    if gestor:
        viagens_motorista = do_dia.filter(motorista_id=OuterRef('pk'))
        motoristas = Motorista.objects.filter(ativo=True).annotate(
            viagem_ativa=Exists(viagens_motorista.filter(status=Viagem.Status.EM_ANDAMENTO)),
            viagem_agendada=Exists(viagens_motorista.filter(status=Viagem.Status.AGENDADA)),
            tem_viagens=Exists(viagens_motorista),
        ).order_by('-viagem_ativa', '-viagem_agendada', '-tem_viagens', 'nome')
    if gestor:
        selecionado = request.GET.get('motorista', '')
        if selecionado:
            if not selecionado.isdecimal() or len(selecionado) > 18:
                raise PermissionDenied
            motorista = get_object_or_404(motoristas, pk=int(selecionado))
        else:
            motorista = motoristas.first()
    viagens = list(do_dia.filter(motorista=motorista)
                   .select_related('rota', 'veiculo').prefetch_related('passageiros')
                   .order_by('data_hora_partida')) if motorista else []
    ordem = {
        Viagem.Status.EM_ANDAMENTO: 0, Viagem.Status.AGENDADA: 1,
        Viagem.Status.CONCLUIDA: 2, Viagem.Status.CANCELADA: 3,
    }
    viagens.sort(key=lambda viagem: ordem[viagem.status])
    contexto = contexto_base(motorista, gestor)
    contexto.update(
        motoristas=motoristas, viagens=viagens,
        agendadas=sum(v.status == Viagem.Status.AGENDADA for v in viagens),
        em_andamento=sum(v.status == Viagem.Status.EM_ANDAMENTO for v in viagens),
        concluidas=sum(v.status == Viagem.Status.CONCLUIDA for v in viagens),
    )
    return render(request, 'frota/painel_motorista/lista.html', contexto)


def contexto_detalhe(request, viagem, gestor, *, faltas_enviadas=None, formulario_pacote=None, pacote_id=None):
    fechado = viagem.status in (Viagem.Status.CANCELADA, Viagem.Status.CONCLUIDA)
    registros = {r.passageiro_id: r for r in viagem.presencas.all()}
    presentes, faltas, sem_registro = 0, 0, 0
    pessoas = []
    for passageiro in viagem.passageiros.all():
        registro = registros.get(passageiro.pk)
        presente = (passageiro.pk not in faltas_enviadas if faltas_enviadas is not None else
                    registro.presente if registro else (None if fechado else True))
        presentes += presente is True
        faltas += presente is False
        sem_registro += presente is None
        pessoas.append({'passageiro': passageiro, 'presente': presente})
    pacotes = []
    pode_pacotes = not gestor or request.user.has_perm('frota.view_pacote')
    if pode_pacotes:
        for pacote in viagem.pacotes.all():
            pode = (viagem.status == Viagem.Status.EM_ANDAMENTO and pacote.status == Pacote.Status.PENDENTE
                    and (not gestor or pode_registrar_resultado(request.user)))
            form = None
            if pacote.pk == pacote_id:
                form = formulario_pacote
            elif pode:
                form = ResultadoPacoteForm(auto_id=f'pacote-{pacote.pk}-%s')
                form.fields['resultado'].choices = [
                    (Pacote.Status.ENTREGUE, 'Entregue'), (Pacote.Status.NAO_ENTREGUE, 'Não entregue'),
                ]
            pacotes.append({'pacote': pacote, 'form': form, 'pode': pode})
    contexto = contexto_base(viagem.motorista, gestor)
    contexto.update(
        viagem=viagem, pessoas=pessoas, presentes=presentes, faltas=faltas, sem_registro=sem_registro,
        fechado=fechado, restaurar_rascunho=request.method == 'GET', pacotes=pacotes,
        outro_em_andamento=viagem.status == Viagem.Status.AGENDADA and Viagem.objects.filter(
            motorista=viagem.motorista, status=Viagem.Status.EM_ANDAMENTO,
        ).exclude(pk=viagem.pk).exists(),
    )
    return contexto


@login_required
@require_GET
def detalhe(request, pk):
    viagem, gestor = viagem_do_painel(request, pk)
    return render(request, 'frota/painel_motorista/detalhe.html', contexto_detalhe(request, viagem, gestor))


def ids_enviados(request, campo):
    itens = request.POST.getlist(campo)
    if any(not v.isdecimal() or len(v) > 18 for v in itens):
        raise ValidationError('Lista de presença inválida. Atualize a página.')
    ids = {int(v) for v in itens}
    if len(ids) != len(itens):
        raise ValidationError('Lista de presença inválida. Atualize a página.')
    return ids


def registrar_presencas(viagem, passageiros, faltas, usuario):
    existentes = {r.passageiro_id: r for r in viagem.presencas.all()}
    agora = timezone.now()
    novos, alterados = [], []
    for pk in passageiros:
        presente = pk not in faltas
        registro = existentes.get(pk)
        if registro is None:
            novos.append(PresencaViagem(viagem=viagem, passageiro_id=pk, presente=presente,
                                        registrado_em=agora, registrado_por=usuario))
        elif registro.presente != presente:
            registro.presente = presente
            registro.registrado_em = agora
            registro.registrado_por = usuario
            alterados.append(registro)
    if novos:
        PresencaViagem.objects.bulk_create(novos)
    if alterados:
        PresencaViagem.objects.bulk_update(alterados, ['presente', 'registrado_em', 'registrado_por'])


@login_required
@require_POST
def acao(request, pk, operacao):
    if operacao not in ('iniciar', 'concluir'):
        raise PermissionDenied
    faltas = None
    try:
        with transaction.atomic():
            viagem, gestor = viagem_do_painel(request, pk, bloquear=True)
            previstos = set(viagem.passageiros.values_list('pk', flat=True))
            enviados = ids_enviados(request, 'previstos')
            faltas = ids_enviados(request, 'faltas')
            if enviados != previstos or not faltas <= previstos or request.POST.get('confirmar_chamada') != '1':
                faltas = None
                raise ValidationError('A lista de passageiros mudou ou não foi confirmada. Confira a chamada novamente.')
            transicionar_viagem(viagem, operacao, request.user, pelo_painel=True)
            registrar_presencas(viagem, previstos, faltas, request.user)
    except ValidationError as exc:
        messages.error(request, ' '.join(exc.messages))
        viagem, gestor = viagem_do_painel(request, pk)
        return render(request, 'frota/painel_motorista/detalhe.html',
                      contexto_detalhe(request, viagem, gestor, faltas_enviadas=faltas
                                       if viagem.status in (Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO) else None),
                      status=400)
    messages.success(request, 'Viagem iniciada.' if operacao == 'iniciar' else 'Viagem concluída.')
    return redirect('motorista_painel_detalhe', pk=pk)


@login_required
@require_POST
def resultado_pacote(request, pk, pacote_id):
    viagem, gestor = viagem_do_painel(request, pk)
    if gestor and not pode_registrar_resultado(request.user):
        raise PermissionDenied
    pacote = get_object_or_404(Pacote, pk=pacote_id, viagem=viagem)
    form = ResultadoPacoteForm(request.POST, auto_id=f'pacote-{pacote.pk}-%s')
    form.fields['resultado'].choices = [
        (Pacote.Status.ENTREGUE, 'Entregue'), (Pacote.Status.NAO_ENTREGUE, 'Não entregue'),
    ]
    if form.is_valid():
        try:
            registrar_resultado(
                pacote_id=pacote.pk, viagem_id=viagem.pk, usuario=request.user,
                resultado=form.cleaned_data['resultado'], recebido_por=form.cleaned_data['recebido_por'],
                motivo=form.cleaned_data['motivo'], pelo_painel=True,
            )
        except ValidationError as exc:
            form.add_error(None, exc)
        else:
            messages.success(request, 'Resultado do pacote registrado.')
            return redirect('motorista_painel_detalhe', pk=pk)
    viagem.refresh_from_db()
    return render(request, 'frota/painel_motorista/detalhe.html',
                  contexto_detalhe(request, viagem, gestor, formulario_pacote=form, pacote_id=pacote.pk), status=400)
