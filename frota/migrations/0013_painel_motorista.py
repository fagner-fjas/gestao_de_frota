import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('frota', '0012_pacote_endereco_legado'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='AcessoMotorista',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('motorista', models.OneToOneField(on_delete=django.db.models.deletion.PROTECT, related_name='acesso_painel', to='frota.motorista')),
                ('usuario', models.OneToOneField(limit_choices_to={'is_staff': False, 'is_superuser': False}, on_delete=django.db.models.deletion.CASCADE, related_name='acesso_motorista', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'verbose_name': 'acesso de motorista',
                'verbose_name_plural': 'acessos de motoristas',
            },
        ),
        migrations.CreateModel(
            name='PresencaViagem',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('presente', models.BooleanField()),
                ('registrado_em', models.DateTimeField()),
                ('passageiro', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, to='frota.passageiro')),
                ('registrado_por', models.ForeignKey(editable=False, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='presencas_registradas', to=settings.AUTH_USER_MODEL)),
                ('viagem', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='presencas', to='frota.viagem')),
            ],
            options={
                'verbose_name': 'presença na viagem',
                'verbose_name_plural': 'presenças nas viagens',
                'constraints': [models.UniqueConstraint(fields=('viagem', 'passageiro'), name='presenca_viagem_passageiro_unica')],
            },
        ),
    ]
