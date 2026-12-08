from hashlib import sha256
from itertools import pairwise

import requests
from django.conf import settings
from django.core.cache import cache

MAX_PONTOS = 100


class ErroRoteamento(Exception):
    status = 503


class SemRota(ErroRoteamento):
    status = 422


class RoteamentoOcupado(ErroRoteamento):
    status = 429


def coordenadas_endereco(endereco):
    if endereco is None or endereco.latitude is None or endereco.longitude is None:
        return None
    return [float(endereco.longitude), float(endereco.latitude)]


def coordenada_valida(ponto):
    return (
        isinstance(ponto, (list, tuple)) and len(ponto) == 2
        and all(type(valor) in (int, float) for valor in ponto)
        and -180 <= ponto[0] <= 180 and -90 <= ponto[1] <= 90
    )


def _medida(valor):
    if type(valor) not in (float, int) or not 0 <= valor < float('inf'):
        raise ValueError('Distância ou duração inválida.')
    return valor


def _interpretar_percurso(dados, quantidade):
    if dados['code'] in ('NoRoute', 'NoSegment'):
        raise SemRota('O roteador não encontrou um caminho por vias entre os pontos informados.')
    if dados['code'] != 'Ok':
        raise ValueError('Código inesperado.')
    rota = min(dados['routes'], key=lambda opcao: _medida(opcao['duration']))
    if len(rota['legs']) != quantidade - 1:
        raise ValueError('Quantidade de trechos inválida.')

    trechos = []
    for trecho in rota['legs']:
        linha = []
        for passo in trecho['steps']:
            pontos = passo['geometry']['coordinates']
            if not all(coordenada_valida(ponto) for ponto in pontos):
                raise ValueError('Geometria inválida.')
            linha.extend(pontos[1:] if linha and pontos and linha[-1] == pontos[0] else pontos)
        distancia = _medida(trecho['distance'])
        if distancia and len(linha) < 2:
            raise ValueError('Geometria incompleta.')
        trechos.append({
            'distancia_m': distancia, 'duracao_s': _medida(trecho['duration']), 'linha': linha,
        })
    return {
        'trechos': trechos,
        'distancia_total_m': _medida(rota['distance']),
        'duracao_total_s': _medida(rota['duration']),
    }


def _consultar_osrm(pontos):
    base = settings.OSRM_URL.rstrip('/')
    if not base:
        raise ErroRoteamento('O serviço de roteamento está desativado.')
    lista = ';'.join(f'{lng or 0:.6f},{lat or 0:.6f}' for lng, lat in pontos)
    url = f'{base}/route/v1/driving/{lista}'
    chave = 'frota:roteamento:v2:' + sha256(url.encode()).hexdigest()
    resultado = cache.get(chave)
    if resultado is not None:
        return resultado

    if base == 'https://routing.openstreetmap.de/routed-car':
        if not cache.add('frota:roteamento:limite-fossgis', True, timeout=1):
            raise RoteamentoOcupado('Aguarde um instante para calcular o percurso.')

    try:
        resposta = requests.get(
            url,
            params={
                'steps': 'true', 'geometries': 'geojson', 'overview': 'false',
                'generate_hints': 'false', 'alternatives': 'true' if len(pontos) == 2 else 'false',
            },
            headers={'User-Agent': 'GestaoDeFrota/1.0 (planejamento de rotas)'},
            timeout=(3.05, 7), allow_redirects=False,
        )
        if resposta.status_code == 429:
            raise RoteamentoOcupado('O roteador está ocupado. Tente novamente em instantes.')
        if resposta.status_code not in (200, 400):
            raise ValueError('HTTP inesperado.')
        resultado = _interpretar_percurso(resposta.json(), len(pontos))
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as erro:
        raise ErroRoteamento('Não foi possível calcular o percurso pelas vias.') from erro

    cache.set(chave, resultado, timeout=3600)
    return resultado


def calcular_percurso(pontos):
    if len(pontos) > MAX_PONTOS:
        raise SemRota(f'O cálculo automático aceita até {MAX_PONTOS} pontos por percurso.')
    trechos = [None] * max(len(pontos) - 1, 0)
    if not any(a is not None and b is not None for a, b in pairwise(pontos)):
        return {'trechos': trechos, 'distancia_total_m': None, 'duracao_total_s': None}

    localizados = [(indice, ponto) for indice, ponto in enumerate(pontos) if ponto is not None]
    resultado = _consultar_osrm([ponto for _, ponto in localizados])
    for ((inicio, _), (fim, _)), trecho in zip(pairwise(localizados), resultado['trechos']):
        if fim == inicio + 1:
            trechos[inicio] = trecho
    completo = len(localizados) == len(pontos)
    return {
        'trechos': trechos,
        'distancia_total_m': resultado['distancia_total_m'] if completo else None,
        'duracao_total_s': resultado['duracao_total_s'] if completo else None,
    }
