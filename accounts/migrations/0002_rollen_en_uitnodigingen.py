"""Rollen worden records per organisatie (met instelbare rechten) en uitnodigingen komen erbij.

Bestaande lidmaatschappen krijgen de standaardrol met dezelfde code als hun oude rol.
"""
import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

import accounts.models


def rollen_aanmaken(apps, schema_editor):
    from accounts.rollen import STANDAARD_ROLLEN
    Organisatie = apps.get_model('accounts', 'Organisatie')
    Rol = apps.get_model('accounts', 'Rol')
    Lidmaatschap = apps.get_model('accounts', 'Lidmaatschap')
    for org in Organisatie.objects.all():
        per_code = {}
        for i, d in enumerate(STANDAARD_ROLLEN):
            per_code[d['code']] = Rol.objects.create(
                organisatie=org, code=d['code'], naam=d['naam'], beschrijving=d['beschrijving'],
                is_eigenaar=d['is_eigenaar'], alleen_eigen_opdrachten=d['alleen_eigen_opdrachten'],
                rechten=dict(d['rechten']), volgorde=i * 10)
        for lid in Lidmaatschap.objects.filter(organisatie=org):
            lid.rol_nieuw = per_code.get(lid.rol) or per_code['medewerker']
            lid.save(update_fields=['rol_nieuw'])


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0001_initial'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Rol',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('naam', models.CharField(max_length=60)),
                ('code', models.SlugField(blank=True, help_text='Interne code van een standaardrol (eigenaar, freelancer, ...).', max_length=60)),
                ('beschrijving', models.CharField(blank=True, max_length=250)),
                ('is_eigenaar', models.BooleanField(default=False, verbose_name='Eigenaar (mag alles)')),
                ('alleen_eigen_opdrachten', models.BooleanField(default=False, help_text='Ziet enkel de opdrachten waarop de gebruiker zelf als crew ingepland staat (handig voor freelancers).', verbose_name='Enkel eigen opdrachten')),
                ('rechten', models.JSONField(blank=True, default=dict)),
                ('volgorde', models.PositiveIntegerField(default=100)),
                ('organisatie', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='rollen', to='accounts.organisatie')),
            ],
            options={
                'verbose_name': 'rol',
                'verbose_name_plural': 'rollen',
                'ordering': ['volgorde', 'naam'],
                'unique_together': {('organisatie', 'naam')},
            },
        ),
        migrations.AddField(
            model_name='lidmaatschap',
            name='rol_nieuw',
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name='+', to='accounts.rol'),
        ),
        migrations.RunPython(rollen_aanmaken, migrations.RunPython.noop),
        migrations.RemoveField(model_name='lidmaatschap', name='rol'),
        migrations.RenameField(model_name='lidmaatschap', old_name='rol_nieuw', new_name='rol'),
        migrations.AlterField(
            model_name='lidmaatschap',
            name='rol',
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name='leden', to='accounts.rol'),
        ),
        migrations.AddField(
            model_name='lidmaatschap',
            name='aangemaakt',
            field=models.DateTimeField(auto_now_add=True, null=True),
        ),
        migrations.CreateModel(
            name='Uitnodiging',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.EmailField(blank=True, help_text='Optioneel: om te onthouden voor wie de link is.', max_length=254, verbose_name='E-mail')),
                ('naam', models.CharField(blank=True, max_length=150, verbose_name='Naam')),
                ('token', models.CharField(default=accounts.models._token, editable=False, max_length=64, unique=True)),
                ('aangemaakt', models.DateTimeField(auto_now_add=True)),
                ('verloopt_op', models.DateTimeField(default=accounts.models._verloopt)),
                ('gebruikt_op', models.DateTimeField(blank=True, null=True)),
                ('ingetrokken', models.BooleanField(default=False)),
                ('aangemaakt_door', models.ForeignKey(null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('gebruikt_door', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='+', to=settings.AUTH_USER_MODEL)),
                ('organisatie', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='uitnodigingen', to='accounts.organisatie')),
                ('rol', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='uitnodigingen', to='accounts.rol')),
            ],
            options={
                'verbose_name': 'uitnodiging',
                'verbose_name_plural': 'uitnodigingen',
                'ordering': ['-aangemaakt'],
            },
        ),
    ]
