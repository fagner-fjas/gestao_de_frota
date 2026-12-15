"""Regras de consulta do veículo: vínculos confirmados e períodos de viagens."""

from datetime import timedelta

from django.db.models import F, Q
from django.utils import timezone

from frota.models import Viagem
from rastreamento.models import HistoricoAssociacaoGPS
from .localizacao import LimitePosicoesHistorico, posicoes_por_periodo


LIMITE_PERIODO = timedelta(days=31)
LIMITE_TOTAL_POSICOES = 50000
LIMITE_VINCULOS = 12
LACUNA_GPS = timedelta(minutes=10)


class HistoricoInvalido(Exception):
    """Intervalo incompatível com a consulta solicitada."""


class HistoricoInconsistente(Exception):
    """Metadados de associação divergentes; não é seguro atribuir as posições."""


def intervalo_real_viagem(viagem, agora=None):
    agora = agora if agora is not None else timezone.now()
    if not viagem.iniciada_em:
        return None
    if viagem.status == Viagem.Status.EM_ANDAMENTO:
        if viagem.finalizada_em is not None:
            return None
        fim = agora
    elif viagem.status in (Viagem.Status.CONCLUIDA, Viagem.Status.CANCELADA):
        fim = viagem.finalizada_em
    else:
        return None
    if fim is None or fim <= viagem.iniciada_em or fim > agora:
        return None
    return viagem.iniciada_em, fim


def consultar_historico_veiculo(veiculo, inicio, fim, *, viagem=None, agora=None):
    agora = agora if agora is not None else timezone.now()
    if (timezone.is_naive(inicio) or timezone.is_naive(fim) or inicio >= fim
            or fim > agora):
        raise HistoricoInvalido('Informe um período válido, sem datas futuras.')
    if fim - inicio > LIMITE_PERIODO:
        raise HistoricoInvalido('O período máximo de consulta é de 31 dias.')

    # Vínculos encerrados continuam relevantes ainda que o GPS tenha mudado
    # de veículo ou esteja administrativamente inativo no cadastro atual.
    vinculos = list(
        HistoricoAssociacaoGPS.objects.filter(veiculo=veiculo, inicio__lt=fim)
        .filter(Q(fim__isnull=True) | Q(fim__gt=inicio))
        .select_related('dispositivo')
        .order_by('inicio', 'pk')[:LIMITE_VINCULOS + 1]
    )
    if len(vinculos) > LIMITE_VINCULOS:
        raise LimitePosicoesHistorico('Há muitas associações no período. Selecione um período menor.')

    segmentos = []
    intervalos_confirmados = []
    intervalos_sem_vinculo = []
    cursor = inicio
    descartadas = 0
    total = 0

    # Valida todos os vínculos antes de qualquer acesso à telemetria.
    recortes = []
    for vinculo in vinculos:
        primeiro = max(inicio, vinculo.inicio)
        ultimo = min(fim, vinculo.fim or fim)
        if primeiro >= ultimo:
            continue
        if primeiro < cursor:
            raise HistoricoInconsistente('Existem vínculos GPS sobrepostos neste período.')
        if (vinculo.dispositivo.traccar_id != vinculo.traccar_id or
                (vinculo.fim is None and vinculo.dispositivo.veiculo_id != veiculo.pk)):
            raise HistoricoInconsistente('O vínculo GPS diverge do cadastro atual.')

        # Uma associação de outro veículo com o mesmo GPS e duração
        # sobreposta também impede atribuição segura (inclusive registros manuais).
        conflitantes = (HistoricoAssociacaoGPS.objects
            .filter(dispositivo=vinculo.dispositivo, inicio__lt=ultimo)
            .filter(Q(fim__isnull=True) | Q(fim__gt=primeiro))
            .exclude(pk=vinculo.pk)
            .exclude(fim__lte=F('inicio')))
        if conflitantes.exists():
            raise HistoricoInconsistente('O GPS tem associações históricas simultâneas.')

        if primeiro > cursor:
            intervalos_sem_vinculo.append({'inicio': cursor, 'fim': primeiro})
        cursor = ultimo
        intervalos_confirmados.append({'inicio': primeiro, 'fim': ultimo})
        recortes.append((vinculo, primeiro, ultimo))
    if cursor < fim:
        intervalos_sem_vinculo.append({'inicio': cursor, 'fim': fim})

    for vinculo, primeiro, ultimo in recortes:
        pontos = posicoes_por_periodo(vinculo.traccar_id, primeiro, ultimo)
        total += len(pontos)
        if total >= LIMITE_TOTAL_POSICOES:
            raise LimitePosicoesHistorico('Muitas posições para visualizar. Selecione um período menor.')

        segmento = []
        for ponto in pontos:
            if not ponto['valida']:
                descartadas += 1
                if segmento:
                    segmentos.append(segmento)
                    segmento = []
                continue
            if segmento and ponto['horario'] - segmento[-1]['horario'] > LACUNA_GPS:
                segmentos.append(segmento)
                segmento = []
            segmento.append({
                'latitude': ponto['latitude'],
                'longitude': ponto['longitude'],
                'horario': ponto['horario'],
                'velocidade_kmh': ponto['velocidade_kmh'],
            })
        if segmento:
            segmentos.append(segmento)

    return {
        'veiculo': {'id': veiculo.pk, 'placa': veiculo.placa, 'modelo': veiculo.modelo},
        'viagem': {'id': viagem.pk, 'rota': viagem.rota.nome,
                   'status': viagem.get_status_display()} if viagem else None,
        'periodo': {'inicio': inicio, 'fim': fim},
        'intervalos_confirmados': intervalos_confirmados,
        'intervalos_sem_vinculo': intervalos_sem_vinculo,
        'segmentos': segmentos,
        'resumo': {
            'total_posicoes': total - descartadas,
            'descartadas': descartadas,
            'primeira_posicao': segmentos[0][0]['horario'] if segmentos else None,
            'ultima_posicao': segmentos[-1][-1]['horario'] if segmentos else None,
        },
    }
