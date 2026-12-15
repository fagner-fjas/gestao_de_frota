from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from frota.models import Veiculo
from rastreamento.models import DispositivoGPS, HistoricoAssociacaoGPS


class Command(BaseCommand):
    help = 'Amplia retrospectivamente um vínculo somente após confirmação documental do operador.'

    def add_arguments(self, parser):
        parser.add_argument('vinculo_id', type=int)
        parser.add_argument('inicio', help='ISO 8601 com fuso horário, ex.: 2026-12-01T08:00:00-03:00')
        parser.add_argument('--confirmar', action='store_true', help='Confirme que o veículo usava este GPS nessa data.')

    def handle(self, *args, **options):
        if not options['confirmar']:
            raise CommandError('Valide a associação no período anterior antes de usar --confirmar.')
        try:
            novo_inicio = parse_datetime(options['inicio'])
        except (ValueError, TypeError):
            novo_inicio = None
        if novo_inicio is None or timezone.is_naive(novo_inicio):
            raise CommandError('Informe uma data e hora ISO 8601 com fuso horário.')

        with transaction.atomic():
            try:
                anterior = HistoricoAssociacaoGPS.objects.get(pk=options['vinculo_id'])
                gps = DispositivoGPS.objects.select_for_update().get(pk=anterior.dispositivo_id)
                Veiculo.objects.select_for_update().get(pk=anterior.veiculo_id)
                vinculo = HistoricoAssociacaoGPS.objects.select_for_update().get(pk=anterior.pk)
            except (HistoricoAssociacaoGPS.DoesNotExist, DispositivoGPS.DoesNotExist, Veiculo.DoesNotExist):
                raise CommandError('Vínculo não encontrado.')
            if novo_inicio >= vinculo.inicio:
                raise CommandError('O horário confirmado deve ser anterior ao início registrado.')
            if gps.traccar_id != vinculo.traccar_id or (
                vinculo.fim is None and gps.veiculo_id != vinculo.veiculo_id
            ):
                raise CommandError('Vínculo ou identidade GPS divergente.')
            conflito = (
                HistoricoAssociacaoGPS.objects
                .filter(Q(dispositivo=gps) | Q(veiculo_id=vinculo.veiculo_id))
                .filter(inicio__lt=vinculo.inicio)
                .filter(Q(fim__isnull=True) | Q(fim__gt=novo_inicio))
                .exclude(pk=vinculo.pk)
                .exclude(fim__lte=F('inicio'))
                .exists()
            )
            if conflito:
                raise CommandError('O início informado sobrepõe outra associação do GPS ou veículo.')
            vinculo.inicio = novo_inicio
            vinculo.save(update_fields=['inicio'])
        self.stdout.write(self.style.SUCCESS(f'Início do vínculo #{vinculo.pk} confirmado em {novo_inicio.isoformat()}.'))
