from decimal import Decimal

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone


class Rota(models.Model):
    nome = models.CharField('nome / código', max_length=100, unique=True)
    origem = models.CharField(max_length=100)
    destino = models.CharField(max_length=100)
    endereco_origem = models.ForeignKey(
        'Endereco', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='rotas_com_partida', verbose_name='endereço da partida',
    )
    endereco_destino = models.ForeignKey(
        'Endereco', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='rotas_com_chegada', verbose_name='endereço da chegada',
    )
    distancia_km = models.DecimalField(
        'distância (km)', max_digits=7, decimal_places=1,
        validators=[MinValueValidator(Decimal('0'))],
    )
    duracao_minutos = models.PositiveIntegerField(
        'duração (minutos)', validators=[MinValueValidator(1)],
    )
    observacoes = models.TextField('observações', blank=True)
    ativa = models.BooleanField(default=True)

    class Meta:
        ordering = ['nome']
        verbose_name = 'rota'
        verbose_name_plural = 'rotas'

    def __str__(self):
        return f'{self.nome} ({self.origem} → {self.destino})'

    def pontos_percurso(self):
        pontos = list(self.pontos.select_related('endereco')) if self.pk else []
        if pontos:
            return pontos
        return [
            PontoRota(ordem=1, nome=self.origem, endereco=self.endereco_origem),
            PontoRota(ordem=2, nome=self.destino, endereco=self.endereco_destino),
        ] if self.pk else []


class Motorista(models.Model):
    class CategoriaCNH(models.TextChoices):
        A = 'A', 'A'
        B = 'B', 'B'
        C = 'C', 'C'
        D = 'D', 'D'
        E = 'E', 'E'

    nome = models.CharField('nome completo', max_length=150)
    cpf = models.CharField('CPF', max_length=14, unique=True)
    data_nascimento = models.DateField('data de nascimento')
    cnh_numero = models.CharField('Nº da CNH', max_length=11, unique=True)
    cnh_categoria = models.CharField(
        'categorias da CNH', max_length=5,
        validators=[RegexValidator(
            r'^(?=[A-E])A?B?C?D?E?\Z', 'Informe categorias de CNH válidas, de A a E.',
        )],
    )
    cnh_validade = models.DateField('validade da CNH')
    telefone = models.CharField(max_length=20)
    email = models.EmailField('e-mail', blank=True)
    ativo = models.BooleanField(default=True)
    enderecos = GenericRelation('Endereco')

    class Meta:
        ordering = ['nome']
        verbose_name = 'motorista'
        verbose_name_plural = 'motoristas'

    def clean(self):
        if self.cnh_validade and self.cnh_validade < timezone.localdate():
            raise ValidationError({'cnh_validade': 'CNH vencida.'})

    def get_cnh_categoria_display(self):
        return ', '.join(self.cnh_categoria)

    def __str__(self):
        return self.nome


class Veiculo(models.Model):
    class Tipo(models.TextChoices):
        CARRO = 'CARRO', 'Carro'
        VAN = 'VAN', 'Van'
        MICROONIBUS = 'MICROONIBUS', 'Micro-ônibus'
        ONIBUS = 'ONIBUS', 'Ônibus'
        CAMINHAO = 'CAMINHAO', 'Caminhão'

    traccar_device_id = models.PositiveIntegerField(
        "ID do dispositivo Traccar",
        null=True,
        blank=True,
        unique=True,
        )

    class Situacao(models.TextChoices):
        DISPONIVEL = 'DISPONIVEL', 'Disponível'
        EM_VIAGEM = 'EM_VIAGEM', 'Em viagem'
        MANUTENCAO = 'MANUTENCAO', 'Em manutenção'
        INATIVO = 'INATIVO', 'Inativo'

    placa = models.CharField(max_length=8, unique=True)
    nome = models.CharField(max_length=100, blank=True)
    marca = models.CharField(max_length=50)
    modelo = models.CharField(max_length=50)
    ano = models.PositiveIntegerField('ano de fabricação')
    tipo = models.CharField(max_length=20, choices=Tipo.choices)
    capacidade = models.PositiveIntegerField(
        'capacidade de passageiros', validators=[MinValueValidator(1)],
    )
    quilometragem = models.PositiveIntegerField('quilometragem atual', default=0)
    situacao = models.CharField(
        'situação', max_length=20, choices=Situacao.choices, default=Situacao.DISPONIVEL,
    )

    class Meta:
        ordering = ['placa']
        verbose_name = 'veículo'
        verbose_name_plural = 'veículos'

    def __str__(self):
        return f'{self.placa} - {self.modelo}'


class Passageiro(models.Model):
    nome = models.CharField('nome completo', max_length=150)
    documento = models.CharField('CPF / documento', max_length=20, unique=True)
    telefone = models.CharField(max_length=20)
    email = models.EmailField('e-mail', blank=True)
    ativo = models.BooleanField(default=True)
    enderecos = GenericRelation('Endereco')

    class Meta:
        ordering = ['nome']
        verbose_name = 'passageiro'
        verbose_name_plural = 'passageiros'

    def __str__(self):
        return self.nome



class Endereco(models.Model):
    UFS = (
        'AC', 'AL', 'AP', 'AM', 'BA', 'CE', 'DF', 'ES', 'GO', 'MA', 'MT', 'MS',
        'MG', 'PA', 'PB', 'PR', 'PE', 'PI', 'RJ', 'RN', 'RS', 'RO', 'RR', 'SC',
        'SP', 'SE', 'TO',
    )

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, null=True, blank=True)
    object_id = models.PositiveBigIntegerField(null=True, blank=True)
    proprietario = GenericForeignKey()
    titulo = models.CharField('título', max_length=100, db_index=True)
    cep = models.CharField('CEP', max_length=9, blank=True, db_index=True, validators=[
        RegexValidator(r'^[0-9]{5}-[0-9]{3}\Z', 'Informe um CEP com 8 dígitos.'),
    ])
    logradouro = models.CharField('logradouro (rua, avenida etc.)', max_length=255, blank=True, db_index=True)
    numero = models.CharField('número', max_length=20, blank=True)
    bairro = models.CharField(max_length=120, blank=True)
    cidade = models.CharField(max_length=120, blank=True, db_index=True)
    uf = models.CharField('UF', max_length=2, choices=[(uf, uf) for uf in UFS], blank=True)
    latitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-90), MaxValueValidator(90)],
    )
    longitude = models.DecimalField(
        max_digits=9, decimal_places=6, null=True, blank=True,
        validators=[MinValueValidator(-180), MaxValueValidator(180)],
    )

    class Meta:
        ordering = ['pk']
        verbose_name = 'endereço'
        verbose_name_plural = 'endereços'
        indexes = [models.Index(fields=['content_type', 'object_id'], name='frota_endereco_proprietario')]
        constraints = [
            models.CheckConstraint(
                condition=~models.Q(titulo=''), name='frota_endereco_titulo_preenchido',
            ),
            models.CheckConstraint(
                condition=models.Q(content_type__isnull=True, object_id__isnull=True)
                | models.Q(content_type__isnull=False, object_id__isnull=False),
                name='frota_endereco_proprietario_completo',
            ),
            models.CheckConstraint(
                condition=models.Q(latitude__isnull=True, longitude__isnull=True)
                | models.Q(latitude__isnull=False, longitude__isnull=False),
                name='frota_endereco_coordenadas_completas',
            ),
        ]

    def clean(self):
        if self.latitude is None and self.longitude is not None:
            raise ValidationError({'latitude': 'Informe também a latitude.'})
        if self.longitude is None and self.latitude is not None:
            raise ValidationError({'longitude': 'Informe também a longitude.'})

    def __str__(self):
        nome = self.titulo or self.logradouro or self.cidade or self.cep
        if nome:
            return nome
        if self.latitude is not None and self.longitude is not None:
            return f'{self.latitude}, {self.longitude}'
        return f'Endereço #{self.pk}' if self.pk else 'Endereço'


class PontoRota(models.Model):
    rota = models.ForeignKey(Rota, on_delete=models.CASCADE, related_name='pontos')
    ordem = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    nome = models.CharField(max_length=100)
    endereco = models.ForeignKey(Endereco, on_delete=models.PROTECT)

    class Meta:
        ordering = ['ordem']
        constraints = [
            models.UniqueConstraint(fields=['rota', 'ordem'], name='frota_ponto_rota_ordem_unica'),
        ]

    def __str__(self):
        return self.nome


class ProgramacaoRecorrente(models.Model):

    nome = models.CharField(max_length=120)
    rota = models.ForeignKey(Rota, on_delete=models.PROTECT)
    motorista_padrao = models.ForeignKey(
        Motorista, on_delete=models.PROTECT, related_name='programacoes_padrao'
    )
    veiculo_padrao = models.ForeignKey(
        Veiculo, on_delete=models.PROTECT, related_name='programacoes_padrao'
    )
    passageiros = models.ManyToManyField(Passageiro, blank=True)
    # Segunda-feira = 0, domingo = 6. Exemplo: "0,1,2,3,4".
    dias_semana = models.CharField(max_length=13)
    hora_partida = models.TimeField()
    data_inicio = models.DateField()
    data_fim = models.DateField(null=True, blank=True)
    ativa = models.BooleanField(default=True)
    criado_em = models.DateTimeField(auto_now_add=True)
    atualizado_em = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['nome', 'id']
        verbose_name = 'programação recorrente'
        verbose_name_plural = 'programações recorrentes'

    def clean(self):
        super().clean()
        if self.data_fim and self.data_inicio and self.data_fim < self.data_inicio:
            raise ValidationError({'data_fim': 'A data final deve ser posterior à inicial.'})
        try:
            dias = [int(item) for item in self.dias_semana.split(',')]
        except (ValueError, AttributeError):
            dias = []
        if not dias or len(set(dias)) != len(dias) or not set(dias).issubset(set(range(7))):
            raise ValidationError({'dias_semana': 'Escolha dias válidos, sem repetições.'})

    def __str__(self):
        return self.nome

    DIAS_EXTENSO = (
        'Segunda-feira', 'Terça-feira', 'Quarta-feira', 'Quinta-feira',
        'Sexta-feira', 'Sábado', 'Domingo',
    )
    DIAS_ABREVIADOS = ('Seg', 'Ter', 'Qua', 'Qui', 'Sex', 'Sáb', 'Dom')

    @property
    def dias_semana_indices(self):
        try:
            dias = [int(parte.strip()) for parte in self.dias_semana.split(',')]
        except (AttributeError, ValueError):
            return ()
        if not dias or len(dias) != len(set(dias)) or any(d < 0 or d > 6 for d in dias):
            return ()
        return tuple(sorted(dias))

    @property
    def dias_semana_por_extenso(self):
        return ', '.join(self.DIAS_EXTENSO[d] for d in self.dias_semana_indices) or '—'

    @property
    def dias_semana_resumidos(self):
        return ', '.join(self.DIAS_ABREVIADOS[d] for d in self.dias_semana_indices) or '—'


class Viagem(models.Model):
    class Status(models.TextChoices):
        AGENDADA = 'AGENDADA', 'Agendada'
        EM_ANDAMENTO = 'EM_ANDAMENTO', 'Em andamento'
        CONCLUIDA = 'CONCLUIDA', 'Concluída'
        CANCELADA = 'CANCELADA', 'Cancelada'

    programacao_recorrente = models.ForeignKey(
        ProgramacaoRecorrente, null=True, blank=True,
        on_delete=models.PROTECT, related_name='viagens',
    )
    data_programada = models.DateField(null=True, blank=True)
    passageiros_embarcados = models.PositiveIntegerField(null=True, blank=True)
    confirmado_em = models.DateTimeField(null=True, blank=True)
    confirmado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='viagens_confirmadas',
    )
    data_hora_partida = models.DateTimeField('data e hora de partida', db_index=True)
    iniciada_em = models.DateTimeField('início real', null=True, blank=True, editable=False)
    finalizada_em = models.DateTimeField('término real', null=True, blank=True, editable=False)
    rota = models.ForeignKey(Rota, on_delete=models.PROTECT)
    veiculo = models.ForeignKey(Veiculo, on_delete=models.PROTECT, verbose_name='veículo')
    motorista = models.ForeignKey(Motorista, on_delete=models.PROTECT)
    passageiros = models.ManyToManyField(Passageiro, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.AGENDADA, db_index=True,
    )

    class Meta:
        ordering = ['data_hora_partida']
        verbose_name = 'viagem'
        verbose_name_plural = 'viagens'
        constraints = [
            models.UniqueConstraint(
                fields=['programacao_recorrente', 'data_programada'],
                name='unica_viagem_por_programacao_data',
            ),
            models.CheckConstraint(
                condition=models.Q(iniciada_em__isnull=True)
                | models.Q(finalizada_em__isnull=True)
                | models.Q(finalizada_em__gte=models.F('iniciada_em')),
                name='viagem_intervalo_real_valido',
            ),
        ]

    @property
    def total_passageiros(self):
        return len(self.passageiros.all())

    @property
    def passageiros_texto(self):
        return ', '.join(p.nome for p in self.passageiros.all())

    def __str__(self):
        partida = timezone.localtime(self.data_hora_partida)
        return f'{self.rota.nome} em {partida:%d/%m/%Y %H:%M}'


class Pacote(models.Model):
    
    class Status(models.TextChoices):
        PENDENTE = 'PENDENTE', 'Pendente'
        ENTREGUE = 'ENTREGUE', 'Entregue'
        NAO_ENTREGUE = 'NAO_ENTREGUE', 'Não entregue'
        CANCELADO = 'CANCELADO', 'Cancelado'

    viagem = models.ForeignKey(
        Viagem, on_delete=models.PROTECT, related_name='pacotes',
    )
    descricao = models.CharField('descrição do conteúdo', max_length=255)
    destinatario = models.CharField('destinatário', max_length=150)
    # Preserva valores da primeira versão; a entrega usa o destino da rota.
    endereco_entrega_legado = models.CharField(
        'endereço de entrega legado', max_length=255, blank=True, default='', editable=False,
    )
    telefone = models.CharField('telefone do destinatário', max_length=20, blank=True)
    observacoes = models.TextField('observações', max_length=1000, blank=True)
    status = models.CharField(
        max_length=20, choices=Status.choices, default=Status.PENDENTE, db_index=True,
    )
    recebido_por = models.CharField('quem recebeu', max_length=150, blank=True)
    motivo_nao_entrega = models.CharField('motivo', max_length=255, blank=True)
    resultado_em = models.DateTimeField('resultado registrado em', null=True, blank=True)
    resultado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='resultados_pacotes', verbose_name='resultado registrado por',
    )

    class Meta:
        ordering = ['pk']
        verbose_name = 'pacote'
        verbose_name_plural = 'pacotes'
        indexes = [models.Index(fields=['viagem', 'status'], name='pacote_viagem_status_idx')]
        constraints = [
            models.CheckConstraint(
                condition=(
                    models.Q(status='PENDENTE', resultado_em__isnull=True,
                             resultado_por__isnull=True, recebido_por='', motivo_nao_entrega='')
                    | (models.Q(status='ENTREGUE', resultado_em__isnull=False, motivo_nao_entrega='')
                       & ~models.Q(recebido_por=''))
                    | (models.Q(status__in=['NAO_ENTREGUE', 'CANCELADO'],
                                resultado_em__isnull=False, recebido_por='')
                       & ~models.Q(motivo_nao_entrega=''))
                ),
                name='pacote_resultado_consistente',
            ),
        ]

    @property
    def status_operacional(self):
        if self.status == self.Status.PENDENTE and self.viagem.status == Viagem.Status.EM_ANDAMENTO:
            return 'EM_TRANSPORTE'
        return self.status

    @property
    def status_operacional_texto(self):
        if self.status_operacional == 'EM_TRANSPORTE':
            return 'Em transporte'
        return self.get_status_display()

    def __str__(self):
        return f'Pacote #{self.pk} — {self.descricao}'


class AcessoMotorista(models.Model):
    usuario = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='acesso_motorista',
        limit_choices_to={'is_staff': False, 'is_superuser': False},
    )
    motorista = models.OneToOneField(
        Motorista, on_delete=models.PROTECT, related_name='acesso_painel',
    )

    class Meta:
        verbose_name = 'acesso de motorista'
        verbose_name_plural = 'acessos de motoristas'

    def clean(self):
        if self.usuario_id and (self.usuario.is_staff or self.usuario.is_superuser):
            raise ValidationError({'usuario': 'Vincule uma conta exclusiva de motorista, sem perfil administrativo.'})

    def __str__(self):
        return f'{self.motorista} — {self.usuario}'


class PresencaViagem(models.Model):
    viagem = models.ForeignKey(Viagem, on_delete=models.PROTECT, related_name='presencas')
    passageiro = models.ForeignKey(Passageiro, on_delete=models.PROTECT)
    presente = models.BooleanField()
    registrado_em = models.DateTimeField()
    registrado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False,
        related_name='presencas_registradas',
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['viagem', 'passageiro'], name='presenca_viagem_passageiro_unica'),
        ]
        verbose_name = 'presença na viagem'
        verbose_name_plural = 'presenças nas viagens'
