from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from frota.models import Motorista, Pacote, Veiculo, Viagem
from frota.services.pacotes import pode_registrar_resultado

TRANSICOES = {
    'iniciar': ([Viagem.Status.AGENDADA], Viagem.Status.EM_ANDAMENTO),
    'concluir': ([Viagem.Status.EM_ANDAMENTO], Viagem.Status.CONCLUIDA),
    'cancelar': ([Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO], Viagem.Status.CANCELADA),
}


def acesso_motorista(usuario):
    return getattr(usuario, 'acesso_motorista', None) if usuario.is_authenticated else None


def gestor_painel(usuario):
    return usuario.is_authenticated and not acesso_motorista(usuario) and (
        usuario.is_superuser or (usuario.is_staff and usuario.has_perms((
            'frota.view_motorista', 'frota.view_viagem', 'frota.change_viagem',
        )))
    )


def motorista_da_viagem(usuario, viagem):
    acesso = acesso_motorista(usuario)
    return bool(acesso and acesso.motorista_id == viagem.motorista_id and acesso.motorista.ativo)


def transicionar_viagem(viagem, acao, usuario, *, pelo_painel=False):
    if not transaction.get_connection().in_atomic_block:
        raise RuntimeError('A transição exige uma transação.')
    origens, destino = TRANSICOES[acao]
    condutor = pelo_painel and motorista_da_viagem(usuario, viagem)
    if pelo_painel and not condutor and not gestor_painel(usuario):
        raise PermissionDenied
    tem_pacotes = viagem.pacotes.exists()
    if tem_pacotes and not (condutor or pode_registrar_resultado(usuario)):
        raise PermissionDenied
    pendentes = viagem.pacotes.filter(status=Pacote.Status.PENDENTE)
    if viagem.programacao_recorrente_id and not (usuario.is_staff or condutor):
        raise PermissionDenied('Apenas gestores ou o motorista designado podem iniciar uma viagem confirmada.')
    if viagem.status not in origens:
        raise ValidationError(f'Não é possível executar "{acao}" numa viagem {viagem.get_status_display().lower()}.')
    if destino == Viagem.Status.EM_ANDAMENTO and viagem.programacao_recorrente_id and not viagem.confirmado_em:
        raise ValidationError('Confirme o motorista, o veículo e o embarque antes de iniciar.')
    if destino == Viagem.Status.CONCLUIDA and pendentes.exists():
        raise ValidationError('Registre o resultado dos pacotes pendentes antes de concluir a viagem.')
    if destino == Viagem.Status.EM_ANDAMENTO and tem_pacotes and not viagem.passageiros.exists() and not pendentes.exists():
        raise ValidationError('A viagem não possui passageiros nem pacotes pendentes.')
    if destino == Viagem.Status.EM_ANDAMENTO:
        Motorista.objects.select_for_update().get(pk=viagem.motorista_id)
        if Viagem.objects.filter(motorista_id=viagem.motorista_id, status=Viagem.Status.EM_ANDAMENTO).exclude(pk=viagem.pk).exists():
            raise ValidationError('O motorista já possui uma viagem em andamento.')
    veiculo = Veiculo.objects.select_for_update().get(pk=viagem.veiculo_id)
    agora = timezone.now()
    campos = ['status']
    if destino == Viagem.Status.EM_ANDAMENTO:
        if veiculo.situacao != Veiculo.Situacao.DISPONIVEL:
            raise ValidationError(f'O veículo {veiculo.placa} não está disponível.')
        veiculo.situacao = Veiculo.Situacao.EM_VIAGEM
        viagem.iniciada_em = agora
        viagem.finalizada_em = None
        campos.extend(['iniciada_em', 'finalizada_em'])
        veiculo.save(update_fields=['situacao'])
    elif viagem.status == Viagem.Status.EM_ANDAMENTO:
        if viagem.iniciada_em and agora < viagem.iniciada_em:
            raise ValidationError('Horário do servidor anterior ao início da viagem. Verifique o relógio.')
        veiculo.situacao = Veiculo.Situacao.DISPONIVEL
        viagem.finalizada_em = agora
        campos.append('finalizada_em')
        veiculo.save(update_fields=['situacao'])
    if destino == Viagem.Status.CANCELADA:
        pendentes.update(
            status=Pacote.Status.CANCELADO, motivo_nao_entrega='Viagem cancelada.',
            resultado_em=agora, resultado_por=usuario,
        )
    viagem.status = destino
    viagem.save(update_fields=campos)
