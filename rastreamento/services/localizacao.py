from datetime import datetime, timezone as utc_timezone
from math import isfinite
from sys import float_info
from urllib.parse import urlencode

from django.conf import settings
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from .client import TraccarConfigError, TraccarResponseError, traccar_get_collection


class LimitePosicoesHistorico(Exception):
    """Não exibir como completo um resultado possivelmente truncado pelo Traccar."""


def _validar_coordenadas(posicao):
    device_id = posicao['deviceId']
    lat, lon = posicao['latitude'], posicao['longitude']
    if type(device_id) is not int or device_id <= 0:
        raise TraccarResponseError('Traccar retornou ID de posição inválido.')
    if (
        type(lat) not in (int, float) or type(lon) not in (int, float)
        or not -90 <= lat <= 90 or not -180 <= lon <= 180
        or not isfinite(lat) or not isfinite(lon)
    ):
        raise TraccarResponseError('Traccar retornou coordenadas inválidas.')


def ultimas_posicoes():
    posicoes = traccar_get_collection(
        '/api/positions', ('deviceId', 'latitude', 'longitude')
    )
    for posicao in posicoes:
        _validar_coordenadas(posicao)
    return posicoes


def _data_traccar(instante):
    # ISO 8601 em UTC com resolução de milissegundos aceita pelo Traccar.
    return instante.astimezone(utc_timezone.utc).isoformat(timespec='milliseconds').replace('+00:00', 'Z')


def _horario_posicao(valor):
    try:
        horario = parse_datetime(valor) if isinstance(valor, str) else None
    except (ValueError, TypeError):
        horario = None
    if horario is None or timezone.is_naive(horario):
        raise TraccarResponseError('Traccar retornou horário de posição inválido.')
    return horario


def posicoes_por_periodo(device_id, inicio, fim):
    """Consulta o histórico do GPS na API 6.16.0, não a última localização.

    Retorna posições normalizadas e ordenadas, inclusive inválidas, para que
    o serviço de domínio consiga dividir o trajeto em lacunas reais.
    Os intervalos são semiabertos: início incluso, fim exclusivo.
    """
    if type(device_id) is not int or device_id <= 0:
        raise ValueError('Identificador GPS inválido.')
    if (not isinstance(inicio, datetime) or not isinstance(fim, datetime)
            or timezone.is_naive(inicio) or timezone.is_naive(fim) or inicio >= fim):
        raise ValueError('Informe um intervalo válido com fuso horário.')

    limite = getattr(settings, 'TRACCAR_HISTORICO_LIMITE_POSICOES', 50000)
    if type(limite) is not int or limite <= 0:
        raise TraccarConfigError('Limite de histórico do Traccar inválido.')

    parametros = urlencode({
        'deviceId': device_id,
        'from': _data_traccar(inicio),
        'to': _data_traccar(fim),
    })
    registros = traccar_get_collection(
        '/api/positions?' + parametros,
        ('id', 'deviceId', 'latitude', 'longitude', 'fixTime', 'valid'),
    )
    if len(registros) >= limite:
        raise LimitePosicoesHistorico(
            'O histórico atingiu o limite de posições do servidor. Selecione um período menor.'
        )

    posicoes = []
    ids = set()
    for item in registros:
        if type(item['id']) is not int or item['id'] <= 0:
            raise TraccarResponseError('Traccar retornou uma posição sem ID válido.')
        if type(item['deviceId']) is not int or item['deviceId'] != device_id:
            raise TraccarResponseError('Traccar retornou posições de outro dispositivo.')
        if type(item['valid']) is not bool:
            raise TraccarResponseError('Traccar retornou validade de posição inválida.')
        momento = _horario_posicao(item['fixTime'])
        # A API usa limites inclusivos e milissegundos. Aplicamos o intervalo
        # exato local para não atribuir o mesmo registro a dois veículos.
        if not inicio <= momento < fim:
            continue
        if item['id'] in ids:
            raise TraccarResponseError('Traccar retornou posições duplicadas.')
        ids.add(item['id'])

        if item['valid']:
            _validar_coordenadas(item)
        velocidade = item.get('speed')
        if (type(velocidade) not in (float, int) or not 0 <= velocidade <= (float_info.max / 1.852)
                or not isfinite(velocidade)):
            velocidade = None

        posicoes.append({
            'id': item['id'],
            'horario': momento,
            'valida': item['valid'],
            'latitude': item['latitude'] if item['valid'] else None,
            'longitude': item['longitude'] if item['valid'] else None,
            'velocidade_kmh': round(velocidade * 1.852, 1) if velocidade is not None else None,
        })

    return sorted(posicoes, key=lambda item: (item['horario'], item['id']))
