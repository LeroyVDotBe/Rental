"""Beschikbaarheidsberekening voor materiaal (voorkomt dubbele boekingen).

Het aantal dat nodig is in een periode is het *maximum gelijktijdig*
gereserveerde aantal (sweep-line), niet de som van alle reservaties: twee
opdrachten na elkaar in dezelfde week kunnen hetzelfde materiaal gebruiken.
Materiaal dat te laat terug is van een vorige opdracht telt ook mee.
Extern ingehuurd materiaal (Reservering.aantal_extern) telt niet mee: enkel
het eigen deel van een reservering neemt eigen materiaal in beslag.
"""
from .models import ACTIEVE_STATUSSEN, Reservering


def piek_gereserveerd(artikel, start, einde, exclude_opdracht=None):
    qs = Reservering.objects.filter(
        artikel=artikel,
        opdracht__status__in=ACTIEVE_STATUSSEN,
        opdracht__opbouw_start__lt=einde,
        opdracht__afbraak_einde__gt=start,
    ).select_related('opdracht')
    if exclude_opdracht is not None and exclude_opdracht.pk:
        qs = qs.exclude(opdracht=exclude_opdracht)
    gebeurtenissen = []
    for r in qs:
        s = max(r.opdracht.opbouw_start, start)
        e = min(r.opdracht.afbraak_einde, einde)
        gebeurtenissen.append((s, 1, r.aantal_eigen))
        gebeurtenissen.append((e, 0, -r.aantal_eigen))  # 0 = einde eerst verwerken bij gelijk tijdstip
    gebeurtenissen.sort(key=lambda g: (g[0], g[1]))
    huidig = piek = 0
    for _, _, delta in gebeurtenissen:
        huidig += delta
        piek = max(piek, huidig)
    return piek


def te_laat_buiten(artikel, start, exclude_opdracht=None):
    """Materiaal dat nu al te laat is (retourdatum verstreken) en nog buiten staat.

    Zolang het niet terug is, kan het voor geen enkele latere periode ingepland worden.
    Opdrachten die nog met de gevraagde periode overlappen tellen al mee via hun reservering.
    """
    from django.utils import timezone

    from magazijn.models import BonRegel

    qs = BonRegel.objects.filter(
        artikel=artikel,
        bon__status__in=['uitgegeven', 'deels_retour'],
        bon__verwacht_retour__lt=timezone.now(),
        bon__opdracht__afbraak_einde__lte=start,
        extern=False,
    )
    if exclude_opdracht is not None and exclude_opdracht.pk:
        qs = qs.exclude(bon__opdracht=exclude_opdracht)
    return int(sum(r.buiten for r in qs))


def beschikbaar(artikel, start, einde, exclude_opdracht=None):
    if artikel.is_verbruik:
        return int(artikel.voorraad)
    return (artikel.inzetbaar_aantal()
            - piek_gereserveerd(artikel, start, einde, exclude_opdracht)
            - te_laat_buiten(artikel, start, exclude_opdracht))


def controleer_opdracht(opdracht):
    """Geeft een lijst (reservering, beschikbaar eigen materiaal) terug voor elke overboeking van een opdracht."""
    tekorten = []
    if not opdracht.is_actief:
        return tekorten
    for r in opdracht.reserveringen.select_related('artikel'):
        if r.artikel.is_verbruik:
            if r.aantal > r.artikel.voorraad:
                tekorten.append((r, int(r.artikel.voorraad)))
            continue
        if not r.aantal_eigen:
            continue
        vrij = beschikbaar(r.artikel, opdracht.opbouw_start, opdracht.afbraak_einde, exclude_opdracht=opdracht)
        if r.aantal_eigen > vrij:
            tekorten.append((r, max(vrij, 0)))
    return tekorten
