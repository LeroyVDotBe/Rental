"""Kisten (flightcases, kabelkisten): wat bezet is, of een kist compleet is en welke kisten voorgesteld worden."""
from django.db.models import Q

from .models import Kist, Toestel


def _open_regels(organisatie):
    from magazijn.models import BonRegel
    return BonRegel.objects.filter(bon__organisatie=organisatie).filter(
        Q(bon__status='concept') | Q(bon__status__in=['uitgegeven', 'deels_retour'])
    ).select_related('bon', 'artikel')


def bezet(organisatie, behalve_bon=None):
    """(kist-ids, toestel-ids) die op een conceptbon staan of nog buiten zijn."""
    kisten, toestellen = set(), set()
    for r in _open_regels(organisatie).filter(Q(kist__isnull=False) | Q(toestel__isnull=False)):
        if behalve_bon is not None and r.bon_id == behalve_bon.pk:
            continue
        if r.bon.status == 'concept' or r.buiten > 0:
            if r.kist_id:
                kisten.add(r.kist_id)
            if r.toestel_id:
                toestellen.add(r.toestel_id)
    return kisten, toestellen


def bruikbare_inhoud(kist, bezette_toestellen):
    """{artikel: aantal} dat nu effectief mee kan, en een lijst met wat ontbreekt of niet inzetbaar is."""
    inhoud, problemen = {}, []
    for i in kist.inhoud.all():
        if i.toestel_id:
            t = i.toestel
            if t.status != Toestel.Status.BESCHIKBAAR:
                problemen.append(f'{t} is {t.get_status_display().lower()}')
                continue
            if t.pk in bezette_toestellen:
                problemen.append(f'{t} staat al op een andere bon')
                continue
            inhoud[i.artikel] = inhoud.get(i.artikel, 0) + 1
        else:
            inhoud[i.artikel] = inhoud.get(i.artikel, 0) + i.aantal
    return inhoud, problemen


def _kisten(organisatie):
    return Kist.objects.filter(organisatie=organisatie, actief=True).prefetch_related(
        'inhoud', 'inhoud__artikel', 'inhoud__toestel', 'inhoud__toestel__artikel')


def voorstel(organisatie, nodig, behalve_bon=None):
    """Kiest kisten die samen (een deel van) het benodigde materiaal dekken, zonder er meer dan nodig mee te geven.

    ``nodig`` is {artikel: aantal}. Geeft ([(kist, {artikel: aantal}, problemen)], rest) terug.
    Grote kisten eerst: 12 moving heads met kisten van 4 worden 3 kisten.
    """
    rest = {a: n for a, n in nodig.items() if n > 0}
    if not rest:
        return [], rest
    bezette_kisten, bezette_toestellen = bezet(organisatie, behalve_bon)
    kandidaten = []
    for k in _kisten(organisatie):
        if k.pk in bezette_kisten:
            continue
        inhoud, problemen = bruikbare_inhoud(k, bezette_toestellen)
        if inhoud and all(a in rest for a in inhoud):
            kandidaten.append((k, inhoud, problemen))
    kandidaten.sort(key=lambda x: (bool(x[2]), -sum(x[1].values()), x[0].naam))  # complete en grote kisten eerst
    gekozen = []
    for k, inhoud, problemen in kandidaten:
        if all(n <= rest.get(a, 0) for a, n in inhoud.items()):
            gekozen.append((k, inhoud, problemen))
            for a, n in inhoud.items():
                rest[a] -= n
    return gekozen, {a: n for a, n in rest.items() if n > 0}


def kisten_hint(organisatie, nodig):
    """Voor de planning: per artikel hoeveel kisten het ongeveer wordt (los van wat er nu vrij is)."""
    rest = {a: n for a, n in nodig.items() if n > 0}
    kandidaten = []
    for k in _kisten(organisatie):
        inhoud = k.inhoud_per_artikel()
        if inhoud and all(a in rest for a in inhoud):
            kandidaten.append((k, inhoud))
    kandidaten.sort(key=lambda x: (-sum(x[1].values()), x[0].naam))
    per_artikel = {}
    for k, inhoud in kandidaten:
        if all(n <= rest.get(a, 0) for a, n in inhoud.items()):
            for a, n in inhoud.items():
                rest[a] -= n
                per_artikel.setdefault(a.pk, []).append(k)
    return per_artikel
