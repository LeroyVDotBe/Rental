from django.db import migrations


def video_toevoegen(apps, schema_editor):
    """Bestaande organisaties krijgen de nieuwe standaardcategorie Video, net na Geluid."""
    Organisatie = apps.get_model('accounts', 'Organisatie')
    Categorie = apps.get_model('inventaris', 'Categorie')
    for org in Organisatie.objects.all():
        cats = Categorie.objects.filter(organisatie=org)
        if cats.filter(naam__iexact='video').exists():
            continue
        geluid = cats.filter(naam__iexact='geluid').first()
        if geluid:
            volgorde = geluid.volgorde  # zelfde volgorde: alfabetisch komt Video net na Geluid
        else:
            volgorde = (cats.order_by('-volgorde').values_list('volgorde', flat=True).first() or 0) + 1
        Categorie.objects.create(organisatie=org, naam='Video', icoon='display', volgorde=volgorde)


class Migration(migrations.Migration):
    dependencies = [
        ('inventaris', '0001_initial'),
        ('accounts', '0002_rollen_en_uitnodigingen'),
    ]
    operations = [migrations.RunPython(video_toevoegen, migrations.RunPython.noop)]
