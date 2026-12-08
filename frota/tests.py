import json
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Endereco, Motorista, Passageiro, Rota, Veiculo, Viagem


class BaseTeste(TestCase):
    def setUp(self):
        User.objects.create_user('teste', password='senha12345')
        self.client.login(username='teste', password='senha12345')


class RotaCrudTest(BaseTeste):
    @override_settings(OSRM_URL='http://osrm.test')
    @patch('frota.services.roteamento.requests.get')
    def test_distancias_e_geometria_do_roteador_sao_reutilizadas_ao_salvar(self, consultar_osrm):
        cache.clear()
        consultar_osrm.return_value.status_code = 200
        caminho = [[-36.8, -7.6], [-36.81, -7.61], [-36.7, -7.5]]
        consultar_osrm.return_value.json.return_value = {
            'code': 'Ok',
            'routes': [
                {
                    'distance': 2000, 'duration': 415,
                    'legs': [{
                        'distance': 2000, 'duration': 415,
                        'steps': [{'geometry': {'coordinates': [caminho[0], caminho[-1]]}}],
                    }],
                },
                {
                    'distance': 2450, 'duration': 245,
                    'legs': [{
                        'distance': 2450, 'duration': 245,
                        'steps': [{'geometry': {'coordinates': caminho}}],
                    }],
                },
            ],
        }
        resposta = self.client.post(
            reverse('rota_calcular_percurso'),
            {'pontos': [[-36.8, -7.6], [-36.7, -7.5]]},
            content_type='application/json',
        )
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.json(), {
            'trechos': [{'distancia_m': 2450, 'duracao_s': 245, 'linha': caminho}],
            'distancia_total_m': 2450,
            'duracao_total_s': 245,
        })
        rota = {
            'nome': 'Roteada', 'duracao_minutos': '10', 'percurso': json.dumps([
                {'novo_endereco': {'titulo': 'Partida', 'latitude': '-7.6', 'longitude': '-36.8'}},
                {'novo_endereco': {'titulo': 'Chegada', 'latitude': '-7.5', 'longitude': '-36.7'}},
            ]),
        }
        self.assertRedirects(self.client.post(reverse('rota_nova'), rota), reverse('rota_lista'))
        salva = Rota.objects.get()
        self.assertEqual(str(salva.distancia_km), '2.5')
        editar = reverse('rota_editar', args=[salva.pk])
        formulario = self.client.get(editar)
        self.assertContains(formulario, 'Usar distância calculada')
        self.assertContains(formulario, 'Usar tempo estimado')
        self.assertRedirects(self.client.post(editar, {**rota, 'distancia_km': '3.0'}), reverse('rota_lista'))
        salva.refresh_from_db()
        self.assertEqual(str(salva.distancia_km), '3.0')
        consultar_osrm.assert_called_once()
        self.assertEqual(consultar_osrm.call_args.kwargs['params']['alternatives'], 'true')

    @patch('frota.services.roteamento._consultar_osrm')
    def test_percurso_parcial_exibe_tempo_do_trecho_sem_estimar_total(self, consultar_osrm):
        trecho = {'distancia_m': 1000, 'duracao_s': 120, 'linha': [[-36.8, -7.6], [-36.7, -7.5]]}
        consultar_osrm.return_value = {
            'trechos': [trecho, trecho], 'distancia_total_m': 2000, 'duracao_total_s': 240,
        }
        resposta = self.client.post(
            reverse('rota_calcular_percurso'),
            {'pontos': [[-36.8, -7.6], [-36.7, -7.5], None, [-36.6, -7.4]]},
            content_type='application/json',
        )
        self.assertEqual(resposta.json(), {
            'trechos': [trecho, None, None], 'distancia_total_m': None, 'duracao_total_s': None,
        })

    def test_busca_enderecos_por_prefixo_sem_carregar_catalogo_no_formulario(self):
        Endereco.objects.bulk_create([
            Endereco(titulo=f'Ponto local {indice:02}', cidade='Sumé') for indice in range(30)
        ])
        escola = Endereco.objects.create(titulo='Escola Municipal', cep='01001-000')
        formulario = self.client.get(reverse('rota_nova'))
        self.assertContains(formulario, 'role="combobox"')
        self.assertNotContains(formulario, 'Escola Municipal')
        busca = reverse('rota_buscar_enderecos')
        self.assertEqual(self.client.get(busca, {'q': 'P'}).json(), {'enderecos': []})
        resultados = self.client.get(busca, {'q': 'Ponto local'}).json()['enderecos']
        self.assertEqual(len(resultados), 15)
        cep = self.client.get(busca, {'q': '01001000'}).json()['enderecos']
        self.assertEqual([endereco['id'] for endereco in cep], [str(escola.pk)])

    def test_rejeita_coordenadas_invalidas_antes_de_consultar_roteador(self):
        resposta = self.client.post(
            reverse('rota_calcular_percurso'), {'pontos': [[-36, 91], [-37, -7]]},
            content_type='application/json',
        )
        self.assertEqual(resposta.status_code, 400)

    @override_settings(OSRM_URL='')
    def test_percurso_salva_e_reordena_tres_pontos(self):
        terminal = Endereco.objects.create(titulo='Saída original', logradouro='Terminal', latitude='-7.6', longitude='-36.8')
        percurso = [
            {'nome': 'Nome ignorado', 'endereco_id': terminal.pk},
            {'novo_endereco': {
                'titulo': 'Comércio', 'logradouro': 'Rua das Flores', 'numero': '20', 'cep': '01001000',
                'latitude': '-7.5', 'longitude': '-36.7',
            }},
            {'novo_endereco': {'titulo': 'Praça', 'latitude': '-7.4', 'longitude': '-36.6'}},
        ]
        dados = {'nome': 'Percurso', 'distancia_km': '15', 'duracao_minutos': '30'}
        novo = reverse('rota_nova')
        self.assertContains(self.client.get(novo), 'Adicionar ponto do percurso')
        self.assertRedirects(
            self.client.post(novo, {**dados, 'percurso': json.dumps(percurso)}), reverse('rota_lista'),
        )
        rota = Rota.objects.get()
        saida, parada, chegada = rota.pontos.all()
        self.assertEqual([saida.ordem, parada.ordem, chegada.ordem], [1, 2, 3])
        self.assertEqual(saida.endereco, terminal)
        self.assertEqual(parada.endereco.cep, '01001-000')
        self.assertEqual(chegada.endereco.logradouro, '')
        self.assertEqual((rota.origem, rota.destino), ('Saída original', 'Praça'))

        editar = reverse('rota_editar', args=[rota.pk])
        resposta = self.client.get(editar)
        pontos = resposta.context['form'].initial['percurso']
        self.assertEqual(
            [ponto['endereco_id'] for ponto in pontos],
            [str(ponto.endereco_id) for ponto in (saida, parada, chegada)],
        )
        self.assertEqual(
            {endereco['titulo'] for endereco in resposta.context['enderecos_percurso']},
            {'Saída original', 'Comércio', 'Praça'},
        )
        self.assertRedirects(
            self.client.post(editar, {**dados, 'percurso': json.dumps([pontos[2], pontos[0], pontos[1]])}),
            reverse('rota_lista'),
        )
        rota.refresh_from_db()
        self.assertEqual(list(rota.pontos.values_list('nome', flat=True)), ['Praça', 'Saída original', 'Comércio'])
        self.assertEqual((rota.origem, rota.destino), ('Praça', 'Comércio'))
        self.assertEqual((rota.endereco_origem_id, rota.endereco_destino_id), (chegada.endereco_id, parada.endereco_id))
        self.assertEqual(Endereco.objects.count(), 3)
        detalhe = self.client.get(reverse('rota_detalhe', args=[rota.pk]))
        self.assertContains(detalhe, '2 · Intermediário')
        self.assertContains(detalhe, 'data-mostrar-endereco', count=3)
        self.assertNotContains(detalhe, 'Endereço da partida')
        self.assertNotContains(detalhe, 'Endereço da chegada')
        self.assertContains(detalhe, 'Rua das Flores, 20', count=1)

    def test_percurso_exige_dois_pontos_e_valida_o_endereco_novo(self):
        dados = {'nome': 'Percurso', 'distancia_km': '15', 'duracao_minutos': '30'}
        novo = reverse('rota_nova')
        resposta = self.client.post(novo, {**dados, 'percurso': json.dumps([{'nome': 'Só um ponto'}])})
        self.assertContains(resposta, 'Adicione pelo menos dois pontos')
        pontos = [{'nome': 'Início'}, {'novo_endereco': {'latitude': '91', 'longitude': '0'}}]
        resposta = self.client.post(novo, {**dados, 'percurso': json.dumps(pontos)})
        self.assertIn('percurso', resposta.context['form'].errors)
        self.assertContains(resposta, 'Selecione ou cadastre o endereço do ponto.')
        self.assertContains(resposta, 'Ponto 2: Este campo é obrigatório.')
        self.assertFalse(Rota.objects.exists())
        self.assertFalse(Endereco.objects.exists())

    def test_vincula_endereco_existente_e_salva_chegada_marcada_no_mapa(self):
        partida = Endereco.objects.create(
            titulo='Rua da Partida', logradouro='Rua da Partida', latitude='-7.672000', longitude='-36.880000',
        )
        dados = {
            'nome': 'R1', 'endereco_origem': partida.pk, 'distancia_km': '3',
            'duracao_minutos': '15', 'destino_latitude': '0', 'destino_longitude': '-36.123456',
        }
        novo = reverse('rota_nova')
        self.assertNotContains(self.client.get(novo), 'Rua da Partida')
        self.assertRedirects(self.client.post(novo, dados), reverse('rota_lista'))

        rota = Rota.objects.get()
        self.assertEqual(rota.endereco_origem, partida)
        self.assertEqual(rota.origem, 'Rua da Partida')
        self.assertEqual(rota.destino, 'Ponto de chegada')
        self.assertEqual(rota.endereco_destino.logradouro, '')
        self.assertEqual(float(rota.endereco_destino.longitude), -36.123456)
        detalhe = self.client.get(reverse('rota_detalhe', args=[rota.pk]))
        self.assertContains(detalhe, 'data-mostrar-endereco', count=2)
        self.assertContains(detalhe, 'data-latitude="0.000000"')

        dados.pop('destino_latitude')
        dados.pop('destino_longitude')
        dados['endereco_destino'] = rota.endereco_destino_id
        editar = reverse('rota_editar', args=[rota.pk])
        self.assertRedirects(self.client.post(editar, dados), reverse('rota_lista'))
        self.assertEqual(Endereco.objects.count(), 2)

    def test_rejeita_coordenadas_incompletas_ou_fora_dos_limites(self):
        dados = {
            'nome': 'R1', 'distancia_km': '3', 'duracao_minutos': '15',
            'origem_latitude': '-7', 'destino_latitude': '91', 'destino_longitude': '0',
        }
        resposta = self.client.post(reverse('rota_nova'), dados)
        self.assertIn('endereco_origem', resposta.context['form'].errors)
        self.assertIn('destino_latitude', resposta.context['form'].errors)
        self.assertFalse(Rota.objects.exists())
        self.assertFalse(Endereco.objects.exists())

    def test_crud_completo(self):
        dados = {'nome': 'R1', 'origem': 'Sumé', 'destino': 'Patos',
                 'distancia_km': '130.5', 'duracao_minutos': 120, 'ativa': 'on'}
        self.assertRedirects(self.client.post(reverse('rota_nova'), dados), reverse('rota_lista'))
        rota = Rota.objects.get()
        self.assertContains(self.client.get(reverse('rota_lista')), 'Sumé')
        self.assertContains(self.client.get(reverse('rota_lista') + '?q=patos'), 'R1')
        self.assertNotContains(self.client.get(reverse('rota_lista') + '?q=xyz'), 'R1</td>')
        self.assertContains(self.client.get(reverse('rota_detalhe', args=[rota.pk])), 'Patos')
        dados['destino'] = 'Campina Grande'
        self.client.post(reverse('rota_editar', args=[rota.pk]), dados)
        rota.refresh_from_db()
        self.assertEqual(rota.destino, 'Campina Grande')
        self.client.post(reverse('rota_excluir', args=[rota.pk]))
        self.assertEqual(Rota.objects.count(), 0)

    
    def test_validacoes(self):
        Rota.objects.create(
            nome='R1',
            origem='A',
            destino='B',
            distancia_km=10,
            duracao_minutos=30
        )

        resposta = self.client.post(
            reverse('rota_nova'),
            {
                'nome': 'R1',
                'origem': 'A',
                'destino': 'B',
                'distancia_km': '-5',
                'duracao_minutos': 30
            }
        )

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(Rota.objects.count(), 1)

        formulario = resposta.context['form']

        self.assertFalse(formulario.is_valid())
        self.assertIn('nome', formulario.errors)
        self.assertIn('distancia_km', formulario.errors)

        self.assertContains(
            resposta,
            'Rota com este Nome / código já existe.'
        )

        self.assertContains(
            resposta,
            'Certifique-se que este valor seja maior ou igual a 0.'
        )

    def test_paginacao(self):
        for i in range(25):
            Rota.objects.create(nome=f'R{i:02d}', origem='A', destino='B',
                                distancia_km=10, duracao_minutos=30)
        r = self.client.get(reverse('rota_lista'))
        self.assertEqual(len(r.context['linhas']), 20)
        r = self.client.get(reverse('rota_lista') + '?page=2')
        self.assertEqual(len(r.context['linhas']), 5)


class MotoristaCrudTest(BaseTeste):
    def dados(self, **extra):
        base = {'nome': 'João', 'cpf': '52998224725', 'data_nascimento': '1990-05-10',
                'cnh_numero': '12345678901', 'cnh_categoria': ['A', 'D'],
                'cnh_validade': (date.today() + timedelta(days=400)).isoformat(),
                'telefone': '8399999999', 'ativo': 'on',
                'enderecos-TOTAL_FORMS': 0, 'enderecos-INITIAL_FORMS': 0}
        base.update(extra)
        return base

    def test_crud_completo(self):
        self.client.post(reverse('motorista_nova'), self.dados())
        m = Motorista.objects.get()
        self.assertEqual(m.cpf, '529.982.247-25')
        self.assertEqual(m.cnh_categoria, 'AD')
        self.assertEqual(m.telefone, '(83) 9999-9999')
        self.assertContains(self.client.get(reverse('motorista_lista') + '?q=529.982'), 'João')
        editar = reverse('motorista_editar', args=[m.pk])
        self.assertEqual(self.client.get(editar).context['form']['cnh_categoria'].value(), ['A', 'D'])
        self.client.post(editar, self.dados(nome='João Silva', cnh_categoria=['D']))
        m.refresh_from_db()
        self.assertEqual(m.nome, 'João Silva')
        self.assertEqual(m.cnh_categoria, 'D')
        self.client.post(reverse('motorista_excluir', args=[m.pk]))
        self.assertEqual(Motorista.objects.count(), 0)

    def test_validacoes(self):
        vencida = (date.today() - timedelta(days=1)).isoformat()
        self.assertContains(self.client.post(reverse('motorista_nova'), self.dados(cnh_validade=vencida)), 'CNH vencida')
        self.assertContains(self.client.post(reverse('motorista_nova'), self.dados(cpf='123')), '11 dígitos')
        self.assertContains(self.client.post(reverse('motorista_nova'), self.dados(cpf='52998224726')), 'CPF inválido')
        resposta = self.client.post(reverse('motorista_nova'), self.dados(cnh_categoria=[]))
        self.assertIn('cnh_categoria', resposta.context['form'].errors)
        self.assertContains(self.client.post(
            reverse('motorista_nova'), self.dados(data_nascimento=date.today().isoformat())), 'maior de 18')
        self.assertEqual(Motorista.objects.count(), 0)

    def test_cadastra_endereco_do_motorista(self):
        dados = self.dados(**{
            'enderecos-TOTAL_FORMS': 1,
            'enderecos-0-titulo': 'Casa',
            'enderecos-0-logradouro': 'Avenida Central',
            'enderecos-0-numero': '12A',
            'enderecos-0-cep': '01001000',
        })
        self.assertRedirects(self.client.post(reverse('motorista_nova'), dados), reverse('motorista_lista'))
        motorista = Motorista.objects.get()
        endereco = motorista.enderecos.get()
        self.assertEqual(endereco.proprietario, motorista)
        self.assertEqual(endereco.cep, '01001-000')
        self.assertIsNone(endereco.latitude)


class VeiculoCrudTest(BaseTeste):
    def dados(self, **extra):
        base = {'nome': 'Van escolar', 'placa': 'abc-1d23', 'marca': 'Mercedes', 'modelo': 'Sprinter', 'ano': 2020,
                'tipo': 'VAN', 'capacidade': 15, 'quilometragem': 1000, 'situacao': 'DISPONIVEL'}
        base.update(extra)
        return base

    def test_crud_completo(self):
        self.client.post(reverse('veiculo_nova'), self.dados())
        v = Veiculo.objects.get()
        self.assertEqual(v.placa, 'ABC1D23')
        self.assertEqual(v.nome, 'Van escolar')
        self.assertContains(self.client.get(reverse('veiculo_lista') + '?q=escolar'), 'ABC1D23')
        self.assertContains(self.client.get(reverse('veiculo_lista') + '?q=sprint'), 'ABC1D23')
        self.client.post(reverse('veiculo_editar', args=[v.pk]), self.dados(capacidade=20))
        v.refresh_from_db()
        self.assertEqual(v.capacidade, 20)
        self.client.post(reverse('veiculo_excluir', args=[v.pk]))
        self.assertEqual(Veiculo.objects.count(), 0)

    def test_placa_invalida(self):
        self.assertContains(self.client.post(reverse('veiculo_nova'), self.dados(placa='12')), 'Placa inválida')


class PassageiroCrudTest(BaseTeste):
    def test_crud_completo(self):
        dados = {
            'nome': 'Maria', 'documento': '529.982.247-25', 'telefone': '83988888888',
            'ativo': 'on', 'enderecos-TOTAL_FORMS': 0, 'enderecos-INITIAL_FORMS': 0,
        }
        self.client.post(reverse('passageiro_nova'), dados)
        p = Passageiro.objects.get()
        self.assertContains(self.client.get(reverse('passageiro_lista') + '?q=mar'), 'Maria')
        dados['nome'] = 'Maria Souza'
        self.client.post(reverse('passageiro_editar', args=[p.pk]), dados)
        p.refresh_from_db()
        self.assertEqual(p.nome, 'Maria Souza')
        self.client.post(reverse('passageiro_excluir', args=[p.pk]))
        self.assertEqual(Passageiro.objects.count(), 0)

    def test_salva_edita_e_remove_enderecos(self):
        dados = {
            'nome': 'Maria', 'documento': '52998224725', 'telefone': '83988888888',
            'enderecos-TOTAL_FORMS': 2, 'enderecos-INITIAL_FORMS': 0,
            'enderecos-0-titulo': 'Casa', 'enderecos-0-logradouro': 'Rua A',
            'enderecos-0-numero': '10', 'enderecos-0-cep': '01001000',
            'enderecos-0-bairro': 'Sé', 'enderecos-0-cidade': 'São Paulo', 'enderecos-0-uf': 'SP',
            'enderecos-0-latitude': '-7.670000', 'enderecos-0-longitude': '-36.880000',
            'enderecos-1-titulo': 'Trabalho', 'enderecos-1-logradouro': 'Rua B', 'enderecos-1-numero': '20',
            'enderecos-1-latitude': '0', 'enderecos-1-longitude': '0',
        }
        novo = reverse('passageiro_nova')
        self.assertContains(self.client.get(novo), 'Marcar no mapa')
        resposta = self.client.post(novo, {**dados, 'enderecos-1-latitude': '91'})
        self.assertIn('latitude', resposta.context['enderecos'][1].errors)
        resposta = self.client.post(novo, {**dados, 'enderecos-0-cep': '1234567'})
        self.assertIn('cep', resposta.context['enderecos'][0].errors)
        resposta = self.client.post(novo, {**dados, 'enderecos-0-titulo': ' '})
        self.assertIn('titulo', resposta.context['enderecos'][0].errors)
        self.assertFalse(Passageiro.objects.exists())
        self.assertRedirects(self.client.post(novo, dados), reverse('passageiro_lista'))
        passageiro = Passageiro.objects.get()
        self.assertEqual(passageiro.documento, '529.982.247-25')
        self.assertEqual(passageiro.telefone, '(83) 98888-8888')
        casa, segundo = passageiro.enderecos.all()
        self.assertEqual(casa.titulo, 'Casa')
        self.assertEqual(segundo.latitude, 0)
        detalhe = self.client.get(reverse('passageiro_detalhe', args=[passageiro.pk]))
        self.assertContains(detalhe, 'Rua A, 10')
        self.assertContains(detalhe, '01001-000')
        self.assertContains(detalhe, 'data-mostrar-endereco', count=2)
        dados.update({
            'enderecos-INITIAL_FORMS': 2, 'enderecos-0-id': casa.pk,
            'enderecos-0-numero': '11', 'enderecos-1-id': segundo.pk,
            'enderecos-1-DELETE': 'on',
        })
        editar = reverse('passageiro_editar', args=[passageiro.pk])
        formulario = self.client.get(editar)
        self.assertContains(formulario, 'data-endereco>', count=2)
        self.assertContains(formulario, 'data-endereco open>', count=1)
        resposta = self.client.post(editar, {**dados, 'enderecos-0-cep': '1234567'})
        self.assertContains(resposta, 'data-endereco open>', count=2)
        self.assertContains(resposta, 'Informe um CEP com 8 dígitos.')
        self.assertRedirects(self.client.post(editar, dados), reverse('passageiro_lista'))
        self.assertEqual(passageiro.enderecos.get().numero, '11')

    def test_rejeita_cpf_invalido(self):
        resposta = self.client.post(reverse('passageiro_nova'), {
            'nome': 'Maria', 'documento': '111.111.111-11', 'telefone': '83988888888',
            'enderecos-TOTAL_FORMS': 0, 'enderecos-INITIAL_FORMS': 0,
        })
        self.assertContains(resposta, 'CPF inválido')
        self.assertFalse(Passageiro.objects.exists())

    def test_edita_titulo_e_preserva_endereco_usado_no_percurso(self):
        passageiro = Passageiro.objects.create(
            nome='Maria', documento='529.982.247-25', telefone='(83) 98888-8888',
        )
        endereco = Endereco.objects.create(titulo='Casa', proprietario=passageiro)
        outro = Endereco.objects.create(titulo='Escola')
        dados_rota = {
            'nome': 'R1', 'duracao_minutos': 15, 'distancia_km': 3,
            'percurso': json.dumps([{'endereco_id': endereco.pk}, {'endereco_id': outro.pk}]),
        }
        self.assertRedirects(self.client.post(reverse('rota_nova'), dados_rota), reverse('rota_lista'))
        editar = reverse('passageiro_editar', args=[passageiro.pk])
        dados = {
            'nome': passageiro.nome, 'documento': passageiro.documento, 'telefone': passageiro.telefone,
            'enderecos-TOTAL_FORMS': 1, 'enderecos-INITIAL_FORMS': 1,
            'enderecos-0-id': endereco.pk, 'enderecos-0-titulo': 'Casa atualizada',
        }
        self.assertRedirects(self.client.post(editar, dados), reverse('passageiro_lista'))
        rota = Rota.objects.get()
        self.assertEqual(rota.origem, 'Casa atualizada')
        self.assertEqual(rota.pontos.first().nome, 'Casa atualizada')
        self.assertRedirects(self.client.post(editar, {**dados, 'enderecos-0-DELETE': 'on'}), reverse('passageiro_lista'))
        self.assertFalse(passageiro.enderecos.exists())
        self.assertEqual(rota.pontos.first().endereco_id, endereco.pk)


class ViagemTest(BaseTeste):
    def setUp(self):
        super().setUp()
        self.rota = Rota.objects.create(nome='R1', origem='A', destino='B',
                                        distancia_km=100, duracao_minutos=120)
        self.veiculo = Veiculo.objects.create(placa='ABC1234', marca='M', modelo='Van', ano=2020,
                                              tipo='VAN', capacidade=2)
        self.veiculo2 = Veiculo.objects.create(placa='DEF5678', marca='M', modelo='Van', ano=2020,
                                               tipo='VAN', capacidade=5)
        validade = date.today() + timedelta(days=365)
        self.mot = Motorista.objects.create(nome='João', cpf='111.111.111-11', data_nascimento='1990-01-01',
                                            cnh_numero='11111111111', cnh_categoria='D',
                                            cnh_validade=validade, telefone='1')
        self.mot2 = Motorista.objects.create(nome='Pedro', cpf='222.222.222-22', data_nascimento='1990-01-01',
                                             cnh_numero='22222222222', cnh_categoria='D',
                                             cnh_validade=validade, telefone='1')
        self.ps = [Passageiro.objects.create(nome=f'P{i}', documento=str(i), telefone='1') for i in range(3)]
        self.partida = (timezone.localtime() + timedelta(days=2)).replace(second=0, microsecond=0)

    def dados(self, **extra):
        base = {'data_hora_partida': self.partida.strftime('%Y-%m-%dT%H:%M'),
                'rota': self.rota.pk, 'veiculo': self.veiculo.pk, 'motorista': self.mot.pk,
                'passageiros': [self.ps[0].pk]}
        base.update(extra)
        return base

    def test_crud_completo(self):
        self.assertRedirects(self.client.post(reverse('viagem_nova'), self.dados()), reverse('viagem_lista'))
        v = Viagem.objects.get()
        self.assertEqual(v.status, 'AGENDADA')
        self.assertContains(self.client.get(reverse('viagem_lista') + '?q=ABC1234'), 'R1')
        self.assertContains(self.client.get(reverse('viagem_lista') + '?status=AGENDADA'), 'R1')
        self.assertNotContains(self.client.get(reverse('viagem_lista') + '?status=CONCLUIDA'), 'ABC1234')
        self.assertContains(self.client.get(reverse('viagem_detalhe', args=[v.pk])), 'P0')
        self.client.post(reverse('viagem_editar', args=[v.pk]),
                         self.dados(passageiros=[self.ps[0].pk, self.ps[1].pk]))
        self.assertEqual(v.passageiros.count(), 2)
        self.client.post(reverse('viagem_excluir', args=[v.pk]))
        self.assertEqual(Viagem.objects.count(), 0)

    def test_data_no_passado(self):
        passado = (timezone.localtime() - timedelta(days=1)).strftime('%Y-%m-%dT%H:%M')
        self.assertContains(self.client.post(reverse('viagem_nova'), self.dados(data_hora_partida=passado)), 'passado')

    def test_capacidade(self):
        r = self.client.post(reverse('viagem_nova'), self.dados(passageiros=[p.pk for p in self.ps]))
        self.assertContains(r, 'comporta 2')
        self.assertEqual(Viagem.objects.count(), 0)

    def test_conflito_agenda(self):
        self.client.post(reverse('viagem_nova'), self.dados())
        outra = (self.partida + timedelta(hours=1)).strftime('%Y-%m-%dT%H:%M')
        r = self.client.post(reverse('viagem_nova'), self.dados(data_hora_partida=outra))
        self.assertContains(r, 'Veículo já alocado')
        self.assertContains(r, 'Motorista já alocado')
        self.assertEqual(Viagem.objects.count(), 1)
        self.client.post(reverse('viagem_nova'), self.dados(
            veiculo=self.veiculo2.pk, motorista=self.mot2.pk, passageiros=[self.ps[1].pk]))
        self.assertEqual(Viagem.objects.count(), 2)
        depois = (self.partida + timedelta(hours=3)).strftime('%Y-%m-%dT%H:%M')
        self.client.post(reverse('viagem_nova'), self.dados(
            data_hora_partida=depois, motorista=self.mot2.pk, passageiros=[self.ps[2].pk]))
        self.assertEqual(Viagem.objects.count(), 3)

    def test_cnh_vencida_na_data_da_viagem(self):
        self.mot.cnh_validade = date.today() + timedelta(days=1)
        self.mot.save()
        self.assertContains(self.client.post(reverse('viagem_nova'), self.dados()), 'vencida na data da viagem')

    def test_fluxo_de_status_e_situacao_do_veiculo(self):
        self.client.post(reverse('viagem_nova'), self.dados())
        v = Viagem.objects.get()
        self.client.post(reverse('viagem_status', args=[v.pk, 'iniciar']))
        v.refresh_from_db()
        self.veiculo.refresh_from_db()
        self.assertEqual((v.status, self.veiculo.situacao), ('EM_ANDAMENTO', 'EM_VIAGEM'))
        r = self.client.get(reverse('viagem_editar', args=[v.pk]))
        self.assertRedirects(r, reverse('viagem_detalhe', args=[v.pk]))
        self.client.post(reverse('viagem_status', args=[v.pk, 'concluir']))
        v.refresh_from_db()
        self.veiculo.refresh_from_db()
        self.assertEqual((v.status, self.veiculo.situacao), ('CONCLUIDA', 'DISPONIVEL'))

    def test_exclusao_protegida_por_viagem(self):
        self.client.post(reverse('viagem_nova'), self.dados())
        for nome, obj in [('rota_excluir', self.rota), ('veiculo_excluir', self.veiculo),
                          ('motorista_excluir', self.mot)]:
            r = self.client.post(reverse(nome, args=[obj.pk]), follow=True)
            self.assertContains(r, 'existem viagens vinculadas')
            self.assertTrue(type(obj).objects.filter(pk=obj.pk).exists())
