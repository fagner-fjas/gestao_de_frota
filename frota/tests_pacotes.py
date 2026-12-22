from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.db import IntegrityError, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Motorista, Pacote, Passageiro, ProgramacaoRecorrente, Rota, Veiculo, Viagem


class PacotesTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.gestor = User.objects.create_user('gestor_pacotes', password='teste')
        cls.gestor.user_permissions.add(*Permission.objects.filter(
            content_type__app_label='frota',
            codename__in=[
                'view_pacote', 'add_pacote', 'change_pacote', 'delete_pacote',
                'add_viagem', 'change_viagem',
            ],
        ))
        cls.comum = User.objects.create_user('comum_pacotes', password='teste')
        cls.leitor = User.objects.create_user('leitor_pacotes', password='teste')
        cls.leitor.user_permissions.add(Permission.objects.get(
            content_type__app_label='frota', codename='view_pacote',
        ))
        cls.rota = Rota.objects.create(nome='Sumé–Monteiro', origem='Sumé', destino='Monteiro',
                                      distancia_km=30, duracao_minutos=45)
        cls.veiculo = Veiculo.objects.create(
            placa='ABC1234', marca='Fiat', modelo='Ducato', ano=2020, tipo='VAN', capacidade=1,
        )
        cls.motorista = Motorista.objects.create(
            nome='João', cpf='12345678901', data_nascimento=date(1990, 1, 1),
            cnh_numero='11111111111', cnh_categoria='D',
            cnh_validade=timezone.localdate() + timedelta(days=365), telefone='123',
        )
        cls.passageiro = Passageiro.objects.create(nome='Maria', documento='001', telefone='123')
        cls.outro_passageiro = Passageiro.objects.create(nome='Carlos', documento='002', telefone='123')

    def setUp(self):
        self.client.force_login(self.gestor)
        self.partida = (timezone.localtime() + timedelta(days=2)).replace(second=0, microsecond=0)

    def dados(self, pacotes=(), passageiros=(), inicial=0, **extra):
        dados = {
            'rota': self.rota.pk, 'veiculo': self.veiculo.pk, 'motorista': self.motorista.pk,
            'data_hora_partida': self.partida.strftime('%Y-%m-%dT%H:%M'),
            'passageiros': list(passageiros),
            'pacotes-TOTAL_FORMS': str(len(pacotes)), 'pacotes-INITIAL_FORMS': str(inicial),
        }
        for i, valores in enumerate(pacotes):
            campos = {'descricao': 'Documentos', 'destinatario': 'Ana',
                      'telefone': '', 'observacoes': ''}
            campos.update(valores)
            dados.update({f'pacotes-{i}-{key}': value for key, value in campos.items()})
        dados.update(extra)
        return dados

    def criar(self, pacotes=({},), passageiros=()):
        resposta = self.client.post(reverse('viagem_nova'), self.dados(pacotes, passageiros))
        self.assertRedirects(resposta, reverse('viagem_lista'))
        return Viagem.objects.get()

    def resultado_url(self, pacote, viagem_id=None):
        return reverse('pacote_resultado', args=[viagem_id or pacote.viagem_id, pacote.pk])

    def status(self, viagem, acao):
        return self.client.post(reverse('viagem_status', args=[viagem.pk, acao]))

    def test_formulario_e_sidebar_apenas_para_autorizados(self):
        resposta = self.client.get(reverse('viagem_nova'))
        self.assertContains(resposta, 'Adicionar pacote à viagem')
        self.assertContains(resposta, 'pacotes-TOTAL_FORMS')
        self.assertContains(resposta, 'data-novo-pacote')
        self.assertNotContains(resposta, 'painel-pacote')
        self.assertNotContains(resposta, 'pacotes-__prefix__-endereco')
        self.assertNotContains(resposta, 'href="/pacotes/"')
        self.client.force_login(self.comum)
        self.assertNotContains(self.client.get(reverse('viagem_nova')), 'Adicionar pacote à viagem')

    def test_viagem_somente_passageiros(self):
        viagem = self.criar(pacotes=(), passageiros=(self.passageiro.pk,))
        self.assertEqual(viagem.passageiros.count(), 1)
        self.assertFalse(viagem.pacotes.exists())

    def test_viagem_somente_pacotes(self):
        viagem = self.criar()
        self.assertEqual(viagem.passageiros.count(), 0)
        self.assertEqual(viagem.pacotes.get().status, Pacote.Status.PENDENTE)

    def test_viagem_mista_e_varios_pacotes(self):
        viagem = self.criar(pacotes=({}, {'descricao': 'Equipamento'}), passageiros=(self.passageiro.pk,))
        self.assertEqual(viagem.passageiros.count(), 1)
        self.assertEqual(viagem.pacotes.count(), 2)
        self.assertContains(self.client.get(reverse('viagem_detalhe', args=[viagem.pk])), 'Equipamento')

    def test_viagem_vazia_e_campos_obrigatorios(self):
        resposta = self.client.post(reverse('viagem_nova'), self.dados())
        self.assertContains(resposta, 'Adicione pelo menos um passageiro ou um pacote')
        resposta = self.client.post(reverse('viagem_nova'), self.dados(({'destinatario': ''},)))
        self.assertContains(resposta, 'Este campo é obrigatório.')
        self.assertFalse(Viagem.objects.exists())

    def test_exclusao_de_ultimo_pacote_sem_passageiro_e_rejeitada(self):
        viagem = self.criar()
        pacote = viagem.pacotes.get()
        resposta = self.client.post(reverse('viagem_editar', args=[viagem.pk]),
                                    self.dados(({'id': pacote.pk, 'DELETE': 'on'},), inicial=1))
        self.assertContains(resposta, 'Adicione pelo menos um passageiro ou um pacote')
        self.assertTrue(Pacote.objects.filter(pk=pacote.pk).exists())

    def test_editar_remover_e_adicionar_pacotes(self):
        viagem = self.criar(pacotes=({}, {'descricao': 'Outro'}))
        p1, p2 = viagem.pacotes.all()
        resposta = self.client.post(reverse('viagem_editar', args=[viagem.pk]), self.dados((
            {'id': p1.pk, 'descricao': 'Documentos revisados'}, {'id': p2.pk, 'DELETE': 'on'},
            {'descricao': 'Novo'},
        ), inicial=2))
        self.assertRedirects(resposta, reverse('viagem_lista'))
        p1.refresh_from_db()
        self.assertEqual(p1.descricao, 'Documentos revisados')
        self.assertFalse(Pacote.objects.filter(pk=p2.pk).exists())
        self.assertEqual(set(viagem.pacotes.values_list('descricao', flat=True)), {'Documentos revisados', 'Novo'})

    def test_id_de_outra_viagem_ou_omissao_de_pacote(self):
        viagem = self.criar()
        pacote = viagem.pacotes.get()
        outra = Viagem.objects.create(rota=self.rota, veiculo=self.veiculo,
                                      motorista=self.motorista, data_hora_partida=self.partida + timedelta(hours=3))
        externo = Pacote.objects.create(viagem=outra, descricao='Externo', destinatario='Pedro')
        url = reverse('viagem_editar', args=[viagem.pk])
        self.assertContains(self.client.post(url, self.dados(({'id': externo.pk},), inicial=1)),
                            'Identificador de pacote inválido')
        self.assertContains(self.client.post(url, self.dados(({},), inicial=0)),
                            'lista de pacotes foi alterada')
        self.assertEqual(viagem.pacotes.get().pk, pacote.pk)
        self.assertEqual(outra.pacotes.get().descricao, 'Externo')

    def test_erros_preservam_campos_e_registros(self):
        resposta = self.client.post(reverse('viagem_nova'), self.dados(
            ({'descricao': 'Material A'}, {'descricao': 'Material B', 'destinatario': ''}),
            passageiros=(self.passageiro.pk,),
        ))
        self.assertContains(resposta, 'Material A')
        self.assertContains(resposta, 'Material B')
        self.assertContains(resposta, 'Este campo é obrigatório.')
        self.assertFalse(Pacote.objects.exists())
        self.assertFalse(Viagem.objects.exists())

    def test_permissoes_e_escopo_de_viagem(self):
        viagem = self.criar()
        pacote = viagem.pacotes.get()
        self.client.force_login(self.comum)
        self.assertNotContains(self.client.get(reverse('viagem_detalhe', args=[viagem.pk])), pacote.descricao)
        self.assertEqual(self.client.post(self.resultado_url(pacote), {'resultado': 'ENTREGUE'}).status_code, 403)
        self.assertEqual(self.status(viagem, 'iniciar').status_code, 403)
        self.assertEqual(self.client.post(reverse('viagem_nova'), self.dados(({},))).status_code, 403)
        self.assertEqual(self.client.get(reverse('viagem_editar', args=[viagem.pk])).status_code, 403)
        self.client.force_login(self.leitor)
        self.assertContains(self.client.get(reverse('viagem_detalhe', args=[viagem.pk])), pacote.descricao)
        self.assertNotContains(self.client.get(reverse('viagem_detalhe', args=[viagem.pk])), 'Confirmar resultado')
        self.assertEqual(self.client.post(self.resultado_url(pacote), {'resultado': 'ENTREGUE'}).status_code, 403)
        self.client.force_login(self.gestor)
        self.assertEqual(self.client.post(self.resultado_url(pacote, viagem.pk + 999), {
            'resultado': 'ENTREGUE', 'recebido_por': 'Ana'}).status_code, 404)
        self.assertEqual(self.client.get(self.resultado_url(pacote)).status_code, 405)

    def test_permissoes_granulares_editar_sem_excluir(self):
        viagem = self.criar()
        pacote = viagem.pacotes.get()
        self.gestor.user_permissions.remove(Permission.objects.get(
            content_type__app_label='frota', codename='delete_pacote'))
        self.client.force_login(self.gestor)
        resposta = self.client.post(reverse('viagem_editar', args=[viagem.pk]), self.dados(
            ({'id': pacote.pk, 'DELETE': 'on'},), passageiros=(self.passageiro.pk,), inicial=1))
        self.assertContains(resposta, 'Sem permissão para remover pacotes')
        self.assertTrue(viagem.pacotes.exists())

    def test_confirmacao_individual_e_conclusao(self):
        viagem = self.criar(pacotes=({}, {'descricao': 'Caixa'}))
        p1, p2 = viagem.pacotes.all()
        self.assertEqual(self.client.post(self.resultado_url(p1), {
            'resultado': 'ENTREGUE', 'recebido_por': 'Ana'}).status_code, 400)
        self.status(viagem, 'iniciar')
        p1.refresh_from_db()
        self.assertEqual(p1.status_operacional, 'EM_TRANSPORTE')
        self.assertContains(self.client.get(reverse('viagem_detalhe', args=[viagem.pk])), 'Em transporte')
        self.assertEqual(self.client.post(self.resultado_url(p1), {'resultado': 'ENTREGUE'}).status_code, 400)
        self.assertRedirects(self.client.post(self.resultado_url(p1), {
            'resultado': 'ENTREGUE', 'recebido_por': 'Outra pessoa'}), reverse('viagem_detalhe', args=[viagem.pk]))
        p1.refresh_from_db()
        self.assertEqual((p1.status, p1.recebido_por, p1.resultado_por_id),
                         (Pacote.Status.ENTREGUE, 'Outra pessoa', self.gestor.pk))
        self.assertIsNotNone(p1.resultado_em)
        self.status(viagem, 'concluir')
        viagem.refresh_from_db()
        self.assertEqual(viagem.status, Viagem.Status.EM_ANDAMENTO)
        self.assertEqual(self.client.post(self.resultado_url(p2), {'resultado': 'NAO_ENTREGUE'}).status_code, 400)
        self.client.post(self.resultado_url(p2), {'resultado': 'NAO_ENTREGUE', 'motivo': 'Local fechado'})
        self.status(viagem, 'concluir')
        viagem.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual(viagem.status, Viagem.Status.CONCLUIDA)
        self.assertEqual((p2.status, p2.motivo_nao_entrega), (Pacote.Status.NAO_ENTREGUE, 'Local fechado'))
        self.assertEqual(self.client.post(self.resultado_url(p1), {
            'resultado': 'CANCELADO', 'motivo': 'Tentativa de alteração'}).status_code, 400)
        p1.refresh_from_db()
        self.assertEqual(p1.recebido_por, 'Outra pessoa')

    def test_cancelar_viagem_preserva_entregas_e_resolve_pendentes(self):
        viagem = self.criar(pacotes=({}, {'descricao': 'Caixa'}))
        p1, p2 = viagem.pacotes.all()
        self.status(viagem, 'iniciar')
        self.client.post(self.resultado_url(p1), {'resultado': 'ENTREGUE', 'recebido_por': 'Ana'})
        self.status(viagem, 'cancelar')
        p1.refresh_from_db()
        p2.refresh_from_db()
        self.assertEqual(p1.status, Pacote.Status.ENTREGUE)
        self.assertEqual(p2.status, Pacote.Status.CANCELADO)
        self.assertEqual(p2.motivo_nao_entrega, 'Viagem cancelada.')
        self.assertIsNotNone(p2.resultado_em)
        self.assertEqual(p2.resultado_por, self.gestor)

    def test_cancelamento_individual_impede_viagem_vazia_e_preserva_historico(self):
        viagem = self.criar()
        p = viagem.pacotes.get()
        self.client.post(self.resultado_url(p), {'resultado': 'CANCELADO', 'motivo': 'Pedido cancelado'})
        self.status(viagem, 'iniciar')
        viagem.refresh_from_db()
        self.assertEqual(viagem.status, Viagem.Status.AGENDADA)
        resposta = self.client.post(reverse('viagem_editar', args=[viagem.pk]), self.dados(
            ({'id': p.pk, 'DELETE': 'on'},), inicial=1, passageiros=(self.passageiro.pk,)))
        self.assertContains(resposta, 'resultado registrado não podem ser alterados ou removidos')
        self.client.post(reverse('viagem_excluir', args=[viagem.pk]))
        self.assertTrue(Pacote.objects.filter(pk=p.pk).exists())
        with self.assertRaises(ProtectedError):
            viagem.delete()

    def test_integridade_transacional(self):
        with patch('frota.forms_pacotes.PacoteFormSet.save', side_effect=RuntimeError('falha simulada')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('viagem_nova'), self.dados(({},), (self.passageiro.pk,)))
        self.assertFalse(Viagem.objects.exists())
        self.assertFalse(Pacote.objects.exists())

    def test_restricoes_de_banco(self):
        viagem = self.criar()
        with self.assertRaises(IntegrityError), transaction.atomic():
            viagem.pacotes.update(status=Pacote.Status.ENTREGUE)
        self.assertEqual(viagem.pacotes.get().status, Pacote.Status.PENDENTE)

    def test_capacidade_e_conflitos_permanecem(self):
        resposta = self.client.post(reverse('viagem_nova'), self.dados(
            ({},), (self.passageiro.pk, self.outro_passageiro.pk)))
        self.assertContains(resposta, 'comporta 1')
        self.criar()
        resposta = self.client.post(reverse('viagem_nova'), self.dados(({},)))
        self.assertContains(resposta, 'Veículo já alocado')
        self.assertContains(resposta, 'Motorista já alocado')

    def test_recorrencia_nao_recebe_formset(self):
        programacao = ProgramacaoRecorrente.objects.create(
            nome='Recorrente', rota=self.rota, veiculo_padrao=self.veiculo,
            motorista_padrao=self.motorista, dias_semana='0,1,2,3,4',
            hora_partida='08:00', data_inicio=self.partida.date(),
        )
        viagem = Viagem.objects.create(rota=self.rota, veiculo=self.veiculo,
                                      motorista=self.motorista, data_hora_partida=self.partida,
                                      programacao_recorrente=programacao, data_programada=self.partida.date())
        viagem.passageiros.add(self.passageiro)
        self.gestor.is_staff = True
        self.gestor.save(update_fields=['is_staff'])
        self.client.force_login(self.gestor)
        url = reverse('viagem_editar', args=[viagem.pk])
        self.assertNotContains(self.client.get(url), 'Adicionar pacote à viagem')
        self.assertEqual(self.client.post(url, self.dados(({},), (self.passageiro.pk,))).status_code, 403)

    def test_pacotes_apenas_na_viagem_e_endereco_legado_oculto(self):
        viagem = self.criar(pacotes=({}, {'descricao': 'Material escolar'}))
        pacote = viagem.pacotes.first()
        pacote.endereco_entrega_legado = 'Endereço antigo não utilizado'
        pacote.save(update_fields=['endereco_entrega_legado'])
        outra = Viagem.objects.create(
            rota=self.rota, veiculo=self.veiculo, motorista=self.motorista,
            data_hora_partida=self.partida + timedelta(hours=3),
        )
        Pacote.objects.create(viagem=outra, descricao='Pacote de outra viagem', destinatario='Pedro')
        resposta = self.client.get(reverse('viagem_detalhe', args=[viagem.pk]))
        self.assertContains(resposta, 'Material escolar')
        self.assertContains(resposta, str(self.rota))
        self.assertNotContains(resposta, 'Pacote de outra viagem')
        self.assertNotContains(resposta, pacote.endereco_entrega_legado)
        self.assertNotContains(resposta, 'href="/pacotes/"')
        self.assertEqual(self.client.get('/pacotes/').status_code, 404)
        self.assertEqual(self.client.get(f'/pacotes/{pacote.pk}/').status_code, 404)
        edicao = self.client.get(reverse('viagem_editar', args=[viagem.pk]))
        self.assertNotContains(edicao, 'endereco_entrega')
        self.assertNotContains(edicao, pacote.endereco_entrega_legado)
        resposta = self.client.post(reverse('viagem_editar', args=[viagem.pk]), self.dados((
            {'id': pacote.pk, 'descricao': 'Descrição revisada'},
            {'id': viagem.pacotes.last().pk, 'descricao': 'Material escolar'},
        ), inicial=2))
        self.assertRedirects(resposta, reverse('viagem_lista'))
        pacote.refresh_from_db()
        self.assertEqual(pacote.endereco_entrega_legado, 'Endereço antigo não utilizado')

    def test_resultado_invalido_aparece_no_detalhe_da_viagem(self):
        viagem = self.criar()
        pacote = viagem.pacotes.get()
        self.status(viagem, 'iniciar')
        resposta = self.client.post(self.resultado_url(pacote), {'resultado': 'ENTREGUE'})
        self.assertContains(resposta, 'Informe quem recebeu o pacote.', status_code=400)
        self.assertContains(resposta, 'Confirmar resultado', status_code=400)
        self.assertTemplateUsed(resposta, 'frota/viagem_detalhe.html')
        self.assertContains(resposta, f'pacote-{pacote.pk}-recebido_por', status_code=400)

    def test_csrf_necessario(self):
        viagem = self.criar()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.gestor)
        self.assertEqual(client.post(self.resultado_url(viagem.pacotes.get()), {
            'resultado': 'CANCELADO', 'motivo': 'Teste'}).status_code, 403)

    def test_quantidade_negativa_formset_rejeitada(self):
        resposta = self.client.post(reverse('viagem_nova'), self.dados(
            passageiros=(self.passageiro.pk,), **{'pacotes-TOTAL_FORMS': '-1'}))
        self.assertContains(resposta, 'Quantidade de formulários de pacotes inválida')
        self.assertFalse(Viagem.objects.exists())
