from django.core.management.base import BaseCommand

from accounts.models import Organisatie
from planning.opslag import MB, automatisch_opkuisen


class Command(BaseCommand):
    help = ('Verwijdert projectbestanden van afgeronde en geannuleerde opdrachten volgens de bewaartermijn per '
            'organisatie (Instellingen → Werking → Bestanden).')

    def handle(self, *args, **opts):
        for org in Organisatie.objects.all():
            n, totaal = automatisch_opkuisen(org)
            if n:
                self.stdout.write(f'{org}: {n} bestand(en), {round(totaal / MB)} MB verwijderd')
