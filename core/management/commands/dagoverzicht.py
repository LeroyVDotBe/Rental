from django.conf import settings
from django.core.management.base import BaseCommand

from accounts.models import Organisatie
from core.meldingen import _claim_vandaag, dagoverzicht
from instellingen.models import Instellingen


class Command(BaseCommand):
    help = ('Mailt het dagoverzicht van elke organisatie die het aanzette (hoogstens één keer per dag). '
            'Optioneel: zonder dit commando wordt het verstuurd bij het eerste bezoek na 6 uur.')

    def add_arguments(self, parser):
        parser.add_argument('--url', default=settings.BASIS_URL,
                            help='Adres van de app voor de links in de mail, bv. https://rental.voorbeeld.be')
        parser.add_argument('--opnieuw', action='store_true', help='Ook als het vandaag al verstuurd werd.')

    def handle(self, *args, url, opnieuw, **opties):
        if not settings.EMAIL_HOST:
            self.stderr.write('Geen EMAIL_HOST ingesteld: er wordt niets gemaild.')
            return
        for org in Organisatie.objects.all():
            inst = Instellingen.voor(org)
            if not inst.mail_dagoverzicht:
                continue
            if not opnieuw and not _claim_vandaag(inst):
                continue
            verstuurd = dagoverzicht(org, url)
            self.stdout.write(f'{org}: {"verstuurd" if verstuurd else "niets te melden"}')
