"""Operações de entrega. A viagem é sempre bloqueada antes de seus pacotes."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from frota.models import Pacote, Viagem


def pode_registrar_resultado(usuario):
    return usuario.has_perms(('frota.view_pacote', 'frota.change_pacote', 'frota.change_viagem'))


@transaction.atomic
def registrar_resultado(*, pacote_id, viagem_id, usuario, resultado, recebido_por='', motivo='', pelo_painel=False):
    """Registra um único resultado, preservando o histórico e o vínculo com a viagem."""
    if not pelo_painel and not pode_registrar_resultado(usuario):
        raise PermissionDenied
    viagem = get_object_or_404(Viagem.objects.select_for_update(), pk=viagem_id)
    if pelo_painel:
        from frota.services.viagens import acesso_motorista, gestor_painel, motorista_da_viagem
        if acesso_motorista(usuario):
            if not motorista_da_viagem(usuario, viagem):
                raise PermissionDenied
        elif not (gestor_painel(usuario) and pode_registrar_resultado(usuario)):
            raise PermissionDenied
    pacote = get_object_or_404(Pacote.objects.select_for_update(), pk=pacote_id, viagem=viagem)
    if pacote.status != Pacote.Status.PENDENTE:
        raise ValidationError('Este pacote já possui um resultado registrado.')
    recebido_por, motivo = recebido_por.strip(), motivo.strip()
    if resultado in (Pacote.Status.ENTREGUE, Pacote.Status.NAO_ENTREGUE):
        if viagem.status != Viagem.Status.EM_ANDAMENTO:
            raise ValidationError('Registre a entrega durante uma viagem em andamento.')
    elif resultado == Pacote.Status.CANCELADO:
        if viagem.status not in (Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO):
            raise ValidationError('A viagem já foi encerrada.')
    else:
        raise ValidationError('Resultado inválido.')
    agora = timezone.now()
    if viagem.iniciada_em and agora < viagem.iniciada_em:
        raise ValidationError('Horário do servidor anterior ao início da viagem. Verifique o relógio.')
    pacote.status = resultado
    pacote.recebido_por = recebido_por
    pacote.motivo_nao_entrega = motivo
    pacote.resultado_em = agora
    pacote.resultado_por = usuario
    pacote.full_clean()
    pacote.save(update_fields=[
        'status', 'recebido_por', 'motivo_nao_entrega', 'resultado_em', 'resultado_por',
    ])
    return pacote
