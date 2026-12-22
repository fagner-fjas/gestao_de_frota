from datetime import date, timedelta
from io import StringIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import AcessoMotorista, Motorista, Pacote, Passageiro, PresencaViagem, Rota, Veiculo, Viagem


class PainelMotoristaTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        U = get_user_model()
        cls.usuario = U.objects.create_user('condutor', password='senha')
        cls.outro_usuario = U.objects.create_user('outro_condutor', password='senha')
        cls.comum = U.objects.create_user('comum', password='senha')
        cls.gestor = U.objects.create_superuser('gestor', 'gestor@example.invalid', 'senha')
        cls.motorista = Motorista.objects.create(nome='João Silva', cpf='11111111111', telefone='123',
            data_nascimento=date(1990, 1, 1), cnh_numero='11111111111',
            cnh_categoria='D', cnh_validade=timezone.localdate()+timedelta(days=365))
        cls.outro = Motorista.objects.create(nome='Outro Motorista', cpf='22222222222', telefone='123',
            data_nascimento=date(1990, 1, 1), cnh_numero='22222222222',
            cnh_categoria='D', cnh_validade=timezone.localdate()+timedelta(days=365))
        AcessoMotorista.objects.create(usuario=cls.usuario, motorista=cls.motorista)
        AcessoMotorista.objects.create(usuario=cls.outro_usuario, motorista=cls.outro)
        cls.rota = Rota.objects.create(nome='Rota Serra Branca', origem='Serra Branca', destino='Sumé', distancia_km=30, duracao_minutos=45)
        cls.rota2 = Rota.objects.create(nome='Rota Outro Motorista', origem='Sumé', destino='Monteiro', distancia_km=30, duracao_minutos=45)
        cls.veiculo = Veiculo.objects.create(placa='ABC1234', marca='Fiat', modelo='Van', ano=2020, tipo='VAN', capacidade=12)
        cls.veiculo2 = Veiculo.objects.create(placa='XYZ1234', marca='Fiat', modelo='Van', ano=2020, tipo='VAN', capacidade=12)
        cls.p1 = Passageiro.objects.create(nome='Maria Alves', documento='001', telefone='123')
        cls.p2 = Passageiro.objects.create(nome='Pedro Lima', documento='002', telefone='123')
        cls.p3 = Passageiro.objects.create(nome='Passageiro externo', documento='003', telefone='123')
        cls.partida = timezone.localtime().replace(hour=8, minute=0, second=0, microsecond=0)
        cls.viagem = Viagem.objects.create(rota=cls.rota, motorista=cls.motorista, veiculo=cls.veiculo, data_hora_partida=cls.partida)
        cls.viagem.passageiros.add(cls.p1, cls.p2)
        cls.viagem2 = Viagem.objects.create(rota=cls.rota2, motorista=cls.outro, veiculo=cls.veiculo2, data_hora_partida=cls.partida)
        cls.viagem2.passageiros.add(cls.p3)

    def setUp(self):
        self.client.force_login(self.usuario)

    def lista(self):
        return reverse('motorista_painel_lista')

    def detalhe(self, viagem=None):
        return reverse('motorista_painel_detalhe', args=[(viagem or self.viagem).pk])

    def acao(self, operacao, viagem=None):
        return reverse('motorista_painel_acao', args=[(viagem or self.viagem).pk, operacao])

    def dados(self, faltas=()):
        return {'confirmar_chamada': '1', 'previstos': [self.p1.pk, self.p2.pk], 'faltas': list(faltas)}

    def test_login_direto_e_bloqueio_administrativo(self):
        self.client.logout()
        resposta = self.client.post(reverse('login'), {'username':'condutor','password':'senha'})
        self.assertRedirects(resposta, self.lista())
        self.assertEqual(self.client.get(reverse('viagem_lista')).status_code, 403)
        self.assertEqual(self.client.post(reverse('viagem_status', args=[self.viagem2.pk,'iniciar'])).status_code, 403)
        self.assertEqual(self.client.get(reverse('passageiro_lista')).status_code, 403)
        self.assertRedirects(self.client.get(reverse('plataforma')), self.lista())

    def test_lista_isolada_e_hoje_apenas(self):
        Viagem.objects.create(rota=self.rota2, motorista=self.motorista, veiculo=self.veiculo,
                              data_hora_partida=self.partida+timedelta(days=1))
        resposta = self.client.get(self.lista())
        self.assertContains(resposta, self.rota.nome)
        self.assertNotContains(resposta, self.rota2.nome)
        self.assertNotContains(resposta, 'demonstração')
        self.assertEqual(self.client.get(self.detalhe(self.viagem2)).status_code, 404)
        self.assertEqual(self.client.post(self.acao('iniciar', self.viagem2), self.dados()).status_code, 404)

    def test_acesso_gestor_e_usuarios_sem_vinculo(self):
        self.client.force_login(self.comum)
        self.assertEqual(self.client.get(self.lista()).status_code, 403)
        self.client.force_login(self.gestor)
        self.assertContains(self.client.get(self.lista(), {'motorista':self.outro.pk}), self.rota2.nome)
        self.assertNotContains(self.client.get(self.lista(), {'motorista':self.outro.pk}), self.rota.nome)

    def test_chamada_proposta_sem_gravar_e_transicoes(self):
        resposta = self.client.get(self.detalhe())
        self.assertContains(resposta, self.p1.nome)
        self.assertContains(resposta, 'id="present-count">2')
        self.assertFalse(PresencaViagem.objects.exists())
        self.assertRedirects(self.client.post(self.acao('iniciar'),self.dados([self.p1.pk])), self.detalhe())
        self.viagem.refresh_from_db()
        self.veiculo.refresh_from_db()
        self.assertEqual(self.viagem.status, Viagem.Status.EM_ANDAMENTO)
        self.assertEqual(self.veiculo.situacao, Veiculo.Situacao.EM_VIAGEM)
        self.assertIsNotNone(self.viagem.iniciada_em)
        self.assertEqual(dict(self.viagem.presencas.values_list('passageiro_id','presente')), {self.p1.pk:False,self.p2.pk:True})
        self.assertEqual(self.viagem.presencas.first().registrado_por, self.usuario)
        self.assertRedirects(self.client.post(self.acao('concluir'), self.dados()), self.detalhe())
        self.viagem.refresh_from_db()
        self.veiculo.refresh_from_db()
        self.assertEqual(self.viagem.status, Viagem.Status.CONCLUIDA)
        self.assertEqual(self.veiculo.situacao, Veiculo.Situacao.DISPONIVEL)
        self.assertIsNotNone(self.viagem.finalizada_em)
        self.assertEqual(self.viagem.presencas.filter(presente=True).count(), 2)
        self.assertEqual(self.client.post(self.acao('concluir'),self.dados([self.p2.pk])).status_code, 400)
        self.assertEqual(self.viagem.presencas.filter(presente=True).count(), 2)
        self.assertNotContains(self.client.get(self.detalhe()), 'name="faltas"')
        self.client.force_login(self.gestor)
        self.assertContains(self.client.get(reverse('viagem_detalhe', args=[self.viagem.pk])), 'Lista de presença')

    def test_dados_invalidos_nao_alteram_viagem(self):
        for dados in ({}, self.dados([self.p3.pk]), {'confirmar_chamada':'1','previstos':[self.p1.pk]}):
            self.assertEqual(self.client.post(self.acao('iniciar'), dados).status_code, 400)
        self.viagem.refresh_from_db()
        self.assertEqual(self.viagem.status, Viagem.Status.AGENDADA)
        self.assertFalse(PresencaViagem.objects.exists())

    def test_outra_viagem_em_andamento_bloqueia(self):
        Viagem.objects.create(rota=self.rota, motorista=self.motorista, veiculo=self.veiculo2,
                              status=Viagem.Status.EM_ANDAMENTO, data_hora_partida=self.partida-timedelta(days=1))
        self.assertContains(self.client.get(self.detalhe()), 'Conclua a viagem em andamento')
        self.assertContains(self.client.post(self.acao('iniciar'),self.dados()), 'já possui uma viagem em andamento', status_code=400)

    def test_viagem_antiga_em_andamento_pode_finalizar(self):
        self.viagem.data_hora_partida = self.partida-timedelta(days=1)
        self.viagem.status = Viagem.Status.EM_ANDAMENTO
        self.viagem.iniciada_em = timezone.now()-timedelta(days=1)
        self.viagem.save()
        self.assertContains(self.client.get(self.lista()), self.rota.nome)
        self.assertRedirects(self.client.post(self.acao('concluir'),self.dados()),self.detalhe())

    def test_pacotes_individuais_e_conclusao(self):
        pacote = Pacote.objects.create(viagem=self.viagem, descricao='Documentos', destinatario='Ana')
        url = reverse('motorista_painel_pacote', args=[self.viagem.pk,pacote.pk])
        self.assertEqual(self.client.post(url,{'resultado':'ENTREGUE','recebido_por':'Ana'}).status_code,400)
        self.client.post(self.acao('iniciar'),self.dados())
        self.assertContains(self.client.post(self.acao('concluir'), self.dados()),'pacotes pendentes',status_code=400)
        self.assertRedirects(self.client.post(url,{'resultado':'ENTREGUE','recebido_por':'Ana'}),self.detalhe())
        pacote.refresh_from_db()
        self.assertEqual(pacote.status, Pacote.Status.ENTREGUE)
        self.assertEqual(pacote.resultado_por,self.usuario)
        self.assertRedirects(self.client.post(self.acao('concluir'),self.dados()),self.detalhe())

    def test_historico_antigo_sem_chamada_nao_inventa_presenca(self):
        self.viagem.status = Viagem.Status.CONCLUIDA
        self.viagem.save()
        resposta = self.client.get(self.detalhe())
        self.assertContains(resposta, 'Não registrado', count=2)
        self.assertFalse(PresencaViagem.objects.exists())

    def test_csrf_e_acesso_anonimo(self):
        cliente = Client(enforce_csrf_checks=True)
        self.assertEqual(cliente.get(self.lista()).status_code,302)
        cliente.force_login(self.usuario)
        self.assertEqual(cliente.post(self.acao('iniciar'),self.dados()).status_code,403)

    def test_rollback_se_chamada_falhar(self):
        with patch('frota.views_motorista.registrar_presencas', side_effect=RuntimeError('falha')):
            with self.assertRaises(RuntimeError):
                self.client.post(self.acao('iniciar'),self.dados())
        self.viagem.refresh_from_db()
        self.veiculo.refresh_from_db()
        self.assertEqual(self.viagem.status, Viagem.Status.AGENDADA)
        self.assertEqual(self.veiculo.situacao, Veiculo.Situacao.DISPONIVEL)

    def test_sidebar_nao_exibe_painel_do_motorista(self):
        self.client.force_login(self.gestor)
        self.assertNotContains(self.client.get(reverse('viagem_lista')), 'href="/painel-motorista/"')
        self.assertEqual(self.client.get(self.lista()).status_code, 200)

    def test_viagem_em_andamento_tem_prioridade(self):
        ativa = Viagem.objects.create(
            rota=self.rota, motorista=self.motorista, veiculo=self.veiculo2,
            data_hora_partida=self.partida+timedelta(hours=2), status=Viagem.Status.EM_ANDAMENTO,
        )
        resposta = self.client.get(self.lista())
        self.assertEqual(resposta.context['viagens'][0], ativa)

    def test_popular_painel_com_viagens_funcionais(self):
        saida = StringIO()
        call_command('popular_painel_motorista', usuario=self.comum.username, stdout=saida)
        motorista = Motorista.objects.get(email='painel-motorista@example.invalid')
        self.assertEqual(AcessoMotorista.objects.get(usuario=self.comum).motorista, motorista)
        viagens = list(Viagem.objects.filter(motorista=motorista))
        self.assertEqual(len(viagens), 3)
        self.assertEqual([viagem.passageiros.count() for viagem in viagens], [8, 8, 4])
        self.assertTrue(all(timezone.localtime(v.data_hora_partida).date() == timezone.localdate() for v in viagens))
        self.client.force_login(self.comum)
        self.assertContains(self.client.get(self.lista()), 'Abrir chamada', count=3)
        primeira = viagens[0]
        resposta = self.client.get(self.detalhe(primeira))
        self.assertContains(resposta, 'id="present-count">8')
        self.assertContains(resposta, 'id="absent-count">0')
        self.assertFalse(primeira.presencas.exists())
        passageiros = list(primeira.passageiros.values_list('pk', flat=True))
        dados = {'confirmar_chamada': '1', 'previstos': passageiros, 'faltas': passageiros[:1]}
        self.assertRedirects(self.client.post(self.acao('iniciar', primeira), dados), self.detalhe(primeira))
        self.assertEqual(primeira.presencas.filter(presente=False).count(), 1)
        self.assertRedirects(self.client.post(self.acao('concluir', primeira), dados), self.detalhe(primeira))
        call_command('popular_painel_motorista', usuario=self.comum.username, stdout=StringIO())
        primeira.refresh_from_db()
        self.assertEqual(primeira.status, Viagem.Status.CONCLUIDA)
        self.assertEqual(primeira.presencas.filter(presente=False).count(), 1)
        self.assertEqual(Viagem.objects.filter(motorista=motorista).count(), 3)

    def test_comando_nao_vincula_conta_administrativa(self):
        with self.assertRaises(CommandError):
            call_command('popular_painel_motorista', usuario=self.gestor.username, stdout=StringIO())
        self.assertFalse(Motorista.objects.filter(email='painel-motorista@example.invalid').exists())

    def test_comando_preserva_registro_com_identificador_existente(self):
        Rota.objects.create(nome='Centro → Escola Municipal', origem='A', destino='B',
                            distancia_km=1, duracao_minutos=10)
        with self.assertRaises(CommandError):
            call_command('popular_painel_motorista', stdout=StringIO())
        self.assertEqual(Rota.objects.get(nome='Centro → Escola Municipal').origem, 'A')
        self.assertFalse(Motorista.objects.filter(email='painel-motorista@example.invalid').exists())
