from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.utils import timezone

from accounts.rollen import alleen_eigen, mag
from core.mixins import module_vereist
from inventaris.models import Artikel, Categorie, Toestel
from klanten.models import Klant
from magazijn.models import BonRegel, Onderhoud, Ontbrekend, Schademelding, Uitleverbon
from offertes.models import Offerte
from instellingen.models import Instellingen
from planning.beschikbaarheid import controleer_opdracht
from planning.models import CrewToewijzing, Opdracht, Reservering


def _te_laat(org, nu):
    regels = BonRegel.objects.filter(bon__organisatie=org, bon__status__in=['uitgegeven', 'deels_retour'],
                                     bon__verwacht_retour__lt=nu).select_related('bon', 'bon__opdracht',
                                                                                  'bon__opdracht__klant', 'artikel',
                                                                                  'toestel')
    return [r for r in regels if r.buiten > 0]


def _komend(org, nu):
    return list(Opdracht.objects.filter(organisatie=org, status__in=['optie', 'bevestigd', 'lopend'],
                                        afbraak_einde__gte=nu, opbouw_start__lte=nu + timedelta(days=21))
                .select_related('klant').annotate(n_crew=Count('toewijzingen', distinct=True),
                                                  n_open=Count('toewijzingen', filter=Q(
                                                      toewijzingen__medewerker__isnull=True), distinct=True))
                .order_by('opbouw_start')[:12])


def waarschuwingen(org, te_laat=None, komend=None):
    """[(niveau, icoon, tekst, url)]: wat aandacht vraagt. Gebruikt door het dashboard en het dagoverzicht per mail.

    De termijnen zijn instelbaar via Instellingen > Werking.
    """
    nu = timezone.now()
    vandaag = timezone.localdate()
    if te_laat is None:
        te_laat = _te_laat(org, nu)
    if komend is None:
        komend = _komend(org, nu)
    inst = Instellingen.voor(org)
    w = []
    for r in te_laat[:15]:
        w.append(('danger', 'arrow-return-left',
                  f'Te laat terug: {r.buiten:g} × {r.toestel or r.artikel} ({r.bon.opdracht.klant}, verwacht '
                  f'{timezone.localtime(r.bon.verwacht_retour):%d/%m %H:%M})', r.bon.get_absolute_url()))
    for o in Opdracht.objects.filter(organisatie=org, status__in=['optie', 'bevestigd', 'lopend'],
                                     afbraak_einde__gte=nu, opbouw_start__lte=nu + timedelta(days=inst.overboeking_horizon_dagen)):
        for res, vrij in controleer_opdracht(o):
            w.append(('danger', 'exclamation-octagon',
                      f'Overboeking: {o} – {res.aantal_eigen} × {res.artikel} uit eigen voorraad nodig, '
                      f'{vrij} beschikbaar', o.get_absolute_url() + '#materiaal'))
    for o in komend:
        if o.n_open:
            w.append(('warning', 'person-exclamation', f'{o.n_open} open crewpositie(s) voor {o}',
                      o.get_absolute_url() + '#crew'))
        if o.type == 'crew' and o.n_crew == 0 and o.opbouw_start < nu + timedelta(days=inst.crew_bevestiging_dagen):
            w.append(('warning', 'people', f'Nog geen crew ingepland voor {o}', o.get_absolute_url() + '#crew'))
    onbevestigd = CrewToewijzing.objects.filter(opdracht__organisatie=org, bevestigd=False, medewerker__isnull=False,
                                                start__gte=nu, start__lte=nu + timedelta(days=inst.crew_bevestiging_dagen)).count()
    if onbevestigd:
        w.append(('info', 'hourglass-split', f'{onbevestigd} crewinplanning(en) deze week nog niet bevestigd',
                  '/planning/opdrachten/'))
    for a in Artikel.objects.filter(organisatie=org, soort='verbruik', actief=True, min_voorraad__gt=0):
        if a.voorraad < a.min_voorraad:
            w.append(('warning', 'box2', f'Voorraad laag: {a} ({a.voorraad:g} {a.eenheid}, minimum {a.min_voorraad:g})',
                      a.get_absolute_url()))
    keuring = Toestel.objects.filter(organisatie=org, volgende_keuring__lte=vandaag + timedelta(days=inst.keuring_waarschuwing_dagen)).exclude(
        status__in=['afgeschreven', 'verloren'])
    n_vervallen = keuring.filter(volgende_keuring__lt=vandaag).count()
    if n_vervallen:
        w.append(('danger', 'clipboard-x', f'{n_vervallen} toestel(len) met vervallen keuring', '/inventaris/keuringen/'))
    if keuring.count() - n_vervallen:
        w.append(('warning', 'clipboard-check', f'{keuring.count() - n_vervallen} keuring(en) binnen {inst.keuring_waarschuwing_dagen} dagen',
                  '/inventaris/keuringen/'))
    n_schade = Schademelding.objects.filter(organisatie=org, status='open').count()
    if n_schade:
        w.append(('warning', 'tools', f'{n_schade} open schademelding(en)', '/magazijn/schade/'))
    n_weg = Ontbrekend.objects.filter(organisatie=org, status='open').count()
    if n_weg:
        w.append(('danger', 'question-octagon', f'{n_weg} registratie(s) van ontbrekend materiaal', '/magazijn/ontbrekend/'))
    n_onderhoud = Onderhoud.objects.filter(organisatie=org, status='gepland', gepland_op__lt=vandaag).count()
    if n_onderhoud:
        w.append(('warning', 'wrench', f'{n_onderhoud} gepland onderhoud over datum', '/magazijn/onderhoud/'))
    verlopen = Offerte.objects.filter(organisatie=org, status='verzonden', geldig_tot__lt=vandaag).count()
    if verlopen:
        w.append(('info', 'file-earmark-x', f'{verlopen} verzonden offerte(s) verlopen', '/offertes/?status=verzonden'))
    te_factureren = Opdracht.objects.filter(organisatie=org, status='afgerond', facturatie='te_factureren').count()
    if te_factureren:
        w.append(('info', 'receipt', f'{te_factureren} afgeronde opdracht(en) nog te factureren in Octopus',
                  '/planning/opdrachten/?periode=alle&status=afgerond&facturatie=te_factureren'))
    n_inhuur = Reservering.objects.filter(
        opdracht__organisatie=org, opdracht__status__in=['optie', 'bevestigd', 'lopend'], aantal_extern__gt=0,
        inhuur_status__in=['te_regelen', 'aangevraagd']).count()
    if n_inhuur:
        w.append(('warning', 'truck', f'{n_inhuur} artikel(en) nog extern in te huren', '/planning/inhuur/'))
    concepten = Uitleverbon.objects.filter(organisatie=org, status='concept',
                                           datum_uit__lt=nu + timedelta(days=1)).count()
    if concepten:
        w.append(('info', 'clipboard', f'{concepten} uitleverbon(nen) klaar te zetten (concept)',
                  '/magazijn/bonnen/?status=concept'))
    return w


@login_required
def start(request):
    if request.organisatie is None:
        return render(request, 'core/geen_organisatie.html')
    if alleen_eigen(request.rol):
        return redirect('planning:mijn')
    return dashboard(request)


@module_vereist('dashboard')
def dashboard(request):
    org = request.organisatie
    nu = timezone.now()
    vandaag = timezone.localdate()

    # --- materiaaloverzicht per categorie
    categorieen = []
    for c in Categorie.objects.filter(organisatie=org):
        artikelen = list(c.artikelen.filter(actief=True))
        stuks = sum(int(a.totaal_in_bezit()) for a in artikelen if not a.is_verbruik)
        categorieen.append({'c': c, 'artikelen': len(artikelen), 'stuks': stuks})
    toestel_status = dict(Toestel.objects.filter(organisatie=org).values_list('status').annotate(n=Count('id')))

    # --- materiaal buiten
    open_regels = BonRegel.objects.filter(bon__organisatie=org, bon__status__in=['uitgegeven', 'deels_retour']) \
        .select_related('bon', 'bon__opdracht', 'bon__opdracht__klant', 'artikel', 'toestel')
    buiten_per_opdracht = {}
    te_laat = []
    for r in open_regels:
        if r.buiten <= 0:
            continue
        g = buiten_per_opdracht.setdefault(r.bon.opdracht_id, {'opdracht': r.bon.opdracht, 'stuks': 0,
                                                               'retour': r.bon.verwacht_retour})
        g['stuks'] += r.buiten
        g['retour'] = min(g['retour'], r.bon.verwacht_retour)
        if r.bon.verwacht_retour < nu:
            te_laat.append(r)
    buiten = sorted(buiten_per_opdracht.values(), key=lambda g: g['retour'])
    stuks_buiten = sum(g['stuks'] for g in buiten)

    # --- komende opdrachten
    komend = list(Opdracht.objects.filter(organisatie=org, status__in=['optie', 'bevestigd', 'lopend'],
                                          afbraak_einde__gte=nu, opbouw_start__lte=nu + timedelta(days=21))
                  .select_related('klant').annotate(n_crew=Count('toewijzingen', distinct=True),
                                                    n_open=Count('toewijzingen', filter=Q(
                                                        toewijzingen__medewerker__isnull=True), distinct=True))
                  .order_by('opbouw_start')[:12])

    # --- openstaande offertes
    offertes = list(Offerte.objects.filter(organisatie=org, status__in=['concept', 'verzonden'])
                    .select_related('klant').prefetch_related('regels').order_by('geldig_tot')[:10])
    offertes_waarde = sum((o.totaal_excl for o in Offerte.objects.filter(
        organisatie=org, status__in=['concept', 'verzonden']).prefetch_related('regels')), 0)

    w = waarschuwingen(org, te_laat, komend)

    toon_waarde = mag(request.rol, 'prijzen')
    waarde = 0
    if toon_waarde:
        for a in Artikel.objects.filter(organisatie=org, actief=True).prefetch_related('toestellen'):
            waarde += a.aankoopwaarde()

    ctx = {
        'categorieen': categorieen,
        'toestel_status': toestel_status,
        'n_artikelen': Artikel.objects.filter(organisatie=org, actief=True).count(),
        'n_toestellen': Toestel.objects.filter(organisatie=org).exclude(status__in=['afgeschreven', 'verloren']).count(),
        'buiten': buiten[:10],
        'stuks_buiten': stuks_buiten,
        'n_te_laat': len(te_laat),
        'komend': komend,
        'offertes': offertes,
        'offertes_waarde': offertes_waarde,
        'waarschuwingen': w,
        'n_klanten': Klant.objects.filter(organisatie=org, actief=True).count(),
        'toon_waarde': toon_waarde,
        'waarde': waarde,
        'nu': nu,
        'toon_offertes': mag(request.rol, 'offertes'),
    }
    return render(request, 'core/dashboard.html', ctx)


@login_required
def zoeken(request):
    q = request.GET.get('q', '').strip()
    org = request.organisatie
    res = {}
    if q and org:
        from inventaris.models import zoek_code
        artikel, toestel = zoek_code(org, q)
        if toestel:
            return redirect(toestel)
        if mag(request.rol, 'inventaris'):
            res['Materiaal'] = [(str(a), a.get_absolute_url(), a.categorie.naam) for a in Artikel.objects.filter(
                organisatie=org).filter(Q(naam__icontains=q) | Q(merk__icontains=q) | Q(code__iexact=q))
                .select_related('categorie')[:15]]
        if mag(request.rol, 'klanten'):
            res['Klanten'] = [(str(k), k.get_absolute_url(), k.gemeente) for k in Klant.objects.filter(
                organisatie=org).filter(Q(naam__icontains=q) | Q(contactpersonen__naam__icontains=q)).distinct()[:15]]
        if mag(request.rol, 'planning') and not alleen_eigen(request.rol):
            res['Opdrachten'] = [(str(o), o.get_absolute_url(), str(o.klant)) for o in Opdracht.objects.filter(
                organisatie=org).filter(Q(titel__icontains=q) | Q(nummer__icontains=q) | Q(klant__naam__icontains=q))
                .select_related('klant')[:15]]
        if mag(request.rol, 'offertes'):
            res['Offertes'] = [(str(o), o.get_absolute_url(), str(o.klant)) for o in Offerte.objects.filter(
                organisatie=org).filter(Q(titel__icontains=q) | Q(nummer__icontains=q) | Q(klant__naam__icontains=q))
                .select_related('klant')[:15]]
        if mag(request.rol, 'uitleverbonnen'):
            res['Uitleverbonnen'] = [(str(b), b.get_absolute_url(), str(b.opdracht)) for b in Uitleverbon.objects.filter(
                organisatie=org, nummer__icontains=q).select_related('opdracht')[:15]]
    return render(request, 'core/zoeken.html', {'q': q, 'res': res})


def gezond(request):
    """Healthcheck voor Docker: controleert ook of de database bereikbaar is."""
    from django.db import connection
    from django.http import HttpResponse
    with connection.cursor() as c:
        c.execute('SELECT 1')
    return HttpResponse('ok', content_type='text/plain')
