"""Eerste configuratie bij het opstarten van de container (veilig om bij elke start uit te voeren).

- Lege database: maakt de organisaties aan (ORGANISATIES, standaard "S&L Productions,Ambiance Fabriek"),
  of laadt de demodata als DEMO_DATA=1.
- Maakt een superadmin aan uit ADMIN_GEBRUIKER / ADMIN_WACHTWOORD als er nog geen superadmin bestaat.
Bestaande gegevens worden nooit gewijzigd of overschreven.
"""
import os

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import transaction

from accounts.models import Gebruiker, Lidmaatschap, Organisatie, Rol


class Command(BaseCommand):
    help = 'Eerste configuratie: organisaties en superadmin aanmaken als ze nog niet bestaan.'

    def handle(self, *args, **opts):
        if not Organisatie.objects.exists():
            if os.environ.get('DEMO_DATA', '0') == '1':
                self.stdout.write('Lege database: demodata wordt geladen (DEMO_DATA=1).')
                call_command('demo_data', verbosity=0)
                self.stdout.write(self.style.WARNING(
                    'Demodata geladen met gekende wachtwoorden (eigenaar/admin1234, …): enkel om te testen!'))
            else:
                namen = [n.strip() for n in os.environ.get(
                    'ORGANISATIES', 'S&L Productions,Ambiance Fabriek').split(',') if n.strip()]
                for naam in namen:
                    Organisatie.objects.create(naam=naam)
                self.stdout.write(f'Organisaties aangemaakt: {", ".join(namen)}.')

        gebruiker = os.environ.get('ADMIN_GEBRUIKER', '').strip()
        wachtwoord = os.environ.get('ADMIN_WACHTWOORD', '')
        if Gebruiker.objects.filter(is_superuser=True).exists():
            return
        if not (gebruiker and wachtwoord):
            self.stdout.write(self.style.WARNING(
                'Er is nog geen superadmin. Stel ADMIN_GEBRUIKER en ADMIN_WACHTWOORD in en herstart de container, '
                'of voer uit: python manage.py createsuperuser'))
            return
        if len(wachtwoord) < 10:
            self.stdout.write(self.style.ERROR('ADMIN_WACHTWOORD moet minstens 10 tekens lang zijn; '
                                               'superadmin niet aangemaakt.'))
            return
        with transaction.atomic():
            g = Gebruiker.objects.filter(username=gebruiker).first()
            if g is None:
                g = Gebruiker.objects.create_superuser(gebruiker, os.environ.get('ADMIN_EMAIL', ''), wachtwoord)
            else:
                g.is_superuser = g.is_staff = True
                g.set_password(wachtwoord)
                g.save()
            for org in Organisatie.objects.all():
                Lidmaatschap.objects.get_or_create(gebruiker=g, organisatie=org, defaults={'rol': Rol.eigenaar_van(org)})
        self.stdout.write(self.style.SUCCESS(
            f'Superadmin "{gebruiker}" aangemaakt. Je kan ADMIN_WACHTWOORD nu weer leegmaken; '
            f'wijzig het wachtwoord later via Profiel & wachtwoord.'))
