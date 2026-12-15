from django.db import models


class DispositivoGPS(models.Model):
    """Cadastro administrativo e associação 1:1 com a frota.

    O Traccar é a fonte de verdade para dispositivos e telemetria.
    O Django mantém apenas o vínculo e metadados administrativos.
    """

    nome = models.CharField("nome administrativo", max_length=120)
    traccar_id = models.PositiveBigIntegerField(
        "ID do dispositivo no Traccar", unique=True
    )
    # Nulo até a sincronização com a API (inclusive para vínculos legados).
    unique_id = models.CharField(
        "identificador único no Traccar",
        max_length=128,
        unique=True,
        null=True,
        blank=True,
    )
    veiculo = models.OneToOneField(
        "frota.Veiculo",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="dispositivo_gps",
        verbose_name="veículo associado",
    )
    ativo = models.BooleanField("ativo administrativamente", default=True)
    criado_em = models.DateTimeField("criado em", auto_now_add=True)
    atualizado_em = models.DateTimeField("atualizado em", auto_now=True)

    class Meta:
        ordering = ("nome", "id")
        verbose_name = "dispositivo GPS"
        verbose_name_plural = "dispositivos GPS"

    def __str__(self):
        return f"{self.nome} (Traccar #{self.traccar_id})"


class HistoricoAssociacaoGPS(models.Model):
    """Intervalo confirmado de vínculo entre veículo e rastreador.

    Os intervalos são semiabertos [inicio, fim); fim nulo indica vínculo aberto.
    As alterações normais são feitas pelo serviço transacional de associações.
    Nenhuma coordenada GPS é armazenada no Django.
    """

    dispositivo = models.ForeignKey(
        DispositivoGPS, on_delete=models.PROTECT, related_name='historico_associacoes',
    )
    veiculo = models.ForeignKey(
        'frota.Veiculo', on_delete=models.PROTECT, related_name='historico_gps',
    )
    traccar_id = models.PositiveBigIntegerField(editable=False)
    inicio = models.DateTimeField('início confirmado')
    fim = models.DateTimeField('fim do vínculo', null=True, blank=True)

    class Meta:
        ordering = ('inicio', 'pk')
        verbose_name = 'histórico de associação GPS'
        verbose_name_plural = 'históricos de associação GPS'
        indexes = [
            models.Index(fields=['veiculo', 'inicio'], name='histgps_veiculo_inicio'),
            models.Index(fields=['dispositivo', 'inicio'], name='histgps_disp_inicio'),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(fim__isnull=True) | models.Q(fim__gte=models.F('inicio')),
                name='histgps_intervalo_valido',
            ),
        ]

    def __str__(self):
        return f'{self.veiculo} / GPS #{self.traccar_id} desde {self.inicio}'
