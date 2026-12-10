from django.apps import AppConfig
from django.db.models.signals import post_save


def _standaard_categorieen(sender, instance, created, **kwargs):
    if created:
        from .models import Categorie
        Categorie.maak_standaard(instance)


class InventarisConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'inventaris'
    verbose_name = 'Inventaris'

    def ready(self):
        from accounts.models import Organisatie
        post_save.connect(_standaard_categorieen, sender=Organisatie, dispatch_uid='std_categorieen')
