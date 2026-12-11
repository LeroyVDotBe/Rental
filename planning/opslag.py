"""Opslag van projectbestanden: hoeveel er gebruikt wordt, het maximum en het opkuisen van oude bestanden."""
import logging
import threading
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.db.models import Count, Q, Sum
from django.utils import timezone

from .models import Bestand

logger = logging.getLogger(__name__)
MB = 1024 * 1024
AFGESLOTEN = ['afgerond', 'geannuleerd']


def gebruikt(org):
    return Bestand.objects.filter(opdracht__organisatie=org).aggregate(s=Sum('grootte'))['s'] or 0


def quotum(org):
    """Maximum in bytes, of None zonder limiet."""
    from instellingen.models import Instellingen
    mb = Instellingen.voor(org).bestanden_quotum_mb
    return mb * MB if mb else None


def stand(org):
    g, q = gebruikt(org), quotum(org)
    pct = min(round(g / q * 100), 100) if q else None
    return {'gebruikt': g, 'quotum': q, 'pct': pct, 'vrij': max(q - g, 0) if q else None,
            'bijna_vol': pct is not None and pct >= 90, 'vol': q is not None and g >= q}


def oude_bestanden(org, maanden):
    """Bestanden van afgeronde/geannuleerde opdrachten die al `maanden` voorbij zijn."""
    grens = timezone.now() - timedelta(days=round(maanden * 30.44))
    return Bestand.objects.filter(opdracht__organisatie=org, opdracht__status__in=AFGESLOTEN,
                                  opdracht__afbraak_einde__lt=grens)


def per_opdracht(qs):
    return (qs.values('opdracht', 'opdracht__nummer', 'opdracht__titel', 'opdracht__afbraak_einde',
                      'opdracht__status')
            .annotate(n=Count('id'), grootte=Sum('grootte')).order_by('opdracht__afbraak_einde'))


def verwijder(qs):
    """Eén voor één, zodat ook het bestand op de schijf verdwijnt (signaal post_delete)."""
    n = totaal = 0
    for b in qs.iterator():
        totaal += b.grootte
        b.delete()
        n += 1
    return n, totaal


def automatisch_opkuisen(org):
    from instellingen.models import Instellingen
    inst = Instellingen.voor(org)
    if not inst.bestanden_bewaren_maanden:
        return 0, 0
    n, totaal = verwijder(oude_bestanden(org, inst.bestanden_bewaren_maanden))
    if n:
        logger.info('Opkuis %s: %s bestanden (%s MB) verwijderd', org, n, round(totaal / MB))
    return n, totaal


def misschien_opkuisen(request):
    """Vanuit de middleware: één keer per dag per organisatie, op de achtergrond."""
    from instellingen.models import Instellingen
    org = getattr(request, 'organisatie', None)
    if org is None or not settings.OPKUIS_AUTOMATISCH:
        return
    inst = Instellingen.voor(org)
    vandaag = timezone.localdate()
    if not inst.bestanden_bewaren_maanden or inst.laatste_opkuis == vandaag:
        return
    gewonnen = Instellingen.objects.filter(pk=inst.pk).filter(
        Q(laatste_opkuis__isnull=True) | Q(laatste_opkuis__lt=vandaag)).update(laatste_opkuis=vandaag) == 1
    inst.laatste_opkuis = vandaag
    if not gewonnen:
        return

    def werk():
        try:
            automatisch_opkuisen(org)
        except Exception:  # noqa: BLE001
            logger.exception('Opkuis mislukt voor %s', org)
        finally:
            connection.close()

    threading.Thread(target=werk, daemon=True).start()
