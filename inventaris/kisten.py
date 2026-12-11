"""Kisten (flightcases, kabelkisten): welke kisten bezet zijn en welke voorgesteld worden.

Een kist legt enkel aantallen vast ("4 × Moving head"). Welke toestellen meegaan, blijkt uit wat er
gescand wordt; in welke kist een toestel zit, maakt niet uit.
"""
from django.db.models import Q

from .models import Kist


def bezet(organisatie, behalve_bon=None):
    """Ids van kisten die op een conceptbon staan of nog buiten zijn."""
    from magazijn.models import BonKist
    qs = BonKist.objects.filter(bon__organisatie=organisatie).filter(
        Q(bon__status='concept') | Q(bon__status__in=['uitgegeven', 'deels_retour'], terug_op__isnull=True))
    if behalve_bon is not None:
        qs = qs.exclude(bon=behalve_bon)
    return set(qs.values_list('kist_id', flat=True))


def _kisten(organisatie):
    return Kist.objects.filter(organisatie=organisatie, actief=True).prefetch_related('inhoud', 'inhoud__artikel')


def _kies(kandidaten, rest):
    """Grote kisten eerst, en nooit meer meegeven dan nodig."""
    kandidaten.sort(key=lambda x: (-sum(x[1].values()), x[0].naam))
    gekozen = []
    for k, inhoud in kandidaten:
        if all(n <= rest.get(a, 0) for a, n in inhoud.items()):
            gekozen.append((k, inhoud))
            for a, n in inhoud.items():
                rest[a] -= n
    return gekozen, rest


def voorstel(organisatie, nodig, behalve_bon=None):
    """Kiest vrije kisten die samen (een deel van) het benodigde materiaal dekken.

    ``nodig`` is {artikel: aantal}. Geeft ([(kist, {artikel: aantal})], rest) terug.
    12 moving heads met kisten van 4 worden 3 kisten.
    """
    rest = {a: n for a, n in nodig.items() if n > 0}
    if not rest:
        return [], rest
    bezette = bezet(organisatie, behalve_bon)
    kandidaten = []
    for k in _kisten(organisatie):
        inhoud = k.inhoud_per_artikel()
        if k.pk not in bezette and inhoud and all(a in rest for a in inhoud):
            kandidaten.append((k, inhoud))
    gekozen, rest = _kies(kandidaten, rest)
    return gekozen, {a: n for a, n in rest.items() if n > 0}


def kisten_hint(organisatie, nodig):
    """Voor de planning: per artikel welke kisten het ongeveer worden (los van wat er nu vrij is)."""
    rest = {a: n for a, n in nodig.items() if n > 0}
    kandidaten = [(k, inh) for k in _kisten(organisatie)
                  if (inh := k.inhoud_per_artikel()) and all(a in rest for a in inh)]
    gekozen, _ = _kies(kandidaten, rest)
    per_artikel = {}
    for k, inhoud in gekozen:
        for a in inhoud:
            per_artikel.setdefault(a.pk, []).append(k)
    return per_artikel
