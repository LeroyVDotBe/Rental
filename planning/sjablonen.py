"""Projectsjablonen toepassen op een opdracht, of een opdracht als sjabloon bewaren."""
from .models import CrewToewijzing, Reservering, Sjabloon, SjabloonCrew, SjabloonMateriaal


def pas_toe(opdracht, sjabloon):
    """Zet het materiaal (bij bestaande reserveringen opgeteld) en open crewposities op de opdracht.

    Geeft (stuks materiaal, crewposities) terug.
    """
    stuks = 0
    for m in sjabloon.materiaal.select_related('artikel'):
        r = opdracht.reserveringen.filter(artikel=m.artikel).first()
        if r:
            r.aantal += m.aantal
            r.save(update_fields=['aantal'])
        else:
            Reservering.objects.create(opdracht=opdracht, artikel=m.artikel, aantal=m.aantal)
        stuks += m.aantal
    posities = 0
    for c in sjabloon.crew.select_related('functie'):
        for _ in range(c.aantal):
            CrewToewijzing.objects.create(opdracht=opdracht, functie=c.functie, start=opdracht.opbouw_start,
                                          einde=opdracht.afbraak_einde, opmerking=f'Uit sjabloon "{sjabloon}"')
            posities += 1
    return stuks, posities


def van_opdracht(opdracht, naam, omschrijving=''):
    """Nieuw sjabloon met het materiaal en de crewfuncties van een opdracht."""
    s = Sjabloon.objects.create(organisatie=opdracht.organisatie, naam=naam, omschrijving=omschrijving)
    for r in opdracht.reserveringen.all():
        m, nieuw = SjabloonMateriaal.objects.get_or_create(sjabloon=s, artikel_id=r.artikel_id,
                                                           defaults={'aantal': r.aantal})
        if not nieuw:
            m.aantal += r.aantal
            m.save(update_fields=['aantal'])
    for t in opdracht.toewijzingen.exclude(functie__isnull=True):
        c, nieuw = SjabloonCrew.objects.get_or_create(sjabloon=s, functie_id=t.functie_id, defaults={'aantal': 1})
        if not nieuw:
            c.aantal += 1
            c.save(update_fields=['aantal'])
    return s
