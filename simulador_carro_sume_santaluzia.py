#!/usr/bin/env python3
"""Simulador GPS para o carro de teste sume - santaluzia.
Trajeto: Sumé-PB → Santa Luzia do Cariri, distrito de Serra Branca-PB.

Calcula uma rota de automóvel no OSRM e envia posições pelo protocolo
OsmAnd (Traccar, porta 5055). Não representa uma viagem efetivamente realizada.
Funciona somente com a biblioteca padrão do Python 3.

Uso:
    python3 simulador_carro_sume_santaluzia.py --cadastrar  # primeiro uso
    python3 simulador_carro_sume_santaluzia.py
    python3 simulador_carro_sume_santaluzia.py --somente-rota
    python3 simulador_carro_sume_santaluzia.py --dispositivo CARRO-DE-TESTE --duracao 180
    python3 simulador_carro_sume_santaluzia.py --tempo-real
"""

import argparse
import bisect
import getpass
import json
import math
import sys
import time
from datetime import datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


TRACCAR = "http://192.168.1.227:5055/"
DISPOSITIVO = "SUME-SANTALUZIA"
NOME_DISPOSITIVO = "sume - santaluzia"
API_TRACCAR = "http://127.0.0.1:8082"
OSRM = "https://router.project-osrm.org"

# Centros urbanos aproximados, na ordem latitude, longitude.
# O OSRM é responsável por ajustar os pontos à malha viária.
# Fonte: OSM nodes 13315318585 (Sumé) e 416642652 (Santa Luzia do Cariri, Serra Branca).
SUME = (-7.67288, -36.88039)
SANTA_LUZIA_CARIRI = (-7.60443, -36.81586)

PASSO_METROS = 150.0
TOLERANCIA_CURVAS = 15.0
DURACAO_PADRAO = 240.0  # 4 minutos de execução acelerada
INTERVALO_MINIMO = 1.0   # evita enviar mais de uma posição por segundo
MAX_POSICOES = 2000
KNOTS_PARA_KMH = 1.852
RAIO_TERRA = 6371000.0
USER_AGENT = "GestaoFrota-SimuladorGPS/1.0"


def distancia(a, b):
    """Distância de Haversine, em metros: (latitude, longitude)."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (
        math.sin((lat2 - lat1) / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    )
    return 2 * RAIO_TERRA * math.asin(math.sqrt(min(1.0, max(0.0, h))))


def rumo(a, b):
    """Direção da movimentação em graus (norte = 0)."""
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    delta = lon2 - lon1
    x = math.sin(delta) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(delta)
    return math.degrees(math.atan2(x, y)) % 360


def buscar_rota(osrm):
    """Solicita a geometria completa das vias, não uma linha reta entre cidades."""
    caminho = ";".join(f"{lon},{lat}" for lat, lon in (SUME, SANTA_LUZIA_CARIRI))
    parametros = urlencode({"overview": "full", "geometries": "geojson", "alternatives": "false", "steps": "false"})
    url = f"{osrm.rstrip('/')}/route/v1/driving/{caminho}?{parametros}"
    print("Calculando rota de Sumé a Santa Luzia do Cariri pelo OSRM...", flush=True)
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urlopen(req, timeout=40) as resposta:
        dados = json.load(resposta)

    if dados.get("code") != "Ok" or not dados.get("routes"):
        raise RuntimeError(f"OSRM não calculou a rota: {dados.get('code', 'resposta inválida')}.")

    rota = dados["routes"][0]
    if not (math.isfinite(rota["distance"]) and 5000 <= rota["distance"] <= 50000):
        raise RuntimeError("Distância inesperada para Sumé–Santa Luzia do Cariri; envio cancelado.")
    if not (math.isfinite(rota["duration"]) and rota["duration"] > 0):
        raise RuntimeError("Duração da rota inválida.")
    if rota["geometry"].get("type") != "LineString":
        raise RuntimeError("A rota não retornou uma linha GeoJSON válida.")

    geometria = []
    for lon, lat in rota["geometry"]["coordinates"]:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180 and math.isfinite(lat) and math.isfinite(lon)):
            raise RuntimeError("O OSRM retornou uma coordenada inválida.")
        ponto = (lat, lon)
        if not geometria or ponto != geometria[-1]:
            geometria.append(ponto)
    if len(geometria) < 2:
        raise RuntimeError("A rota não possui geometria suficiente.")
    if distancia(geometria[0], SUME) > 2000 or distancia(geometria[-1], SANTA_LUZIA_CARIRI) > 2000:
        raise RuntimeError("Os extremos da rota ficaram muito distantes dos centros solicitados.")
    return rota, geometria


def vertices_importantes(geometria, tolerancia):
    """Simplificação Ramer-Douglas-Peucker em projeção local aproximada.

    Mantém as curvas relevantes, para que a linha do mapa não corte
    demasiadamente as curvas quando a viagem é acelerada.
    """
    lat0, lon0 = geometria[0]
    escala_lon = RAIO_TERRA * math.cos(math.radians(lat0))
    xy = [
        (math.radians(lon - lon0) * escala_lon, math.radians(lat - lat0) * RAIO_TERRA)
        for lat, lon in geometria
    ]
    manter = {0, len(xy) - 1}
    pilha = [(0, len(xy) - 1)]
    while pilha:
        inicio, fim = pilha.pop()
        ax, ay = xy[inicio]
        bx, by = xy[fim]
        dx, dy = bx - ax, by - ay
        norma = dx * dx + dy * dy
        max_dist, indice = -1, None
        for i in range(inicio + 1, fim):
            px, py = xy[i]
            t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / norma)) if norma else 0.0
            erro = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if erro > max_dist:
                max_dist, indice = erro, i
        if indice is not None and max_dist > tolerancia:
            manter.add(indice)
            pilha.extend([(inicio, indice), (indice, fim)])
    return sorted(manter)


def gerar_posicoes(geometria):
    """Amostra a rota ORIGINAL por distância, preservando pontos de curva.

    A distância acumulada permite distribuir amostras sem fazer saltos
    artificiais entre as cidades ou depender do número de vértices do OSRM.
    Retorna (distância acumulada em metros, latitude, longitude).
    """
    acumulado = [0.0]
    for a, b in zip(geometria, geometria[1:]):
        acumulado.append(acumulado[-1] + distancia(a, b))

    total = acumulado[-1]
    if not total > 0:
        raise RuntimeError("Geometria sem extensão.")
    divisoes = math.ceil(total / PASSO_METROS)
    alvos = {total * i / divisoes for i in range(1, divisoes)}
    alvos.update(acumulado[i] for i in vertices_importantes(geometria, TOLERANCIA_CURVAS))
    alvos.update((0.0, total))
    posicoes = []
    for alvo in sorted(alvos):
        if alvo == total:
            lat, lon = geometria[-1]
        else:
            i = min(len(geometria) - 2, bisect.bisect_right(acumulado, alvo) - 1)
            a, b = geometria[i], geometria[i + 1]
            comprimento = acumulado[i + 1] - acumulado[i]
            t = (alvo - acumulado[i]) / comprimento if comprimento else 0.0
            lat, lon = (a[k] + (b[k] - a[k]) * t for k in range(2))
        posicoes.append((alvo, lat, lon))
    if len(posicoes) > MAX_POSICOES:
        raise RuntimeError(f"Rota com {len(posicoes)} pontos; limite de segurança: {MAX_POSICOES}.")
    return posicoes


def enviar_posicao(traccar, dispositivo, lat, lon, velocidade_kmh, direcao):
    """Envia uma amostra OsmAnd com horário atual em milissegundos.

    O valor padrão de speed no OsmAnd é em nós; o Django converte para km/h.
    mock=true identifica esta telemetria como simulada.
    """
    parametros = urlencode({
        "id": dispositivo,
        "lat": f"{lat:.7f}",
        "lon": f"{lon:.7f}",
        "timestamp": int(time.time() * 1000),
        "speed": f"{velocidade_kmh / KNOTS_PARA_KMH:.3f}",
        "bearing": f"{direcao:.1f}",
        "valid": "true",
        "mock": "true",
    })
    url = traccar.rstrip("/") + "/?" + parametros
    req = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(req, timeout=10) as resposta:
            if resposta.status != 200:
                raise RuntimeError(f"Traccar respondeu HTTP {resposta.status}.")
    except HTTPError as erro:
        if erro.code in (400, 404):
            raise RuntimeError(
                f"Traccar respondeu HTTP {erro.code}. Confira se {dispositivo} "
                "está cadastrado com exatamente esse identificador na instância."
            ) from erro
        raise RuntimeError(f"Traccar respondeu HTTP {erro.code}.") from erro
    except URLError as erro:
        raise RuntimeError(
            f"Falha de conexão com {traccar}. Confira a porta 5055, o bind do Docker "
            "e se o Traccar está ativo."
        ) from erro


def horario_atual():
    return datetime.now().astimezone().strftime("%d/%m/%Y %H:%M:%S %z")


class SemRedirecionamento(HTTPRedirectHandler):
    """Impede que a credencial de administração siga redirecionamentos."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def api_dispositivos(base_url, token, dados=None):
    """GET para listar ou POST para criar um dispositivo GPS via API REST."""
    url = base_url.rstrip("/") + "/api/devices"
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json", "User-Agent": USER_AGENT}
    corpo = None
    if dados is not None:
        headers["Content-Type"] = "application/json"
        corpo = json.dumps(dados).encode("utf-8")
    requisicao = Request(url, headers=headers, data=corpo, method="POST" if dados is not None else "GET")
    try:
        with build_opener(SemRedirecionamento()).open(requisicao, timeout=15) as resposta:
            return json.load(resposta)
    except HTTPError as erro:
        if erro.code in (401, 403):
            raise RuntimeError(
                f"API do Traccar recusou a autenticação/permissão (HTTP {erro.code}). "
                "Use um token válido de uma conta autorizada a cadastrar dispositivos."
            ) from erro
        raise RuntimeError(f"API do Traccar retornou HTTP {erro.code} ao consultar/cadastrar o GPS.") from erro
    except URLError as erro:
        raise RuntimeError(f"Não foi possível acessar a API administrativa em {base_url}.") from erro


def cadastrar_dispositivo(args):
    """Registra somente o novo GPS, sem sobrescrever dispositivos existentes."""
    print(f"Cadastro no Traccar: {args.nome} | ID único: {args.dispositivo}")
    token = getpass.getpass("Cole o token atual do Traccar (entrada oculta): ").strip()
    if not token:
        raise RuntimeError("Informe um token de acesso válido.")
    dispositivos = api_dispositivos(args.api_traccar, token)
    if not isinstance(dispositivos, list):
        raise RuntimeError("Resposta inesperada da API de dispositivos.")
    for item in dispositivos:
        if item.get("uniqueId") == args.dispositivo:
            if item.get("name") != args.nome:
                raise RuntimeError(
                    f"O identificador {args.dispositivo} já pertence a outro nome. "
                    "Não será alterado; escolha um identificador exclusivo."
                )
            print(f"Dispositivo já cadastrado: {args.nome}. Nenhuma alteração realizada.")
            return
    criado = api_dispositivos(args.api_traccar, token, {
        "name": args.nome,
        "uniqueId": args.dispositivo,
        "category": "car",
    })
    if not isinstance(criado, dict) or criado.get("uniqueId") != args.dispositivo or not criado.get("id"):
        raise RuntimeError("Não foi possível confirmar a criação; confira a lista no Traccar antes de repetir.")
    print(f"GPS criado: {criado.get('name')} | ID único: {args.dispositivo}")
    print("Importe esse GPS no Gestão de Frota e associe a um veículo de teste ANTES de simular.")
    print("Nenhuma posição GPS foi enviada nesta etapa.")


def executar(args):
    if args.cadastrar:
        cadastrar_dispositivo(args)
        return
    rota, geometria = buscar_rota(args.osrm)
    pontos = gerar_posicoes(geometria)
    total = pontos[-1][0]
    km = rota["distance"] / 1000
    minutos_reais = rota["duration"] / 60
    velocidade_media = km / (rota["duration"] / 3600)

    # No modo acelerado, tempo de transmissão e velocidade rodoviária
    # são independentes. Isso evita gravar velocidades de milhares de km/h.
    if args.tempo_real:
        intervalos = [
            max(INTERVALO_MINIMO, (b[0] - a[0]) / total * rota["duration"])
            for a, b in zip(pontos, pontos[1:])
        ]
    else:
        intervalo = max(INTERVALO_MINIMO, args.duracao / (len(pontos) - 1))
        intervalos = [intervalo] * (len(pontos) - 1)

    print(f"Distância rodoviária (OSRM): {km:.2f} km")
    print(f"Tempo estimado de carro (OSRM): {minutos_reais:.1f} min")
    print(f"Velocidade média de referência: {velocidade_media:.1f} km/h")
    print(f"Posições a enviar: {len(pontos)}")
    print(f"Tempo mínimo de envio: {sum(intervalos) / 60:.1f} min (+ latência)")
    print(f"Dispositivo: {args.dispositivo} | destino: {args.traccar}")
    print("Modo:", "ritmo estimado de viagem" if args.tempo_real else "simulação acelerada")
    if args.somente_rota:
        print("Apenas consulta de rota. Nenhuma posição foi enviada.")
        return

    print("\nSIMULAÇÃO GPS — use exclusivamente dispositivo de TESTE.")
    print(f"Início dos envios: {horario_atual()}", flush=True)

    for i, (metros, lat, lon) in enumerate(pontos):
        # Velocidade de referência do percurso, não medição de um veículo.
        parada = i == 0 or i == len(pontos) - 1
        velocidade = 0.0 if parada else velocidade_media
        a = (lat, lon)
        b = pontos[min(i + 1, len(pontos) - 1)][1:]
        direcao = rumo(a, b) if i < len(pontos) - 1 else 0.0
        enviar_posicao(args.traccar, args.dispositivo, lat, lon, velocidade, direcao)
        print(
            f"[{i+1:04d}/{len(pontos):04d}] "
            f"{metros / total * 100:6.1f}% | {lat:.6f}, {lon:.6f} | "
            f"{velocidade:.1f} km/h (sim.)",
            flush=True,
        )
        if i < len(intervalos):
            time.sleep(intervalos[i])

    print(f"\nChegada em Santa Luzia do Cariri: {horario_atual()}")
    print("Trajeto de teste concluído. Aguarde alguns segundos e consulte o histórico.")


def argumentos():
    parser = argparse.ArgumentParser(description="Simulador GPS de teste: Sumé-PB → Santa Luzia do Cariri (Serra Branca-PB)")
    parser.add_argument("--traccar", default=TRACCAR, help="URL receptora OsmAnd do Traccar (porta 5055)")
    parser.add_argument("--dispositivo", default=DISPOSITIVO, help="Identificador único do GPS de teste")
    parser.add_argument("--nome", default=NOME_DISPOSITIVO, help="Nome exibido no Traccar durante o cadastro")
    parser.add_argument("--api-traccar", default=API_TRACCAR, help="URL da API administrativa do Traccar (porta 8082)")
    parser.add_argument("--osrm", default=OSRM, help="URL base do serviço OSRM")
    modo = parser.add_mutually_exclusive_group()
    modo.add_argument("--duracao", type=float, default=DURACAO_PADRAO, help="duração-alvo acelerada em segundos (padrão: 240)")
    modo.add_argument("--tempo-real", action="store_true", help="enviar no ritmo estimado do percurso, em vez de acelerar")
    acao = parser.add_mutually_exclusive_group()
    acao.add_argument("--somente-rota", action="store_true", help="calcular rota sem transmitir nenhuma posição")
    acao.add_argument("--cadastrar", action="store_true", help="cadastrar o novo GPS no Traccar e sair, sem transmitir posições")
    args = parser.parse_args()
    if not args.dispositivo.strip() or not args.nome.strip():
        parser.error("informe um identificador e nome de GPS.")
    if args.dispositivo.strip() == "CARRO-SB-001":
        parser.error("este simulador é para outro carro; não utilize o ID do simulador anterior.")
    if not math.isfinite(args.duracao) or args.duracao <= 0:
        parser.error("--duracao deve ser positiva e finita.")
    for nome, url in (("--traccar", args.traccar), ("--osrm", args.osrm), ("--api-traccar", args.api_traccar)):
        partes = urlsplit(url)
        if partes.scheme not in ("http", "https") or not partes.hostname or partes.query or partes.fragment:
            parser.error(f"{nome} deve ser uma URL HTTP(S) sem parâmetros ou fragmento.")
    return args


if __name__ == "__main__":
    try:
        executar(argumentos())
    except KeyboardInterrupt:
        print("\nSimulação interrompida. Posições já enviadas continuam no Traccar.")
        sys.exit(130)
    except Exception as erro:
        print(f"\nErro: {erro}", file=sys.stderr)
        sys.exit(1)
