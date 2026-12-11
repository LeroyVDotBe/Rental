"""Vraagprijs tegenover de kosten van een opdracht: is er genoeg ingeschat?"""
from decimal import Decimal

NUL = Decimal('0')


def overzicht(opdracht):
    dagen = opdracht.dagen
    offerte = getattr(opdracht, 'offerte', None)
    if opdracht.vraagprijs is not None:
        vraagprijs, bron = opdracht.vraagprijs, 'manueel'
    elif offerte is not None:
        vraagprijs, bron = offerte.totaal_excl, 'offerte'
    else:
        vraagprijs, bron = None, None

    inhuur = verbruik = materiaal_lijst = NUL
    inhuur_zonder_kost = 0
    for r in opdracht.reserveringen.select_related('artikel'):
        a = r.artikel
        if a.is_verbruik:
            verbruik += (a.aankoopprijs or NUL) * r.aantal
            materiaal_lijst += (a.verkoopprijs or NUL) * r.aantal
            continue
        materiaal_lijst += (a.huurprijs_dag or NUL) * r.aantal * dagen
        if r.aantal_extern:
            if r.inhuur_kost is None:
                inhuur_zonder_kost += 1
            else:
                inhuur += r.inhuur_kost

    crew = crew_lijst = NUL
    open_posities = 0
    for t in opdracht.toewijzingen.select_related('medewerker', 'functie'):
        crew += t.kost
        if t.functie:
            crew_lijst += (t.functie.dagprijs or NUL) * t.dagen
        if not t.medewerker_id:
            open_posities += 1

    extra = list(opdracht.extra_kosten.all())
    extra_totaal = sum((k.bedrag for k in extra), NUL)
    kosten = inhuur + crew + verbruik + extra_totaal
    prijslijst = materiaal_lijst + crew_lijst + extra_totaal

    res = {
        'dagen': dagen,
        'vraagprijs': vraagprijs, 'bron': bron, 'offerte': offerte,
        'inhuur': inhuur, 'inhuur_zonder_kost': inhuur_zonder_kost,
        'crew': crew, 'open_posities': open_posities,
        'verbruik': verbruik,
        'extra': extra, 'extra_totaal': extra_totaal,
        'kosten': kosten,
        'prijslijst': prijslijst,
        'marge': None, 'marge_pct': None, 'tov_prijslijst_pct': None,
    }
    if vraagprijs is not None:
        res['marge'] = vraagprijs - kosten
        if vraagprijs:
            res['marge_pct'] = round(res['marge'] / vraagprijs * 100)
        if prijslijst:
            res['tov_prijslijst_pct'] = round((vraagprijs - prijslijst) / prijslijst * 100)
            res['tov_prijslijst_abs'] = abs(res['tov_prijslijst_pct'])
    return res
