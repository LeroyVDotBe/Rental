import django.db.models.deletion
from django.db import migrations, models
from django.utils import timezone


def kisten_van_bonnen(apps, schema_editor):
    """Bestaande bonnen: elke kist die op een regel stond, komt als kist op de bon."""
    BonRegel = apps.get_model('magazijn', 'BonRegel')
    BonKist = apps.get_model('magazijn', 'BonKist')
    per_kist = {}
    for r in BonRegel.objects.filter(kist__isnull=False).select_related('bon'):
        per_kist.setdefault((r.bon_id, r.kist_id), []).append(r)
    nu = timezone.now()
    for (bon_id, kist_id), regels in per_kist.items():
        bon = regels[0].bon
        alles_terug = all(r.aantal_retour + r.aantal_ontbrekend >= r.aantal for r in regels)
        BonKist.objects.create(
            bon_id=bon_id, kist_id=kist_id,
            geladen=bon.status != 'concept' or all(r.aantal_geladen >= r.aantal for r in regels),
            terug_op=nu if bon.status != 'concept' and (bon.status == 'retour' or alles_terug) else None)


class Migration(migrations.Migration):

    dependencies = [
        ('inventaris', '0004_kist_aantallen'),
        ('magazijn', '0003_kisten'),
    ]

    operations = [
        migrations.CreateModel(
            name='BonKist',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('geladen', models.BooleanField(default=False)),
                ('terug_op', models.DateTimeField(blank=True, null=True)),
                ('bon', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='kisten',
                                          to='magazijn.uitleverbon')),
                ('kist', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='bonkisten',
                                           to='inventaris.kist')),
            ],
            options={'verbose_name': 'kist op bon', 'verbose_name_plural': 'kisten op bon', 'ordering': ['kist__naam']},
        ),
        migrations.AddConstraint(
            model_name='bonkist',
            constraint=models.UniqueConstraint(fields=('bon', 'kist'), name='kist_eenmaal_per_bon'),
        ),
        migrations.RunPython(kisten_van_bonnen, migrations.RunPython.noop),
    ]
