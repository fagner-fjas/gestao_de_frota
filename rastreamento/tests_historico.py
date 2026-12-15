from datetime import date, datetime, timedelta, timezone as utc
from importlib import import_module
from io import StringIO
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

from django.apps import apps
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from frota.models import Motorista, Rota, Veiculo, Viagem
from rastreamento.models import DispositivoGPS, HistoricoAssociacaoGPS
from rastreamento.services.associacoes import associar_dispositivo
from rastreamento.services.client import TraccarResponseError, TraccarUnavailableError
from rastreamento.services.localizacao import LimitePosicoesHistorico, posicoes_por_periodo


INICIO = datetime(2025, 9, 1, 11, tzinfo=utc.utc)
FIM = INICIO + timedelta(hours=2)


def bruto(id=1, horario=INICIO, device=19, valid=True, lat=-7.4, lon=-36.6, speed=10):
    return {
        'id': id, 'deviceId': device, 'valid': valid, 'fixTime': horario.isoformat(),
        'latitude': lat, 'longitude': lon, 'speed': speed,
    }


def normalizado(id=1, horario=INICIO, valido=True):
    return {
        'id': id, 'horario': horario, 'valida': valido,
        'latitude': -7.4 if valido else None, 'longitude': -36.6 if valido else None,
        'velocidade_kmh': 18.5,
    }


@override_settings(TRACCAR_URL='http://traccar:8082', TRACCAR_API_TOKEN='token-teste',
                   TRACCAR_HISTORICO_LIMITE_POSICOES=50000)
class TestePosicoesHistoricas(SimpleTestCase):
    @patch('rastreamento.services.client.requests.get')
    def test_url_e_ordem_real(self, get):
        outro_fuso = utc(timedelta(hours=-3))
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = [
            bruto(2, INICIO + timedelta(minutes=2)),
            bruto(1, INICIO),
            bruto(3, FIM),  # fim exclusivo
            bruto(4, INICIO - timedelta(milliseconds=1)),
        ]
        pontos = posicoes_por_periodo(19, INICIO.astimezone(outro_fuso), FIM.astimezone(outro_fuso))
        url = urlsplit(get.call_args.args[0])
        self.assertEqual(url.path, '/api/positions')
        self.assertEqual(parse_qs(url.query), {
            'deviceId': ['19'], 'from': ['2025-09-01T11:00:00.000Z'], 'to': ['2025-09-01T13:00:00.000Z'],
        })
        self.assertEqual(get.call_args.kwargs['headers']['Authorization'], 'Bearer token-teste')
        self.assertEqual([p['id'] for p in pontos], [1, 2])
        self.assertEqual(pontos[0]['velocidade_kmh'], 18.5)

    @patch('rastreamento.services.client.requests.get')
    def test_invalida_nao_se_transforma_em_coordenada(self, get):
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = [bruto(valid=False, lat=None, lon=None)]
        ponto = posicoes_por_periodo(19, INICIO, FIM)[0]
        self.assertFalse(ponto['valida'])
        self.assertIsNone(ponto['latitude'])
        self.assertIsNone(ponto['longitude'])

    @patch('rastreamento.services.client.requests.get')
    def test_rejeita_payload_inconsistente(self, get):
        get.return_value = Mock(status_code=200)
        casos = [
            [bruto(device=20)], [bruto(lat=99)], [bruto(valid=None)],
            [dict(bruto(), fixTime='inválido')],
            [dict(bruto(), fixTime='2025-09-01T11:00:00')],
            [bruto(), bruto()], [dict(bruto(), id=True)],
        ]
        for caso in casos:
            with self.subTest(caso=caso):
                get.return_value.json.return_value = caso
                with self.assertRaises(TraccarResponseError):
                    posicoes_por_periodo(19, INICIO, FIM)

    @patch('rastreamento.services.client.requests.get')
    @override_settings(TRACCAR_HISTORICO_LIMITE_POSICOES=2)
    def test_limite_servidor_nao_vira_trajeto_parcial(self, get):
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = [bruto(1), bruto(2)]
        with self.assertRaises(LimitePosicoesHistorico):
            posicoes_por_periodo(19, INICIO, FIM)


class TesteHistoricoVeiculo(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.v1 = Veiculo.objects.create(placa='ABC1D23', marca='Teste', modelo='Van',
            ano=2025, tipo=Veiculo.Tipo.VAN, capacidade=10)
        cls.v2 = Veiculo.objects.create(placa='XYZ1A23', marca='Teste', modelo='Van',
            ano=2025, tipo=Veiculo.Tipo.VAN, capacidade=10)
        cls.gps = DispositivoGPS.objects.create(nome='GPS', traccar_id=19, unique_id='TEST-19')
        cls.rota = Rota.objects.create(nome='Centro - Sítio', origem='Centro', destino='Sítio',
            duracao_minutos=20, distancia_km=10)
        cls.motorista = Motorista.objects.create(nome='Motorista', cpf='12345678901',
            data_nascimento=date(1980, 1, 1), cnh_numero='01234567890', cnh_categoria='D',
            cnh_validade=date(2030, 1, 1), telefone='1234')
        cls.gestor = get_user_model().objects.create_user(username='gestor', password='pass')
        cls.gestor.user_permissions.add(Permission.objects.get(
            content_type__app_label='rastreamento', codename='view_dispositivogps'))
        cls.comum = get_user_model().objects.create_user(username='comum', password='pass')

    def setUp(self):
        self.client.force_login(self.gestor)

    def vincular(self, veiculo=None, inicio=INICIO):
        with patch('rastreamento.services.associacoes.timezone.now', return_value=inicio):
            return associar_dispositivo(self.gps.pk, (veiculo or self.v1).pk)

    def criar_viagem(self, **kwargs):
        valores = dict(veiculo=self.v1, rota=self.rota, motorista=self.motorista,
            data_hora_partida=INICIO - timedelta(hours=1))
        valores.update(kwargs)
        return Viagem.objects.create(**valores)

    def consulta(self, **kwargs):
        parametros = dict(veiculo_id=self.v1.pk, modo='periodo',
                          inicio=INICIO.isoformat(), fim=FIM.isoformat())
        parametros.update(kwargs)
        return self.client.get(reverse('historico_dados'), parametros)

    def test_pagina_com_permissao_e_menu(self):
        resposta = self.client.get(reverse('historico_localizacao'))
        self.assertContains(resposta, 'Histórico de localização')
        self.assertContains(resposta, 'Por período')
        self.assertContains(resposta, 'Por viagem')
        self.assertContains(resposta, self.v1.placa)
        self.assertContains(resposta, 'historico.js')
        for elemento in ('historico-painel-filtros', 'historico-painel-detalhes',
                         'historico-lista-viagens', 'historico-lista-trechos',
                         'historico-pontos', 'historico-enquadrar'):
            self.assertContains(resposta, f'id="{elemento}"')

    def test_permissao_em_todos_endpoints(self):
        for nome in ('historico_localizacao', 'historico_dados', 'historico_viagens'):
            url = reverse(nome)
            with self.subTest(nome=nome):
                self.client.logout()
                self.assertEqual(self.client.get(url).status_code, 302)
                self.client.force_login(self.comum)
                self.assertEqual(self.client.get(url).status_code, 403)
                self.client.force_login(self.gestor)
                self.assertEqual(self.client.post(url).status_code, 405)

    def test_filtros_invalidos_e_futuros(self):
        for args in (
            dict(modo='outro'), dict(veiculo_id=-2), dict(fim=INICIO.isoformat()),
            dict(inicio='data-invalida'), dict(fim=(INICIO + timedelta(days=32)).isoformat()),
            dict(fim=(timezone.now() + timedelta(days=1)).isoformat()),
            dict(modo='viagem', viagem_id=''),
        ):
            with self.subTest(args=args):
                with patch('rastreamento.services.historico.posicoes_por_periodo') as remoto:
                    self.assertEqual(self.consulta(**args).status_code, 400)
                    remoto.assert_not_called()
        self.assertEqual(self.consulta(veiculo_id=999999).status_code, 404)

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_sem_vinculo_confirmado_nao_consulta_gps_atual(self, remoto):
        # O vínculo atual criado fora do serviço não prova a associação passada.
        DispositivoGPS.objects.filter(pk=self.gps.pk).update(veiculo=self.v1)
        dados = self.consulta().json()
        self.assertEqual(dados['segmentos'], [])
        self.assertFalse(dados['intervalos_confirmados'])
        self.assertEqual(len(dados['intervalos_sem_vinculo']), 1)
        remoto.assert_not_called()

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_transferencia_nao_expoe_posicoes_do_outro_veiculo(self, remoto):
        self.vincular()
        troca = INICIO + timedelta(hours=1)
        with patch('rastreamento.services.associacoes.timezone.now', return_value=troca):
            associar_dispositivo(self.gps.pk, None)
            associar_dispositivo(self.gps.pk, self.v2.pk)
        self.assertEqual(HistoricoAssociacaoGPS.objects.count(), 2)
        remoto.return_value = []
        dados = self.consulta().json()
        remoto.assert_called_once_with(19, INICIO, troca)
        self.assertEqual(len(dados['intervalos_sem_vinculo']), 1)
        remoto.reset_mock()
        self.consulta(veiculo_id=self.v2.pk)
        remoto.assert_called_once_with(19, troca, FIM)

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_substituicao_gps_separa_segmentos(self, remoto):
        self.vincular()
        segundo = DispositivoGPS.objects.create(nome='Outro', traccar_id=20)
        troca = INICIO + timedelta(hours=1)
        with patch('rastreamento.services.associacoes.timezone.now', return_value=troca):
            associar_dispositivo(self.gps.pk, None)
            associar_dispositivo(segundo.pk, self.v1.pk)
        remoto.side_effect = [[normalizado(1, INICIO)], [normalizado(2, troca)]]
        dados = self.consulta().json()
        self.assertEqual(len(dados['segmentos']), 2)
        self.assertEqual(dados['resumo']['total_posicoes'], 2)
        self.assertEqual(dados['intervalos_sem_vinculo'], [])

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_gps_inativo_ainda_tem_historico_confirmado(self, remoto):
        self.vincular()
        DispositivoGPS.objects.filter(pk=self.gps.pk).update(ativo=False)
        remoto.return_value = []
        self.assertEqual(self.consulta().status_code, 200)
        remoto.assert_called_once_with(19, INICIO, FIM)

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_vinculo_aberto_divergente_bloqueia_dados(self, remoto):
        self.vincular()
        DispositivoGPS.objects.filter(pk=self.gps.pk).update(veiculo=self.v2)
        resposta = self.consulta()
        self.assertEqual(resposta.status_code, 409)
        remoto.assert_not_called()

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_gps_com_sobreposicao_em_outro_veiculo_bloqueia_dados(self, remoto):
        self.vincular()
        HistoricoAssociacaoGPS.objects.create(dispositivo=self.gps, veiculo=self.v2,
            traccar_id=19, inicio=INICIO, fim=FIM)
        self.assertEqual(self.consulta().status_code, 409)
        remoto.assert_not_called()

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_lacunas_e_posicoes_invalidas_nao_sao_interpoladas(self, remoto):
        self.vincular()
        remoto.return_value = [
            normalizado(1, INICIO), normalizado(2, INICIO + timedelta(minutes=2)),
            normalizado(3, INICIO + timedelta(minutes=3), False),
            normalizado(4, INICIO + timedelta(minutes=4)),
            normalizado(5, INICIO + timedelta(minutes=30)),
        ]
        resposta = self.consulta()
        dados = resposta.json()
        self.assertEqual([len(x) for x in dados['segmentos']], [2, 1, 1])
        self.assertEqual(dados['resumo']['total_posicoes'], 4)
        self.assertEqual(dados['resumo']['descartadas'], 1)
        self.assertIn('no-store', resposta['Cache-Control'])

    @override_settings(TRACCAR_API_TOKEN='token-de-teste',
                       TRACCAR_URL='http://traccar:8082')
    @patch('rastreamento.services.client.requests.get')
    def test_integracao_http_fim_a_fim_inclui_apenas_pontos_do_periodo(self, get):
        self.vincular()
        get.return_value = Mock(status_code=200)
        get.return_value.json.return_value = [bruto(), bruto(2, FIM)]
        resposta = self.consulta(inicio='2025-09-01T08:00', fim='2025-09-01T10:00')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json()['resumo']['total_posicoes'], 1)
        parametros = parse_qs(urlsplit(get.call_args.args[0]).query)
        self.assertEqual(parametros['from'], ['2025-09-01T11:00:00.000Z'])

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_erros_distintos_de_resultado_vazio(self, remoto):
        self.vincular()
        remoto.return_value = []
        self.assertEqual(self.consulta().status_code, 200)
        remoto.side_effect = TraccarUnavailableError('erro remoto')
        self.assertEqual(self.consulta().status_code, 503)
        remoto.side_effect = LimitePosicoesHistorico('Período muito extenso')
        self.assertEqual(self.consulta().status_code, 422)

    @patch('rastreamento.services.historico.posicoes_por_periodo')
    def test_consulta_viagem_usa_horarios_reais_nao_agendados(self, remoto):
        self.vincular()
        inicio_real = INICIO + timedelta(minutes=10)
        fim_real = INICIO + timedelta(minutes=40)
        viagem = self.criar_viagem(status=Viagem.Status.CONCLUIDA,
            iniciada_em=inicio_real, finalizada_em=fim_real)
        remoto.return_value = []
        resposta = self.consulta(modo='viagem', viagem_id=viagem.pk)
        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados['viagem']['id'], viagem.pk)
        self.assertEqual(dados['viagem']['motorista'], self.motorista.nome)
        self.assertEqual(dados['viagem']['origem_planejada'], self.rota.origem)
        self.assertEqual(dados['viagem']['destino_planejado'], self.rota.destino)
        self.assertEqual(dados['veiculo']['nome'], self.v1.nome)
        remoto.assert_called_once_with(19, inicio_real, fim_real)

    def test_viagem_legada_e_veiculo_incorreto(self):
        viagem = self.criar_viagem(status=Viagem.Status.CONCLUIDA)
        self.assertEqual(self.consulta(modo='viagem', viagem_id=viagem.pk).status_code, 409)
        self.assertEqual(self.consulta(modo='viagem', viagem_id=viagem.pk,
                                      veiculo_id=self.v2.pk).status_code, 404)
        self.assertEqual(self.consulta(modo='viagem', viagem_id=99999).status_code, 404)

    def test_lista_viagens_filtrada_e_disponibilidade(self):
        boa = self.criar_viagem(status=Viagem.Status.CONCLUIDA, iniciada_em=INICIO, finalizada_em=FIM)
        legada = self.criar_viagem(status=Viagem.Status.CONCLUIDA)
        self.criar_viagem(veiculo=self.v2, status=Viagem.Status.CONCLUIDA,
            iniciada_em=INICIO, finalizada_em=FIM)
        self.criar_viagem()  # AGENDADA não aparece
        resposta = self.client.get(reverse('historico_viagens'), {'veiculo_id': self.v1.pk})
        dados = {v['id']: v['consultavel'] for v in resposta.json()['viagens']}
        self.assertEqual(dados, {boa.pk: True, legada.pk: False})

    @patch('rastreamento.services.historico.posicoes_por_periodo', return_value=[])
    def test_viagem_em_andamento_consulta_ate_agora(self, remoto):
        self.vincular()
        em_andamento = self.criar_viagem(status=Viagem.Status.EM_ANDAMENTO, iniciada_em=INICIO)
        with patch('rastreamento.views_historico.timezone.now', return_value=FIM):
            resposta = self.consulta(modo='viagem', viagem_id=em_andamento.pk)
        self.assertEqual(resposta.status_code, 200)
        remoto.assert_called_once_with(19, INICIO, FIM)

    def test_transicoes_registram_horarios_reais_e_cancelamento(self):
        viagem = self.criar_viagem()
        with patch('frota.views.timezone.now', return_value=INICIO):
            self.client.post(reverse('viagem_status', args=[viagem.pk, 'iniciar']))
        viagem.refresh_from_db()
        self.assertEqual(viagem.iniciada_em, INICIO)
        self.assertIsNone(viagem.finalizada_em)
        # Uma requisição duplicada não modifica o início real.
        with patch('frota.views.timezone.now', return_value=FIM):
            self.client.post(reverse('viagem_status', args=[viagem.pk, 'iniciar']))
            self.client.post(reverse('viagem_status', args=[viagem.pk, 'cancelar']))
        viagem.refresh_from_db()
        self.assertEqual(viagem.iniciada_em, INICIO)
        self.assertEqual(viagem.finalizada_em, FIM)
        self.assertEqual(viagem.status, Viagem.Status.CANCELADA)
        nao_iniciada = self.criar_viagem()
        self.client.post(reverse('viagem_status', args=[nao_iniciada.pk, 'cancelar']))
        nao_iniciada.refresh_from_db()
        self.assertIsNone(nao_iniciada.iniciada_em)
        self.assertIsNone(nao_iniciada.finalizada_em)

    def test_transicao_concluir_usa_horario_real(self):
        viagem = self.criar_viagem()
        with patch('frota.views.timezone.now', return_value=INICIO):
            self.client.post(reverse('viagem_status', args=[viagem.pk, 'iniciar']))
        with patch('frota.views.timezone.now', return_value=FIM):
            self.client.post(reverse('viagem_status', args=[viagem.pk, 'concluir']))
        viagem.refresh_from_db()
        self.assertEqual(viagem.status, Viagem.Status.CONCLUIDA)
        self.assertEqual((viagem.iniciada_em, viagem.finalizada_em), (INICIO, FIM))

    def test_migracao_preserva_vinculo_sem_inventar_passado(self):
        DispositivoGPS.objects.filter(pk=self.gps.pk).update(veiculo=self.v1)
        migracao = import_module('rastreamento.migrations.0003_historicoassociacaogps')
        with patch.object(migracao.timezone, 'now', return_value=FIM):
            migracao.registrar_vinculos_confirmados(apps, SimpleNamespace(connection=connection))
        vinculo = HistoricoAssociacaoGPS.objects.get()
        self.assertEqual(vinculo.veiculo_id, self.v1.pk)
        self.assertEqual(vinculo.inicio, FIM)
        self.assertIsNone(vinculo.fim)

    def test_confirmar_inicio_anterior_requer_confirmacao_e_nao_cria_sobreposicao(self):
        self.vincular(inicio=FIM)
        vinculo = HistoricoAssociacaoGPS.objects.get()
        with self.assertRaises(CommandError):
            call_command('confirmar_inicio_vinculo_gps', vinculo.pk, INICIO.isoformat())
        call_command('confirmar_inicio_vinculo_gps', vinculo.pk, INICIO.isoformat(),
            confirmar=True, stdout=StringIO())
        vinculo.refresh_from_db()
        self.assertEqual(vinculo.inicio, INICIO)
        outro = DispositivoGPS.objects.create(nome='Outro', traccar_id=77)
        HistoricoAssociacaoGPS.objects.create(dispositivo=outro, veiculo=self.v1, traccar_id=77,
            inicio=INICIO - timedelta(days=2), fim=INICIO - timedelta(hours=1))
        with self.assertRaises(CommandError):
            call_command('confirmar_inicio_vinculo_gps', vinculo.pk,
                (INICIO - timedelta(days=1)).isoformat(), confirmar=True)
