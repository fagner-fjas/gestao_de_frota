from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ('frota', '0011_pacote'),
    ]

    operations = [
        migrations.RenameField(
            model_name='pacote',
            old_name='endereco_entrega',
            new_name='endereco_entrega_legado',
        ),
        migrations.AlterField(
            model_name='pacote',
            name='endereco_entrega_legado',
            field=models.CharField(
                'endereço de entrega legado', max_length=255, blank=True,
                default='', editable=False,
            ),
        ),
    ]
