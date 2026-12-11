from django.db import migrations, models


def serienummers_naar_aantallen(apps, schema_editor):
    """Toestellen die vast in een kist zaten worden een aantal per artikel."""
    KistInhoud = apps.get_model('inventaris', 'KistInhoud')
    tellingen = {}
    for i in KistInhoud.objects.filter(toestel__isnull=False):
        sleutel = (i.kist_id, i.artikel_id)
        tellingen[sleutel] = tellingen.get(sleutel, 0) + 1
    KistInhoud.objects.filter(toestel__isnull=False).delete()
    for (kist_id, artikel_id), n in tellingen.items():
        regel, nieuw = KistInhoud.objects.get_or_create(kist_id=kist_id, artikel_id=artikel_id, toestel=None,
                                                       defaults={'aantal': n})
        if not nieuw:
            regel.aantal += n
            regel.save(update_fields=['aantal'])


class Migration(migrations.Migration):

    dependencies = [
        ('inventaris', '0003_kisten'),
    ]

    operations = [
        migrations.RunPython(serienummers_naar_aantallen, migrations.RunPython.noop),
        migrations.RemoveConstraint(model_name='kistinhoud', name='toestel_in_een_kist'),
        migrations.RemoveConstraint(model_name='kistinhoud', name='artikel_eenmaal_per_kist'),
        migrations.AlterModelOptions(
            name='kistinhoud',
            options={'ordering': ['artikel__naam'], 'verbose_name': 'kistinhoud', 'verbose_name_plural': 'kistinhoud'},
        ),
        migrations.RemoveField(model_name='kistinhoud', name='toestel'),
        migrations.AddConstraint(
            model_name='kistinhoud',
            constraint=models.UniqueConstraint(fields=('kist', 'artikel'), name='artikel_eenmaal_in_kist'),
        ),
        migrations.AddField(
            model_name='kist',
            name='rfid_tag',
            field=models.CharField(blank=True, max_length=80, verbose_name='RFID/NFC-tag'),
        ),
    ]
