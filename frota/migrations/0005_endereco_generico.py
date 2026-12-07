import django.core.validators
from django.db import migrations, models
import django.db.models.deletion


def migrar_proprietarios(apps, schema_editor):
    Endereco = apps.get_model('frota', 'Endereco')
    ContentType = apps.get_model('contenttypes', 'ContentType')
    banco = schema_editor.connection.alias
    enderecos = Endereco.objects.using(banco)
    if enderecos.exists():
        passageiro, _ = ContentType.objects.using(banco).get_or_create(
            app_label='frota', model='passageiro',
        )
        enderecos.update(content_type=passageiro, object_id=models.F('passageiro_id'))


class Migration(migrations.Migration):
    dependencies = [
        ('contenttypes', '0002_remove_content_type_name'),
        ('frota', '0004_cadastros_frota'),
    ]

    operations = [
        migrations.RenameModel('EnderecoPassageiro', 'Endereco'),
        migrations.RenameField('endereco', 'endereco', 'logradouro'),
        migrations.AlterField(
            model_name='endereco',
            name='passageiro',
            field=models.ForeignKey(
                null=True, on_delete=django.db.models.deletion.CASCADE,
                related_name='enderecos', to='frota.passageiro',
            ),
        ),
        migrations.AddField(
            model_name='endereco',
            name='content_type',
            field=models.ForeignKey(
                blank=True, null=True, on_delete=django.db.models.deletion.CASCADE,
                to='contenttypes.contenttype',
            ),
        ),
        migrations.AddField(
            model_name='endereco',
            name='object_id',
            field=models.PositiveBigIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(migrar_proprietarios),
        migrations.RemoveField('endereco', 'passageiro'),
        migrations.AlterModelOptions(
            name='endereco',
            options={'ordering': ['pk'], 'verbose_name': 'endereço', 'verbose_name_plural': 'endereços'},
        ),
        migrations.AddField(
            model_name='endereco',
            name='bairro',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name='endereco',
            name='cep',
            field=models.CharField(blank=True, max_length=9, validators=[django.core.validators.RegexValidator('^[0-9]{5}-[0-9]{3}\\Z', 'Informe um CEP com 8 dígitos.')], verbose_name='CEP'),
        ),
        migrations.AddField(
            model_name='endereco',
            name='cidade',
            field=models.CharField(blank=True, max_length=120),
        ),
        migrations.AddField(
            model_name='endereco',
            name='numero',
            field=models.CharField(blank=True, max_length=20, verbose_name='número'),
        ),
        migrations.AddField(
            model_name='endereco',
            name='uf',
            field=models.CharField(blank=True, choices=[('AC', 'AC'), ('AL', 'AL'), ('AP', 'AP'), ('AM', 'AM'), ('BA', 'BA'), ('CE', 'CE'), ('DF', 'DF'), ('ES', 'ES'), ('GO', 'GO'), ('MA', 'MA'), ('MT', 'MT'), ('MS', 'MS'), ('MG', 'MG'), ('PA', 'PA'), ('PB', 'PB'), ('PR', 'PR'), ('PE', 'PE'), ('PI', 'PI'), ('RJ', 'RJ'), ('RN', 'RN'), ('RS', 'RS'), ('RO', 'RO'), ('RR', 'RR'), ('SC', 'SC'), ('SP', 'SP'), ('SE', 'SE'), ('TO', 'TO')], max_length=2, verbose_name='UF'),
        ),
        migrations.AlterField(
            model_name='endereco',
            name='latitude',
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True, validators=[django.core.validators.MinValueValidator(-90), django.core.validators.MaxValueValidator(90)]),
        ),
        migrations.AlterField(
            model_name='endereco',
            name='logradouro',
            field=models.CharField(max_length=255, verbose_name='logradouro (rua, avenida etc.)'),
        ),
        migrations.AlterField(
            model_name='endereco',
            name='longitude',
            field=models.DecimalField(blank=True, decimal_places=6, max_digits=9, null=True, validators=[django.core.validators.MinValueValidator(-180), django.core.validators.MaxValueValidator(180)]),
        ),
        migrations.AddIndex(
            model_name='endereco',
            index=models.Index(fields=['content_type', 'object_id'], name='frota_endereco_proprietario'),
        ),
        migrations.AddConstraint(
            model_name='endereco',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('content_type__isnull', True), ('object_id__isnull', True)), models.Q(('content_type__isnull', False), ('object_id__isnull', False)), _connector='OR'), name='frota_endereco_proprietario_completo'),
        ),
        migrations.AddConstraint(
            model_name='endereco',
            constraint=models.CheckConstraint(condition=models.Q(models.Q(('latitude__isnull', True), ('longitude__isnull', True)), models.Q(('latitude__isnull', False), ('longitude__isnull', False)), _connector='OR'), name='frota_endereco_coordenadas_completas'),
        ),
    ]
