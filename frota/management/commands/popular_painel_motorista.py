from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from frota.models import AcessoMotorista, Motorista, Passageiro, Rota, Veiculo, Viagem
from frota.services.agenda import conflitos_de_agenda


IDENTIFICADOR = 'Registro fictício do painel do motorista'
NOMES = (
    'Ana Beatriz Souza', 'Carlos Henrique Lima', 'Eduarda Martins',
    'Fernanda Alves', 'Gabriel Santos', 'Isabela Rodrigues',
    'Lucas Almeida', 'Mariana Oliveira', 'Pedro Henrique Costa',
    'Rafael Gomes',
)
VIAGENS = (
    ('Centro → Escola Municipal', 'Centro', 'Escola Municipal', '4.5', 25, time(7, 0), range(8)),
    ('Escola Municipal → Centro', 'Escola Municipal', 'Centro', '4.5', 25, time(12, 30), range(8)),
    ('Centro → Bairro Norte', 'Centro', 'Bairro Norte', '6.8', 35, time(16, 0), range(6, 10)),
)


class Command(BaseCommand):
    help = 'Cadastra três viagens fictícias para hoje, preservando os registros existentes.'

    def add_arguments(self, parser):
        parser.add_argument('--usuario', help='Conta exclusiva de motorista já cadastrada (opcional).')

    def handle(self, *args, **options):
        hoje = timezone.localdate()
        criadas = 0
        with transaction.atomic():
            motorista = self.motorista(hoje)
            veiculo = self.veiculo()
            passageiros = self.passageiros()
            if options['usuario']:
                self.vincular_usuario(options['usuario'], motorista)
            for nome, origem, destino, km, duracao, hora, indices in VIAGENS:
                rota, _ = Rota.objects.get_or_create(
                    nome=nome,
                    defaults={
                        'origem': origem, 'destino': destino, 'distancia_km': Decimal(km),
                        'duracao_minutos': duracao, 'observacoes': IDENTIFICADOR, 'ativa': True,
                    },
                )
                if rota.observacoes != IDENTIFICADOR or not rota.ativa:
                    raise CommandError(f'A rota "{nome}" já existe e não pertence a estes dados de teste.')
                partida = timezone.make_aware(datetime.combine(hoje, hora), timezone.get_current_timezone())
                pessoas = [passageiros[i] for i in indices]
                if Viagem.objects.filter(
                    motorista=motorista, veiculo=veiculo, rota=rota, data_hora_partida=partida,
                    programacao_recorrente__isnull=True,
                ).exists():
                    continue
                conflito = conflitos_de_agenda(partida, rota, veiculo, motorista, pessoas)
                if conflito:
                    raise CommandError(f'Não foi possível criar a viagem das {hora:%H:%M}: {conflito[0][1]}')
                viagem = Viagem.objects.create(
                    motorista=motorista, veiculo=veiculo, rota=rota,
                    data_hora_partida=partida, status=Viagem.Status.AGENDADA,
                )
                viagem.passageiros.set(pessoas)
                criadas += 1
        self.stdout.write(self.style.SUCCESS(f'{criadas} viagens novas no dia {hoje:%d/%m/%Y}.'))
        self.stdout.write(f'Motorista: {motorista.nome}')
        self.stdout.write(f'Painel: /painel-motorista/?motorista={motorista.pk}')
        self.stdout.write('Os registros fictícios existentes e suas presenças foram preservados.')

    def motorista(self, hoje):
        email = 'painel-motorista@example.invalid'
        motorista, _ = Motorista.objects.get_or_create(
            cpf='000.000.000-97',
            defaults={
                'nome': 'João Almeida', 'email': email, 'telefone': '00000000000',
                'data_nascimento': date(1990, 1, 1), 'cnh_numero': '00000000097',
                'cnh_categoria': 'D', 'cnh_validade': hoje + timedelta(days=3650), 'ativo': True,
            },
        )
        if motorista.email != email or not motorista.ativo or motorista.cnh_validade < hoje:
            raise CommandError('Já existe um motorista incompatível com os dados de teste.')
        return motorista

    def veiculo(self):
        veiculo, _ = Veiculo.objects.get_or_create(
            placa='TESTE01',
            defaults={
                'nome': IDENTIFICADOR, 'marca': 'Mercedes-Benz', 'modelo': 'Sprinter',
                'ano': 2024, 'tipo': Veiculo.Tipo.VAN, 'capacidade': 16,
                'situacao': Veiculo.Situacao.DISPONIVEL,
            },
        )
        if veiculo.nome != IDENTIFICADOR or veiculo.traccar_device_id is not None or veiculo.capacidade < 8:
            raise CommandError('Já existe um veículo incompatível com os dados de teste.')
        if veiculo.situacao not in (Veiculo.Situacao.DISPONIVEL, Veiculo.Situacao.EM_VIAGEM):
            raise CommandError('O veículo de teste está indisponível.')
        return veiculo

    def passageiros(self):
        registros = []
        for indice, nome in enumerate(NOMES, 1):
            email = f'passageiro-painel-{indice}@example.invalid'
            pessoa, _ = Passageiro.objects.get_or_create(
                documento=f'PAINEL-TESTE-{indice:03d}',
                defaults={'nome': nome, 'email': email, 'telefone': '00000000000', 'ativo': True},
            )
            if pessoa.email != email or not pessoa.ativo:
                raise CommandError('Já existe um passageiro incompatível com os dados de teste.')
            registros.append(pessoa)
        return registros

    def vincular_usuario(self, nome, motorista):
        Usuario = get_user_model()
        try:
            usuario = Usuario.objects.get(**{Usuario.USERNAME_FIELD: nome})
        except Usuario.DoesNotExist as exc:
            raise CommandError('A conta informada não existe.') from exc
        if not usuario.is_active or usuario.is_staff or usuario.is_superuser or usuario.groups.exists() or usuario.user_permissions.exists():
            raise CommandError('Informe uma conta ativa, exclusiva de motorista e sem permissões administrativas.')
        acesso = AcessoMotorista.objects.filter(usuario=usuario).first()
        if acesso:
            if acesso.motorista_id != motorista.pk:
                raise CommandError('Essa conta já está vinculada a outro motorista.')
            return
        if AcessoMotorista.objects.filter(motorista=motorista).exists():
            raise CommandError('O motorista de teste já possui uma conta vinculada.')
        AcessoMotorista.objects.create(usuario=usuario, motorista=motorista)
