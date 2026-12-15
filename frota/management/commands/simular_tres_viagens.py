"""Simulador de 3 viagens distintas para o ambiente local de desenvolvimento.

Coloque em frota/management/commands/simular_tres_viagens.py.
Não cria usuários nem credenciais de acesso; usa o gestor autenticado.
Confirme que TODOS os três GPS selecionados são de TESTE e pare outros emissores.
"""

import bisect
import getpass
import heapq
import math
import time
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from frota.forms import ViagemForm
from frota.models import Endereco, Motorista, Passageiro, PontoRota, Rota, Veiculo, Viagem
from frota.services.roteamento import calcular_percurso, coordenadas_endereco
from rastreamento.models import DispositivoGPS, HistoricoAssociacaoGPS
from rastreamento.services.dispositivos import listar_dispositivos
from rastreamento.services.associacoes import associar_dispositivo
from rastreamento.services.sincronizacao import sincronizar_dispositivos
from frota.services.agenda import conflitos_de_agenda

# Centros aproximados das sedes urbanas: (latitude, longitude).
# A geometria rodoviária é consultada no OSRM do projeto.
SERRA_BRANCA = (-7.4803, -36.6660)
SUME = (-7.67288, -36.88039)
MONTEIRO = (-7.892, -37.1232)
SAO_JOAO_CARIRI = (-7.39, -36.53)  # referência aproximada da sede no mapa IBGE
ROTAS = (
    ("Serra Branca", SERRA_BRANCA, "Sumé", SUME),
    ("Sumé", SUME, "Monteiro", MONTEIRO),
    ("Serra Branca", SERRA_BRANCA, "São João do Cariri", SAO_JOAO_CARIRI),
)
PORTA_GPS = "http://traccar:5055/"
TEMPO_PADRAO = 240.0
PASSO_METROS = 200.0
TOLERANCIA_CURVAS = 15.0
KNOTS_PARA_KMH = 1.852
RAIO_TERRA = 6371000.0


def distancia(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2)
    return 2 * RAIO_TERRA * math.asin(math.sqrt(min(1.0, max(0.0, h))))


def vertices_importantes(geometria):
    """Preserva as curvas relevantes da geometria original do OSRM."""
    lat0, lon0 = geometria[0]
    escala = RAIO_TERRA * math.cos(math.radians(lat0))
    xy = [(math.radians(lon-lon0)*escala, math.radians(lat-lat0)*RAIO_TERRA)
          for lat, lon in geometria]
    manter = {0, len(xy)-1}
    pilha = [(0, len(xy)-1)]
    while pilha:
        inicio, fim = pilha.pop()
        ax, ay = xy[inicio]
        bx, by = xy[fim]
        dx, dy = bx-ax, by-ay
        norma = dx*dx + dy*dy
        maximo, indice = -1.0, None
        for i in range(inicio+1, fim):
            px, py = xy[i]
            t = max(0.0, min(1.0, ((px-ax)*dx+(py-ay)*dy)/norma)) if norma else 0
            erro = math.hypot(px-ax-t*dx, py-ay-t*dy)
            if erro > maximo:
                maximo, indice = erro, i
        if indice is not None and maximo > TOLERANCIA_CURVAS:
            manter.add(indice)
            pilha.extend([(inicio, indice), (indice, fim)])
    return sorted(manter)


def pontos_da_rota(especificacao):
    """Usa o mesmo serviço de roteamento que a tela de rotas."""
    _, origem, _, destino = especificacao
    rota = calcular_percurso([(origem[1], origem[0]), (destino[1], destino[0])])
    metros, segundos = rota["distancia_total_m"], rota["duracao_total_s"]
    if not (isinstance(metros, (int, float)) and math.isfinite(metros) and 5000 <= metros <= 150000
            and isinstance(segundos, (int, float)) and math.isfinite(segundos) and segundos > 0):
        raise CommandError("Distância/duração inesperada; não será criada uma viagem.")
    linha = rota["trechos"][0]["linha"]
    geo = []
    for lon, lat in linha:
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise CommandError("Coordenada inválida do roteador.")
        ponto = (lat, lon)
        if not geo or geo[-1] != ponto:
            geo.append(ponto)
    if (len(geo) < 2 or distancia(geo[0], origem) > 2000
            or distancia(geo[-1], destino) > 2000):
        raise CommandError("Geometria não corresponde aos extremos da viagem.")

    acumulado = [0.0]
    for a, b in zip(geo, geo[1:]):
        acumulado.append(acumulado[-1] + distancia(a, b))
    total = acumulado[-1]
    if total <= 0:
        raise CommandError("Não há deslocamento no percurso calculado.")
    divisoes = math.ceil(total / PASSO_METROS)
    alvos = {total * i / divisoes for i in range(1, divisoes)}
    alvos.update(acumulado[i] for i in vertices_importantes(geo))
    alvos.update((0.0, total))
    pontos = []
    for d in sorted(alvos):
        if d == total:
            pontos.append(geo[-1])
            continue
        i = min(len(geo)-2, bisect.bisect_right(acumulado, d)-1)
        tamanho = acumulado[i+1]-acumulado[i]
        t = (d-acumulado[i])/tamanho if tamanho else 0
        pontos.append(tuple(a+(b-a)*t for a,b in zip(geo[i],geo[i+1])))
    if not 2 <= len(pontos) <= 1500:
        raise CommandError("Quantidade de posições fora do limite de segurança.")
    return metros, segundos, pontos


def criar_ou_reusar_rota(especificacao, metros, segundos):
    """Cria uma rota rotulada como teste; nunca altera uma rota existente."""
    cidade_a, origem, cidade_b, destino = especificacao
    nome_rota = f"[TESTE GPS] {cidade_a} - {cidade_b}"
    existente = Rota.objects.filter(nome=nome_rota).first()
    if existente:
        pontos = existente.pontos_percurso()
        coords = [coordenadas_endereco(p.endereco) for p in pontos]
        esperado = [[origem[1], origem[0]], [destino[1], destino[0]]]
        if not existente.ativa or len(coords) != 2 or any(
            a is None or any(abs(x-y) > 0.00001 for x,y in zip(a,b))
            for a,b in zip(coords, esperado)
        ):
            raise CommandError(f"A rota de teste #{existente.pk} foi modificada. Revise antes de reutilizar.")
        return existente

    enderecos = []
    for cidade, (lat, lon) in ((cidade_a, origem), (cidade_b, destino)):
        e = Endereco(titulo=f"{cidade} - PB (GPS teste)", cidade=cidade, uf="PB",
                     latitude=Decimal(str(lat)), longitude=Decimal(str(lon)))
        e.full_clean()
        e.save()
        enderecos.append(e)
    rota = Rota(nome=nome_rota, origem=f"{cidade_a} - PB", destino=f"{cidade_b} - PB",
                endereco_origem=enderecos[0], endereco_destino=enderecos[1],
                distancia_km=(Decimal(str(metros))/1000).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP),
                duracao_minutos=max(1, math.ceil(segundos/60)),
                observacoes="Rota exclusiva de simulação GPS. Não é operação de transporte real.",
                ativa=True)
    rota.full_clean()
    rota.save()
    for ordem, (nome, e) in enumerate(zip((rota.origem, rota.destino), enderecos), 1):
        PontoRota.objects.create(rota=rota, ordem=ordem, nome=nome, endereco=e)
    return rota


def enviar_posicao(url, gps, ponto, velocidade_kmh):
    lat, lon = ponto
    instante = int(time.time() * 1000)
    qs = urlencode({"id": gps.unique_id, "lat": f"{lat:.7f}", "lon": f"{lon:.7f}",
                    "timestamp": instante, "speed": f"{velocidade_kmh/KNOTS_PARA_KMH:.3f}",
                    "valid": "true", "mock": "true"})
    req = Request(url.rstrip("/") + "/?" + qs, headers={"User-Agent": "GestaoFrota-ViagemTeste/1.0"})
    with urlopen(req, timeout=10) as resposta:
        if resposta.status != 200:
            raise CommandError(f"Traccar respondeu HTTP {resposta.status}.")


def verificar_vinculo(gps, veiculo, inicio=None):
    """Exige vínculo já confirmado; não muda GPS nem inventa histórico."""
    atual = DispositivoGPS.objects.get(pk=gps.pk)
    if (not atual.ativo or atual.veiculo_id != veiculo.pk or atual.unique_id != gps.unique_id
            or atual.traccar_id != gps.traccar_id):
        raise CommandError("O cadastro ou a associação GPS mudou; simulação interrompida.")
    vinculos = list(HistoricoAssociacaoGPS.objects.filter(
        dispositivo=atual, fim__isnull=True,
    ))
    instante = inicio if inicio is not None else timezone.now()
    if (len(vinculos) != 1 or vinculos[0].veiculo_id != veiculo.pk
            or vinculos[0].traccar_id != gps.traccar_id or vinculos[0].inicio > instante
            or HistoricoAssociacaoGPS.objects.filter(
                veiculo=veiculo, fim__isnull=True,
            ).exclude(pk=vinculos[0].pk).exists()):
        raise CommandError("GPS sem associação histórica confirmada e coerente. Associe pelo menu GPS antes do teste.")


def reservar_veiculo(gps):
    """Mantém vínculo existente; cria carro DEMO exclusivamente se necessário."""
    gps.refresh_from_db()
    if not gps.ativo:
        raise CommandError(f"GPS {gps.unique_id} está administrativamente inativo.")
    if gps.veiculo_id:
        veiculo = Veiculo.objects.select_for_update().get(pk=gps.veiculo_id)
        if veiculo.situacao != Veiculo.Situacao.DISPONIVEL:
            raise CommandError(f"Veículo {veiculo.placa} do GPS {gps.unique_id} indisponível.")
    else:
        # Não associa automaticamente um GPS a um veículo real sem vínculo.
        nome = f"DEMO GPS {gps.unique_id}"[:100]
        veiculo = Veiculo.objects.filter(nome=nome, situacao=Veiculo.Situacao.DISPONIVEL,
                                         traccar_device_id__isnull=True,
                                         dispositivo_gps__isnull=True).first()
        if veiculo is None:
            for n in range(1, 100):
                placa = f"TST3A{n:02d}"
                if not Veiculo.objects.filter(placa=placa).exists():
                    break
            else:
                raise CommandError("Sem placas reservadas para carros de teste.")
            veiculo = Veiculo(nome=nome, placa=placa, marca="DEMO", modelo="Carro DEMO",
                              ano=2024, tipo=Veiculo.Tipo.CARRO, capacidade=4)
            veiculo.full_clean()
            veiculo.save()
    # Serviço oficial: preserva os vínculos existentes e cria início de
    # cobertura histórica apenas se ainda não houver vínculo confirmado.
    associar_dispositivo(gps.pk, veiculo.pk)
    gps.refresh_from_db()
    verificar_vinculo(gps, veiculo)
    return veiculo


def escolher_motorista(partida, rota, usados):
    candidatos = Motorista.objects.filter(
        Q(nome__icontains="demo") | Q(nome__icontains="teste"),
        ativo=True, cnh_validade__gte=timezone.localdate(partida),
    ).exclude(pk__in=usados).order_by("pk")
    for m in candidatos:
        if (not Viagem.objects.filter(status=Viagem.Status.EM_ANDAMENTO, motorista=m).exists()
                and not conflitos_de_agenda(partida, rota, None, m, [])):
            return m
    # Identificadores deliberadamente fictícios, conforme a convenção DEMO do projeto.
    for n in range(1, 100):
        cpf, cnh = f"000.000.000-{n:02d}", f"000000000{n:02d}"
        if Motorista.objects.filter(Q(cpf=cpf) | Q(cnh_numero=cnh)).exists():
            continue
        m = Motorista(nome=f"Motorista TESTE GPS {n:02d}", cpf=cpf, cnh_numero=cnh,
                      data_nascimento=date(1990, 1, 1), cnh_categoria="B",
                      cnh_validade=timezone.localdate()+timedelta(days=3650),
                      telefone="00000000000", email="", ativo=True)
        m.full_clean()
        m.save()
        return m
    raise CommandError("Não foi possível reservar um motorista de demonstração.")


def escolher_passageiros(partida, rota, usados, capacidade):
    quantidade = min(2, capacidade)
    if quantidade < 1:
        raise CommandError("Veículo sem capacidade para passageiros.")
    saida = []
    candidatos = Passageiro.objects.filter(
        Q(nome__icontains="demo") | Q(nome__icontains="teste"), ativo=True,
    ).exclude(pk__in=usados).order_by("pk")
    for p in candidatos:
        if (not Viagem.objects.filter(status=Viagem.Status.EM_ANDAMENTO, passageiros=p).exists()
                and not conflitos_de_agenda(partida, rota, None, None, [p])):
            saida.append(p)
            if len(saida) == quantidade:
                return saida
    for n in range(1, 1000):
        documento = f"DEMO-GPS-{n:03d}"
        if Passageiro.objects.filter(documento=documento).exists():
            continue
        p = Passageiro(nome=f"Passageiro TESTE GPS {n:03d}", documento=documento,
                       telefone="00000000000", ativo=True)
        p.full_clean()
        p.save()
        saida.append(p)
        if len(saida) == quantidade:
            return saida
    raise CommandError("Não foi possível reservar passageiros de demonstração.")


class Command(BaseCommand):
    help = "Simula 3 viagens únicas, com 3 GPS existentes e 3 carros diferentes."

    def add_arguments(self, parser):
        parser.add_argument("--listar", action="store_true", help="Consulta os dispositivos sem modificar registros.")
        parser.add_argument("--gps", nargs=3, help="Escolha três IDs únicos caso o Traccar possua mais de três.")
        parser.add_argument("--usuario", help="Usuário Django com permissão de histórico.")
        parser.add_argument("--duracao", type=float, default=TEMPO_PADRAO, help="Duração-alvo simultânea em segundos (padrão 240).")
        parser.add_argument("--traccar-gps", default=PORTA_GPS, help="URL receptora OsmAnd no container.")
        parser.add_argument("--confirmar", action="store_true", help="Confirma uso exclusivo dos GPS de demonstração.")

    def abrir_sessao(self, usuario):
        user = get_user_model().objects.filter(username=usuario, is_active=True).first()
        if not user or not user.has_perm("rastreamento.view_dispositivogps"):
            raise CommandError("Escolha um usuário ativo que tenha acesso ao histórico (gestor/superusuário).")
        senha = getpass.getpass(f"Senha Django de {usuario} (entrada oculta): ")
        # Cliente interno do Django: autentica com as credenciais do operador e
        # chama as views reais no banco de desenvolvimento. Nenhuma API de
        # motorista ou mecanismo de bypass de autenticação é adicionado.
        cliente = Client(enforce_csrf_checks=True, HTTP_HOST="localhost")
        if not cliente.login(username=usuario, password=senha):
            raise CommandError("Falha no login Django; nenhuma viagem criada.")
        return cliente

    def acao(self, cliente, viagem, acao, esperado):
        detalhe = cliente.get(reverse("viagem_detalhe", args=[viagem.pk]))
        if detalhe.status_code != 200:
            raise CommandError(f"Não foi possível abrir o detalhe da viagem (HTTP {detalhe.status_code}).")
        cookie = cliente.cookies.get(settings.CSRF_COOKIE_NAME)
        if not cookie:
            raise CommandError("Não foi possível obter o token CSRF da viagem.")
        resp = cliente.post(reverse("viagem_status", args=[viagem.pk, acao]),
                            HTTP_X_CSRFTOKEN=cookie.value)
        viagem.refresh_from_db()
        if resp.status_code != 302 or viagem.status != esperado:
            raise CommandError(f"Ação {acao} recusada (HTTP {resp.status_code}, status {viagem.status}).")

    def conferir_historico(self, cliente, viagem, esperadas):
        """Consulta o MESMO endpoint usado pelo filtro Por viagem."""
        parametros = {"veiculo_id": viagem.veiculo_id, "modo": "viagem", "viagem_id": viagem.pk}
        ultimo = None
        for tentativa in range(3):
            resp = cliente.get(reverse("historico_dados"), parametros)
            try:
                dados = resp.json()
            except ValueError:
                dados = {}
            if resp.status_code != 200:
                ultimo = f"HTTP {resp.status_code}: {dados.get('erro', 'resposta inesperada')}"
            else:
                n = dados.get("resumo", {}).get("total_posicoes", 0)
                sem_vinculo = dados.get("intervalos_sem_vinculo", [])
                if n >= esperadas and not sem_vinculo:
                    self.stdout.write(self.style.SUCCESS(f"Histórico por viagem funcionou: {n} posições válidas."))
                    if n != esperadas:
                        self.stdout.write(self.style.WARNING("Há posições adicionais no intervalo; verifique se outro emissor usou o mesmo GPS."))
                    return
                ultimo = f"{n}/{esperadas} posições; intervalos sem vínculo: {len(sem_vinculo)}"
            if tentativa < 2:
                time.sleep(3)
        raise CommandError(f"Viagem concluída e preservada, mas histórico não validado integralmente: {ultimo}.")

    def selecionar_remotos(self, identificadores):
        dispositivos = listar_dispositivos()
        ids = {d.get("uniqueId"): d for d in dispositivos if d.get("uniqueId")}
        if len(ids) != len(dispositivos):
            raise CommandError("Traccar retornou identificadores ausentes ou repetidos.")
        if identificadores:
            if len(set(identificadores)) != 3 or not all(i in ids for i in identificadores):
                raise CommandError("Informe três identificadores únicos que existam no Traccar.")
            return [ids[i] for i in identificadores]
        if len(dispositivos) != 3:
            raise CommandError(f"Foram encontrados {len(dispositivos)} GPS; use --listar e --gps ID1 ID2 ID3.")
        return sorted(dispositivos, key=lambda d: d["id"])

    def cancelar(self, cliente, viagem):
        try:
            viagem.refresh_from_db()
            if viagem.status in (Viagem.Status.AGENDADA, Viagem.Status.EM_ANDAMENTO):
                self.acao(cliente, viagem, "cancelar", Viagem.Status.CANCELADA)
                self.stderr.write(f"Viagem de teste #{viagem.pk} cancelada; não houve conclusão falsa.")
        except Exception as erro:
            self.stderr.write(f"Falha ao cancelar viagem #{viagem.pk}: {erro}. Revise /viagens/{viagem.pk}/.")

    def handle(self, *args, **op):
        if not settings.DEBUG:
            raise CommandError("Simulação permitida apenas em ambiente de desenvolvimento.")
        try:
            if op["listar"]:
                for remoto in listar_dispositivos():
                    local = DispositivoGPS.objects.filter(traccar_id=remoto["id"]).select_related("veiculo").first()
                    vinculo = local.veiculo.placa if local and local.veiculo_id else "sem veículo"
                    self.stdout.write(f'{remoto["id"]} | {remoto["uniqueId"]} | {remoto["name"]} | {vinculo}')
                return
            remotos = self.selecionar_remotos(op["gps"])
        except Exception as erro:
            raise CommandError(str(erro)) from erro

        duracao = op["duracao"]
        if not math.isfinite(duracao) or not 10 <= duracao <= 3600:
            raise CommandError("Duração-alvo deve estar entre 10 e 3600 segundos.")
        url = op["traccar_gps"]
        partes = urlsplit(url)
        if partes.scheme != "http" or not partes.hostname or partes.query or partes.fragment:
            raise CommandError("URL OsmAnd inválida.")

        # Exibe plano antes de qualquer alteração permanente.
        self.stdout.write("PLANO DE TESTE - não misturar com telemetria real:")
        for d, est in zip(remotos, ROTAS):
            self.stdout.write(f'{d["uniqueId"]} | {d["name"]} => {est[0]} → {est[2]}')
        self.stdout.write("Serão preservadas associações existentes; GPS sem veículo receberá um carro DEMO.")
        self.stdout.write("Motoristas e passageiros serão de demonstração. Desligue outros emissores desses três GPS.")
        if not op["confirmar"] and input("Confirme que todos são GPS de TESTE (SIMULAR): ").strip() != "SIMULAR":
            raise CommandError("Operação cancelada antes das alterações.")

        # Pré-calcula todas as rotas. Respeita limite de uma consulta/segundo do
        # serviço público e evita iniciar viagens sem geometria rodoviária.
        trajetos = []
        for i, especificacao in enumerate(ROTAS):
            if i:
                time.sleep(1.2)
            self.stdout.write(f"Calculando {especificacao[0]} → {especificacao[2]}...")
            try:
                trajetos.append(pontos_da_rota(especificacao))
            except Exception as erro:
                raise CommandError(f"Falha no roteamento de {especificacao[0]} → {especificacao[2]}: {erro}") from erro

        usuario = op["usuario"] or input("Usuário gestor Django: ").strip()
        cliente = self.abrir_sessao(usuario)
        planos = []
        falhas = []
        preparado = False
        try:
            # A sincronização existente impede reutilização silenciosa de IDs.
            # Todos os cadastros/associações/agendamentos são atômicos.
            with transaction.atomic():
                sincronizar_dispositivos()
                partida = timezone.now() + timedelta(seconds=10)
                motoristas_usados, passageiros_usados = set(), set()
                for remoto, espec, (metros, segundos, pontos) in zip(remotos, ROTAS, trajetos):
                    gps = DispositivoGPS.objects.select_for_update().get(traccar_id=remoto["id"])
                    if gps.unique_id != remoto["uniqueId"]:
                        raise CommandError(f"Identidade divergente para GPS {remoto['id']}.")
                    v = reservar_veiculo(gps)
                    if Viagem.objects.filter(veiculo=v, status=Viagem.Status.EM_ANDAMENTO).exists():
                        raise CommandError(f"{v.placa} já possui uma viagem em andamento.")
                    rota = criar_ou_reusar_rota(espec, metros, segundos)
                    m = escolher_motorista(partida, rota, motoristas_usados)
                    ps = escolher_passageiros(partida, rota, passageiros_usados, v.capacidade)
                    form = ViagemForm({"data_hora_partida": partida, "rota": rota.pk, "veiculo": v.pk,
                                       "motorista": m.pk, "passageiros": [p.pk for p in ps]})
                    if not form.is_valid():
                        detalhes = "; ".join(f"{k}: {', '.join(vv)}" for k,vv in form.errors.items())
                        raise CommandError(f"Agendamento recusado para {v.placa}: {detalhes}")
                    viagem = form.save()
                    motoristas_usados.add(m.pk)
                    passageiros_usados.update(p.pk for p in ps)
                    planos.append(dict(viagem=viagem, gps=gps, veiculo=v, pontos=pontos,
                                       intervalo=max(1.0, duracao/(len(pontos)-1)),
                                       velocidade=metros/segundos*3.6, enviados=0, concluida=False))
            preparado = True
            for plano in planos:
                vi = plano["viagem"]
                self.stdout.write(f"AGENDADA #{vi.pk} | {vi.veiculo.placa} | {plano['gps'].unique_id} | {vi.rota.nome} | {vi.motorista.nome} | passageiros: {vi.passageiros.count()}")
            time.sleep(max(0, (partida-timezone.now()).total_seconds()))

            # Inicia pelos mesmos POSTs autenticados que o gestor usa.
            for plano in planos:
                vi = plano["viagem"]
                verificar_vinculo(plano["gps"], plano["veiculo"])
                self.acao(cliente, vi, "iniciar", Viagem.Status.EM_ANDAMENTO)
                if not vi.iniciada_em or vi.finalizada_em is not None:
                    raise CommandError(f"Viagem #{vi.pk} não registrou o início real.")
                self.stdout.write(f"EM ANDAMENTO #{vi.pk} | {timezone.localtime(vi.iniciada_em).isoformat()}")

            # Intercala as três viagens em um único laço sem threads no banco.
            # Cada GPS recebe timestamps atuais e seu próprio percurso.
            time.sleep(1)
            fila = [(time.monotonic(), i) for i in range(len(planos))]
            heapq.heapify(fila)
            while fila:
                devido, i = heapq.heappop(fila)
                time.sleep(max(0, devido-time.monotonic()))
                plano = planos[i]
                vi, gps, v = plano["viagem"], plano["gps"], plano["veiculo"]
                try:
                    verificar_vinculo(gps, v, vi.iniciada_em)
                    if Viagem.objects.get(pk=vi.pk).status != Viagem.Status.EM_ANDAMENTO:
                        raise CommandError("Viagem foi alterada externamente.")
                    j = plano["enviados"]
                    if j == len(plano["pontos"]):
                        # Este evento ocorre depois do último GPS, para que o
                        # timestamp final esteja estritamente antes do término.
                        self.acao(cliente, vi, "concluir", Viagem.Status.CONCLUIDA)
                        if not vi.finalizada_em or vi.finalizada_em <= vi.iniciada_em:
                            raise CommandError("Conclusão sem intervalo real válido.")
                        plano["concluida"] = True
                        self.stdout.write(self.style.SUCCESS(f"CONCLUÍDA #{vi.pk} | {plano['enviados']} posições enviadas"))
                        continue
                    pontos = plano["pontos"]
                    enviar_posicao(url, gps, pontos[j], 0.0 if j in (0, len(pontos)-1) else plano["velocidade"])
                    plano["enviados"] += 1
                    self.stdout.write(f"#{vi.pk} {v.placa} [{j+1}/{len(pontos)}] {pontos[j][0]:.6f}, {pontos[j][1]:.6f}")
                    self.stdout.flush()
                    atraso = 2.0 if plano["enviados"] == len(pontos) else plano["intervalo"]
                    heapq.heappush(fila, (time.monotonic()+atraso, i))
                except Exception as erro:
                    falhas.append(f"#{vi.pk}: {erro}")
                    self.cancelar(cliente, vi)

            # Valida as três consultas reais pelo endpoint do histórico.
            for plano in planos:
                if plano["concluida"]:
                    try:
                        self.conferir_historico(cliente, plano["viagem"], plano["enviados"])
                        self.stdout.write(self.style.SUCCESS(f"Histórico confirmado para viagem #{plano['viagem'].pk}."))
                    except Exception as erro:
                        falhas.append(f"#{plano['viagem'].pk}: {erro}")
            total = sum(p["concluida"] for p in planos)
            self.stdout.write(f"Resumo: {total}/3 viagens concluídas; {sum(p['enviados'] for p in planos)} posições enviadas.")
            if falhas:
                raise CommandError("Falhas preservadas para revisão: " + "; ".join(falhas))
        except (Exception, KeyboardInterrupt) as erro:
            # Em falha de preparação/início/interrupção, cancela apenas os
            # agendamentos do lote que efetivamente chegaram a ser gravados.
            for plano in planos:
                if preparado and Viagem.objects.filter(pk=plano["viagem"].pk).exists():
                    self.cancelar(cliente, plano["viagem"])
            raise CommandError(str(erro) or "Simulação interrompida.") from erro
        finally:
            cliente.logout()
