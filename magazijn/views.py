import re
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.db.models import F, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.mixins import OrgCreateView, OrgListView, OrgUpdateView, module_vereist
from core.utils import pdf_response, veilige_volgende, volgend_nummer
from inventaris.models import Artikel, Kist, Toestel, Voorraadmutatie, zoek_code, zoek_kist
from instellingen.models import Instellingen
from planning.models import Opdracht

from .forms import BonForm, OnderhoudForm, OntbrekendForm, RegelToevoegenForm, SchadeForm
from .models import BonKist, BonRegel, Onderhoud, Ontbrekend, Retourbeweging, Schademelding, Uitleverbon


# ---------------------------------------------------------------- overzicht

@module_vereist('magazijn')
def overzicht(request):
    org = request.organisatie
    nu = timezone.now()
    regels = BonRegel.objects.filter(bon__organisatie=org, bon__status__in=['uitgegeven', 'deels_retour']).select_related(
        'bon', 'bon__opdracht', 'bon__opdracht__klant', 'artikel', 'toestel')
    per_opdracht = {}
    for r in regels:
        if r.buiten <= 0:
            continue
        g = per_opdracht.setdefault(r.bon.opdracht_id, {'opdracht': r.bon.opdracht, 'regels': [], 'te_laat': False,
                                                        'stuks': 0})
        g['regels'].append(r)
        g['stuks'] += r.buiten
        if r.bon.verwacht_retour < nu:
            g['te_laat'] = True
    groepen = sorted(per_opdracht.values(), key=lambda g: (not g['te_laat'], g['opdracht'].afbraak_einde))
    vandaag = timezone.localdate()
    inst = Instellingen.voor(org)
    try:
        dagen = max(1, min(int(request.GET.get('dagen', inst.uitlever_dagen)), 365))
    except ValueError:
        dagen = inst.uitlever_dagen
    uit_te_leveren = []
    for o in Opdracht.objects.filter(organisatie=org, status__in=['optie', 'bevestigd', 'lopend'],
                                     afbraak_einde__gte=nu, opbouw_start__date__lte=vandaag + timedelta(days=dagen)
                                     ).select_related('klant').prefetch_related('uitleverbonnen').order_by('opbouw_start'):
        status = o.materiaal_status()
        rijen = [x for x in status if x['nog_te_leveren'] > 0]
        if not rijen:
            continue
        gereserveerd = sum(x['gereserveerd'] for x in status)
        uitgeleverd = sum(min(x['uitgeleverd'], x['gereserveerd']) for x in status)
        uit_te_leveren.append({
            'opdracht': o, 'rijen': rijen, 'stuks': sum(x['nog_te_leveren'] for x in rijen),
            'procent': int(100 * uitgeleverd / gereserveerd) if gereserveerd else 0,
            'concepten': [b for b in o.uitleverbonnen.all() if b.status == 'concept'],
            'dringend': o.opbouw_start < nu + timedelta(days=2),
        })
    ctx = {
        'groepen': groepen,
        'uit_te_leveren': uit_te_leveren,
        'dagen': dagen,
        'dag_keuzes': sorted({2, 7, 14, 30, inst.uitlever_dagen}),
        'vertrek_dagen': inst.vertrek_dagen,
        'tab': request.GET.get('tab', 'uit' if uit_te_leveren else 'buiten'),
        'vandaag_uit': Opdracht.objects.filter(organisatie=org, status__in=['optie', 'bevestigd', 'lopend'],
                                               opbouw_start__date__lte=vandaag + timedelta(days=inst.vertrek_dagen),
                                               opbouw_start__date__gte=vandaag).select_related('klant'),
        'vandaag_terug': Opdracht.objects.filter(organisatie=org, afbraak_einde__date__lte=vandaag + timedelta(days=2),
                                                 afbraak_einde__date__gte=vandaag - timedelta(days=1),
                                                 uitleverbonnen__status__in=['uitgegeven', 'deels_retour']).distinct(),
        'n_schade': Schademelding.objects.filter(organisatie=org, status__in=['open', 'in_herstel']).count(),
        'n_ontbrekend': Ontbrekend.objects.filter(organisatie=org, status='open').count(),
        'n_onderhoud': Onderhoud.objects.filter(organisatie=org).exclude(status='uitgevoerd').count(),
        'concepten': Uitleverbon.objects.filter(organisatie=org, status='concept').select_related('opdracht'),
    }
    return render(request, 'magazijn/overzicht.html', ctx)


# ---------------------------------------------------------------- uitleverbonnen

class BonLijst(OrgListView):
    module = 'uitleverbonnen'
    model = Uitleverbon
    template_name = 'magazijn/bon_lijst.html'
    search_fields = ('nummer', 'opdracht__titel', 'opdracht__nummer', 'opdracht__klant__naam', 'ontvanger_naam')

    def get_queryset(self):
        qs = super().get_queryset().select_related('opdracht', 'opdracht__klant').prefetch_related('regels')
        s = self.request.GET.get('status', 'open')
        if s == 'open':
            qs = qs.filter(status__in=['concept', 'uitgegeven', 'deels_retour'])
        elif s:
            qs = qs.filter(status=s)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Uitleverbon.Status.choices
        ctx['status'] = self.request.GET.get('status', 'open')
        ctx['nu'] = timezone.now()
        return ctx


def _nog_te_leveren(opdracht):
    """Per gereserveerd artikel: hoeveel er nog niet op een bon staat, apart voor eigen en extern materiaal."""
    op_bon = {}
    for r in BonRegel.objects.filter(bon__opdracht=opdracht):
        k = (r.artikel_id, r.extern)
        op_bon[k] = op_bon.get(k, 0) + r.aantal
    rijen = []
    for res in opdracht.reserveringen.select_related('artikel'):
        eigen_al = op_bon.get((res.artikel_id, False), 0)
        extern_al = op_bon.get((res.artikel_id, True), 0)
        rest_eigen = max(res.aantal_eigen - eigen_al, 0)
        rest_extern = max(res.aantal_extern - extern_al, 0)
        rijen.append({'artikel': res.artikel, 'gereserveerd': res.aantal, 'extern': res.aantal_extern,
                      'op_bon': eigen_al + extern_al, 'rest_eigen': rest_eigen, 'rest_extern': rest_extern,
                      'rest': rest_eigen + rest_extern})
    return rijen


@module_vereist('uitleverbonnen', schrijven=True)
def bon_nieuw(request, opdracht_pk):
    o = get_object_or_404(Opdracht, pk=opdracht_pk, organisatie=request.organisatie)
    initial = {
        'datum_uit': timezone.localtime(max(timezone.now(), o.opbouw_start) if o.opbouw_start > timezone.now()
                                        else timezone.now()),
        'verwacht_retour': timezone.localtime(o.afbraak_einde),
        'locatie': ', '.join(x for x in [o.locatie_naam, o.locatie_adres] if x) or (
            'Ophaling in magazijn' if o.type == 'verhuur' else ''),
        'omschrijving': f'Levering {o.uitleverbonnen.count() + 1}',
    }
    form = BonForm(request.POST or None, organisatie=request.organisatie, initial=initial, nieuw=True)
    if request.method == 'POST' and form.is_valid():
        with transaction.atomic():
            bon = form.save(commit=False)
            bon.organisatie = request.organisatie
            bon.opdracht = o
            bon.nummer = volgend_nummer(Uitleverbon, request.organisatie, request.organisatie.prefix_bon)
            bon.save()
            if form.cleaned_data.get('vul_aan'):
                for rij in _nog_te_leveren(o):
                    if rij['rest_eigen'] > 0 and not rij['artikel'].is_serie:
                        BonRegel.objects.create(bon=bon, artikel=rij['artikel'], aantal=rij['rest_eigen'])
                    if rij['rest_extern'] > 0:
                        BonRegel.objects.create(bon=bon, artikel=rij['artikel'], aantal=rij['rest_extern'],
                                                extern=True)
        messages.success(request, f'Uitleverbon {bon.nummer} aangemaakt.')
        return redirect(bon)
    return render(request, 'core/form.html', {'form': form, 'titel': f'Nieuwe uitleverbon – {o}',
                                              'annuleer_url': o.get_absolute_url()})


@module_vereist('uitleverbonnen')
def bon_detail(request, pk):
    bon = get_object_or_404(Uitleverbon.objects.select_related('opdracht', 'opdracht__klant', 'uitgegeven_door'),
                            pk=pk, organisatie=request.organisatie)
    regels = list(bon.regels.select_related('artikel', 'artikel__categorie', 'toestel', 'kist'))
    # picklijst: per artikel van de opdracht wat nodig is, wat al weg is en wat op deze bon staat
    deze = {}
    for r in regels:
        x = deze.setdefault(r.artikel_id, {'aantal': 0, 'geladen': 0})
        x['aantal'] += r.aantal
        x['geladen'] += min(r.aantal_geladen, r.aantal)
    picklijst = []
    for x in bon.opdracht.materiaal_status():
        d = deze.get(x['artikel'].pk, {'aantal': 0, 'geladen': 0})
        al_weg = x['uitgeleverd'] - (d['aantal'] if bon.status != 'concept' else 0)
        picklijst.append({**x, 'deze': d['aantal'], 'deze_geladen': d['geladen'], 'al_weg': al_weg,
                          'rest': max(x['gereserveerd'] - x['uitgeleverd'] - x['concept'], 0)})
    te_laden = sum(r.aantal for r in regels)
    geladen = sum(min(r.aantal_geladen, r.aantal) for r in regels)
    ctx = {
        'bon': bon,
        'regels': regels,
        'groepen': Instellingen.voor(request.organisatie).groepeer_bon(regels),
        'picklijst': picklijst,
        'te_laden': te_laden,
        'geladen': geladen,
        'alles_geladen': bool(regels) and all(r.geladen for r in regels),
        'niets_geladen': not any(r.aantal_geladen for r in regels),
        'form': RegelToevoegenForm(organisatie=request.organisatie),
        **_kisten_context(bon, regels),
        'totaal_buiten': sum(r.buiten for r in regels),
        'retouren': Retourbeweging.objects.filter(regel__bon=bon).select_related('regel', 'regel__artikel',
                                                                                 'regel__toestel', 'gebruiker'),
    }
    return render(request, 'magazijn/bon_detail.html', ctx)


def _kisten_context(bon, regels):
    stuks = {}
    for r in regels:
        if r.kist_id:
            stuks[r.kist_id] = stuks.get(r.kist_id, 0) + r.aantal
    op_bon = list(bon.kisten.select_related('kist').prefetch_related('kist__inhoud', 'kist__inhoud__artikel'))
    for bk in op_bon:
        bk.stuks = stuks.get(bk.kist_id, 0)
    ctx = {'kisten_op_bon': op_bon, 'kist_verwachting': _kist_verwachting(bon) if op_bon else [],
           'kist_voorstel': [], 'kisten_vrij': []}
    if bon.status == Uitleverbon.Status.CONCEPT and Kist.objects.filter(organisatie=bon.organisatie,
                                                                         actief=True).exists():
        from inventaris.kisten import bezet, voorstel
        gekozen, _ = voorstel(bon.organisatie, _te_leveren_voor_kisten(bon), behalve_bon=bon)
        ctx['kist_voorstel'] = [{'kist': k, 'inhoud': ', '.join(f'{n:g} × {a}' for a, n in inh.items())}
                                for k, inh in gekozen]
        ctx['kisten_vrij'] = Kist.objects.filter(organisatie=bon.organisatie, actief=True) \
            .exclude(pk__in=bezet(bon.organisatie)).order_by('naam')
    return ctx


@module_vereist('uitleverbonnen', schrijven=True)
def bon_wijzig(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    form = BonForm(request.POST or None, instance=bon, organisatie=request.organisatie)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Uitleverbon opgeslagen.')
        return redirect(bon)
    return render(request, 'core/form.html', {'form': form, 'titel': f'Uitleverbon {bon} wijzigen',
                                              'annuleer_url': bon.get_absolute_url()})


@module_vereist('uitleverbonnen', schrijven=True)
def bon_verwijder(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    if bon.status != Uitleverbon.Status.CONCEPT:
        messages.error(request, 'Enkel conceptbonnen kunnen verwijderd worden.')
        return redirect(bon)
    if request.method == 'POST':
        o = bon.opdracht
        bon.delete()
        messages.success(request, 'Uitleverbon verwijderd.')
        return redirect(o)
    return render(request, 'core/confirm_delete.html', {'object': bon})


def _toestel_bezet(toestel, behalve_bon=None):
    qs = BonRegel.objects.filter(toestel=toestel).filter(
        Q(bon__status='concept') | Q(bon__status__in=['uitgegeven', 'deels_retour']))
    if behalve_bon is not None:
        qs = qs.exclude(bon=behalve_bon)
    return any(r.bon.status == 'concept' or r.buiten > 0 for r in qs.select_related('bon', 'artikel'))


def _voeg_toe(request, bon, artikel, toestel=None, aantal=Decimal('1'), extern=False, geladen=False, log=None):
    """Voegt materiaal toe aan een conceptbon. Geeft True terug bij succes.

    geladen=True wanneer het materiaal gescand werd: dan is het effectief geladen. Staat het al op de bon
    (bv. automatisch aangevuld uit de reservering), dan wordt het enkel aangevinkt.
    Met ``log`` (een lijst) komen de meldingen als (niveau, tekst) in die lijst in plaats van op het scherm.
    """
    def meld(niveau, tekst):
        if log is None:
            getattr(messages, niveau)(request, tekst)
        else:
            log.append((niveau, tekst))

    if bon.status != Uitleverbon.Status.CONCEPT:
        meld('error', 'Materiaal toevoegen kan enkel bij een conceptbon. Maak een nieuwe bon voor extra '
                                'materiaal.')
        return False
    if extern:
        toestel = None
        if artikel.is_verbruik:
            meld('error', 'Verbruiksmateriaal kan niet als extern ingehuurd toegevoegd worden.')
            return False
    elif artikel.is_serie and toestel is None:
        meld('error', f'{artikel} heeft serienummers: scan of kies het specifieke toestel '
                                f'(of vink "extern ingehuurd" aan).')
        return False
    if toestel is not None:
        if toestel.artikel_id != artikel.pk:
            meld('error', 'Toestel hoort niet bij dit artikel.')
            return False
        bestaand = bon.regels.filter(toestel=toestel).first()
        if bestaand:
            if geladen and not bestaand.geladen:
                bestaand.aantal_geladen = bestaand.aantal
                bestaand.save(update_fields=['aantal_geladen'])
                meld('success', f'Geladen: {toestel}.')
                return True
            extra = ' en is al geladen' if bestaand.geladen else ''
            meld('warning', f'{toestel} staat al op deze bon{extra}.')
            return False
        if toestel.status != Toestel.Status.BESCHIKBAAR:
            meld('error', f'{toestel} is niet beschikbaar (status: {toestel.get_status_display()}).')
            return False
        if _toestel_bezet(toestel, bon):
            meld('error', f'{toestel} staat al op een andere open uitleverbon.')
            return False
        if toestel.keuring_vervallen and Instellingen.voor(bon.organisatie).keuring_vervallen == 'blokkeren':
            meld('error', f'{toestel} kan niet mee: keuring vervallen sinds '
                                    f'{toestel.volgende_keuring:%d/%m/%Y}. Laat het eerst keuren.')
            return False
        if toestel.keuring_vervallen:
            meld('warning', f'Let op: keuring van {toestel} is vervallen sinds {toestel.volgende_keuring:%d/%m/%Y}.')
        BonRegel.objects.create(bon=bon, artikel=artikel, toestel=toestel, aantal=1, aantal_geladen=1 if geladen else 0)
        meld('success', f'{"Geladen" if geladen else "Toegevoegd"}: {toestel}.')
        return True
    if artikel.is_verbruik and aantal > artikel.voorraad:
        meld('warning', f'Let op: slechts {artikel.voorraad:g} {artikel.eenheid} van {artikel} in voorraad.')
    regel = bon.regels.filter(artikel=artikel, toestel__isnull=True, extern=extern, kist__isnull=True).first()
    if regel and geladen:
        regel.aantal_geladen += aantal
        if regel.aantal_geladen > regel.aantal:
            regel.aantal = regel.aantal_geladen
        regel.save()
    elif regel:
        regel.aantal += aantal
        regel.save()
    else:
        regel = BonRegel.objects.create(bon=bon, artikel=artikel, aantal=aantal, extern=extern,
                                        aantal_geladen=aantal if geladen else 0)
    gereserveerd = sum(r.aantal for r in bon.opdracht.reserveringen.filter(artikel=artikel))
    op_bonnen = sum(r.aantal for r in BonRegel.objects.filter(bon__opdracht=bon.opdracht, artikel=artikel))
    if op_bonnen > gereserveerd:
        meld('warning', f'Er gaat meer {artikel} mee ({op_bonnen:g}) dan gereserveerd ({gereserveerd}).')
    if geladen:
        eenheid = f' {artikel.eenheid}' if artikel.is_verbruik else ''
        meld('success', f'Geladen: {aantal:g} × {artikel} ({regel.aantal_geladen:g} van '
                                  f'{regel.aantal:g}{eenheid}).')
    else:
        meld('success', f'Toegevoegd: {aantal:g} × {artikel}{" (extern ingehuurd)" if extern else ""}.')
    return True


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def regel_toevoegen(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    form = RegelToevoegenForm(request.POST, organisatie=request.organisatie)
    if form.is_valid():
        d = form.cleaned_data
        _voeg_toe(request, bon, d['artikel'], d['toestel'], d['aantal'], extern=d.get('extern', False))
    else:
        messages.error(request, 'Kies een artikel en een geldig aantal.')
    return redirect(reverse('magazijn:bon_detail', args=[bon.pk]) + '#toevoegen')


def scan_codes(request):
    """Codes uit een scan: één code, of meerdere tegelijk (RFID-lezer, plakken), gescheiden door enters, komma's of
    puntkomma's. Dubbele codes tellen één keer."""
    ruw = request.POST.get('codes') or request.POST.get('code', '')
    codes = []
    for c in re.split(r'[\r\n,;\t]+', ruw):
        c = c.strip()
        if c and c.lower() not in {x.lower() for x in codes}:
            codes.append(c)
    return codes[:2000]


def _samenvatting(log, request, max_meldingen=8):
    """Toont het resultaat van een reeks scans als enkele meldingen in plaats van honderden."""
    ok = [t for n, t in log if n == 'success']
    rest = [(n, t) for n, t in log if n != 'success']
    if ok:
        messages.success(request, f'{len(ok)} code(s) verwerkt.' if len(ok) > 1 else ok[0])
    for n, t in rest[:max_meldingen]:
        getattr(messages, n)(request, t)
    if len(rest) > max_meldingen:
        messages.warning(request, f'… en nog {len(rest) - max_meldingen} melding(en).')


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def scan_toevoegen(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    codes = scan_codes(request)
    try:
        aantal = Decimal(request.POST.get('aantal') or '1')
    except InvalidOperation:
        aantal = Decimal('1')
    if len(codes) > 1:
        aantal = Decimal('1')  # een reeks tags = elk één stuk
    log = [] if len(codes) > 1 else None
    for code in codes:
        artikel, toestel = zoek_code(request.organisatie, code)
        kist = zoek_kist(request.organisatie, code) if artikel is None else None
        if kist is not None:
            kist_op_bon(request, bon, kist, geladen=True, log=log)
        elif artikel is None:
            (log.append(('error', f'Onbekende code: "{code}".')) if log is not None
             else messages.error(request, f'Onbekende code: "{code}".'))
        else:
            _voeg_toe(request, bon, artikel, toestel, aantal, geladen=True, log=log)
    if log is not None:
        _samenvatting(log, request)
    return redirect(reverse('magazijn:bon_detail', args=[bon.pk]) + '#toevoegen')


# ---------------------------------------------------------------- kisten op een bon

def _kist_verwachting(bon):
    """Per artikel met serienummers: hoeveel de kisten op de bon voorzien en hoeveel toestellen er gescand zijn."""
    verwacht = {}
    for bk in bon.kisten.select_related('kist').prefetch_related('kist__inhoud', 'kist__inhoud__artikel'):
        for a, n in bk.kist.inhoud_per_artikel().items():
            if a.is_serie:
                verwacht[a] = verwacht.get(a, 0) + n
    res = []
    for a, n in sorted(verwacht.items(), key=lambda x: x[0].naam):
        gescand = bon.regels.filter(artikel=a, toestel__isnull=False).count()
        res.append({'artikel': a, 'verwacht': n, 'gescand': gescand})
    return res


def _te_leveren_voor_kisten(bon):
    """{artikel: aantal} dat nog in kisten mee kan.

    Wat nog niet op een bon staat, plus de losse regels op deze bon (ook gescande toestellen: die moeten ook in
    een kist), min wat de kisten op deze bon al aan toestellen voorzien.
    """
    nodig = {}
    for rij in _nog_te_leveren(bon.opdracht):
        if rij['rest_eigen'] > 0:
            nodig[rij['artikel']] = nodig.get(rij['artikel'], 0) + rij['rest_eigen']
    for r in bon.regels.filter(kist__isnull=True, extern=False).select_related('artikel'):
        nodig[r.artikel] = nodig.get(r.artikel, 0) + r.aantal
    for x in _kist_verwachting(bon):
        nodig[x['artikel']] = nodig.get(x['artikel'], 0) - x['verwacht']
    return nodig


def kist_op_bon(request, bon, kist, geladen=False, log=None):
    """Zet een kist op een conceptbon. Geeft True terug bij succes.

    Materiaal op aantal uit de kist komt als regels op de bon. Toestellen met serienummer niet: die worden apart
    gescand, in welke kist ze ook zitten. De kist zegt enkel hoeveel er verwacht worden.
    """
    from inventaris.kisten import bezet

    def meld(niveau, tekst):
        if log is None:
            getattr(messages, niveau)(request, tekst)
        else:
            log.append((niveau, tekst))

    if bon.status != Uitleverbon.Status.CONCEPT:
        meld('error', 'Een kist toevoegen kan enkel bij een conceptbon.')
        return False
    bk = bon.kisten.filter(kist=kist).first()
    if bk:
        if geladen and not bk.geladen:
            bk.geladen = True
            bk.save(update_fields=['geladen'])
            for r in bon.regels.filter(kist=kist):
                if not r.geladen:
                    r.aantal_geladen = r.aantal
                    r.save(update_fields=['aantal_geladen'])
            meld('success', f'Geladen: {kist}.')
            return True
        meld('warning', f'{kist} staat al op deze bon{" en is geladen" if bk.geladen else ""}.')
        return False
    if kist.pk in bezet(bon.organisatie, behalve_bon=bon):
        meld('error', f'{kist} staat al op een andere open uitleverbon of is nog niet terug.')
        return False
    serie = []
    with transaction.atomic():
        BonKist.objects.create(bon=bon, kist=kist, geladen=geladen)
        for i in kist.inhoud.select_related('artikel'):
            if i.artikel.is_serie:
                serie.append(f'{i.aantal} × {i.artikel}')
                continue
            BonRegel.objects.create(bon=bon, artikel=i.artikel, aantal=i.aantal, kist=kist,
                                    aantal_geladen=i.aantal if geladen else 0)
            # losse regels van hetzelfde artikel (bv. automatisch aangevuld) zitten nu in de kist
            over = Decimal(i.aantal)
            for los in bon.regels.filter(artikel=i.artikel, kist__isnull=True, toestel__isnull=True,
                                         extern=False).order_by('-pk'):
                if over <= 0:
                    break
                af = min(over, los.aantal)
                los.aantal -= af
                over -= af
                if los.aantal <= 0:
                    los.delete()
                else:
                    los.aantal_geladen = min(los.aantal_geladen, los.aantal)
                    los.save(update_fields=['aantal', 'aantal_geladen'])
    tekst = f'{"Geladen" if geladen else "Toegevoegd"}: {kist} ({kist.samenvatting}).'
    if serie:
        tekst += f' Scan nog de toestellen: {", ".join(serie)}.'
    meld('success', tekst)
    return True


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def kisten_toevoegen(request, pk):
    """Voegt de aangevinkte (voorgestelde) kisten of een gekozen kist toe aan de bon."""
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    ids = request.POST.getlist('kist')
    kisten = Kist.objects.filter(organisatie=request.organisatie, pk__in=ids, actief=True).order_by('naam')
    if not kisten:
        messages.error(request, 'Kies minstens één kist.')
    for k in kisten:
        kist_op_bon(request, bon, k)
    return redirect(reverse('magazijn:bon_detail', args=[bon.pk]) + '#kisten')


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def kist_van_bon(request, pk, kist_pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    if bon.status != Uitleverbon.Status.CONCEPT:
        messages.error(request, 'Deze bon is al uitgegeven.')
    else:
        bon.kisten.filter(kist_id=kist_pk).delete()
        bon.regels.filter(kist_id=kist_pk).delete()
        messages.success(request, 'Kist verwijderd van de bon.')
    return redirect(reverse('magazijn:bon_detail', args=[bon.pk]) + '#kisten')


def _is_fetch(request):
    return request.headers.get('x-requested-with') == 'fetch'


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def regel_geladen(request, pk):
    """Vinkt een bonregel aan of af als geladen. Antwoordt JSON bij een fetch-aanroep."""
    regel = get_object_or_404(BonRegel.objects.select_related('bon'), pk=pk, bon__organisatie=request.organisatie)
    if regel.bon.status != Uitleverbon.Status.CONCEPT:
        if _is_fetch(request):
            return JsonResponse({'ok': False, 'fout': 'Deze bon is al uitgegeven.'}, status=400)
        messages.error(request, 'Deze bon is al uitgegeven.')
        return redirect(regel.bon)
    if 'aantal_geladen' in request.POST:
        regel.aantal_geladen = min(_dec(request.POST.get('aantal_geladen')), regel.aantal)
    else:
        regel.aantal_geladen = regel.aantal if request.POST.get('geladen') == '1' else Decimal('0')
    regel.save(update_fields=['aantal_geladen'])
    if _is_fetch(request):
        regels = list(regel.bon.regels.all())
        return JsonResponse({'ok': True, 'geladen': regel.geladen, 'aantal_geladen': float(regel.aantal_geladen),
                             'totaal_geladen': float(sum(min(r.aantal_geladen, r.aantal) for r in regels)),
                             'totaal': float(sum(r.aantal for r in regels))})
    return redirect(regel.bon)


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def alles_geladen(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie, status=Uitleverbon.Status.CONCEPT)
    waarde = request.POST.get('waarde', '1') == '1'
    for r in bon.regels.all():
        r.aantal_geladen = r.aantal if waarde else Decimal('0')
        r.save(update_fields=['aantal_geladen'])
    bon.kisten.update(geladen=waarde)
    messages.success(request, 'Alles aangevinkt als geladen.' if waarde else 'Alle vinkjes verwijderd.')
    return redirect(bon)


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def regel_aanpassen(request, pk):
    regel = get_object_or_404(BonRegel, pk=pk, bon__organisatie=request.organisatie)
    if regel.bon.status != Uitleverbon.Status.CONCEPT:
        messages.error(request, 'Deze bon is al uitgegeven.')
    elif 'verwijder' in request.POST:
        regel.delete()
        messages.success(request, f'{regel} verwijderd van de bon.')
    elif not regel.toestel_id:
        try:
            nieuw = Decimal(request.POST.get('aantal', ''))
            if nieuw <= 0:
                raise InvalidOperation
            regel.aantal = nieuw
            regel.aantal_geladen = min(regel.aantal_geladen, nieuw)
            regel.save(update_fields=['aantal', 'aantal_geladen'])
        except InvalidOperation:
            messages.error(request, 'Ongeldig aantal.')
    return redirect(regel.bon)


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def bon_uitgeven(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    if bon.status != Uitleverbon.Status.CONCEPT:
        messages.error(request, 'Deze bon werd al uitgegeven.')
        return redirect(bon)
    regels = list(bon.regels.select_related('artikel', 'toestel'))
    if not regels:
        messages.error(request, 'Er staat nog geen materiaal op de bon.')
        return redirect(bon)
    modus = request.POST.get('modus', 'alles')
    niet_geladen = []
    if modus == 'geladen':
        if not any(r.aantal_geladen > 0 for r in regels):
            messages.error(request, 'Er is nog niets aangevinkt als geladen.')
            return redirect(bon)
        niet_geladen = [r for r in regels if not r.geladen]
        regels = [r for r in regels if r.aantal_geladen > 0]
        mee = {r.kist_id for r in regels if r.kist_id}
    fouten = []
    for r in regels:
        if r.toestel and r.toestel.status != Toestel.Status.BESCHIKBAAR:
            fouten.append(f'{r.toestel} is niet beschikbaar ({r.toestel.get_status_display()}).')
        if r.artikel.is_verbruik and r.aantal > r.artikel.voorraad:
            fouten.append(f'Onvoldoende voorraad {r.artikel}: {r.artikel.voorraad} {r.artikel.eenheid}.')
    if fouten:
        for f in fouten:
            messages.error(request, f)
        return redirect(bon)
    tekort = [f'{x["gescand"]} van {x["verwacht"]} × {x["artikel"]}' for x in _kist_verwachting(bon)
              if x['gescand'] < x['verwacht']]
    with transaction.atomic():
        if modus == 'geladen':  # kisten die niet geladen werden en waarvan niets geladen is, gaan niet mee
            bon.kisten.filter(geladen=False).exclude(kist_id__in=mee).delete()
        else:
            bon.kisten.update(geladen=True)
        # wat niet geladen werd gaat niet mee en blijft 'nog uit te leveren' voor een volgende bon
        for r in niet_geladen:
            if r.aantal_geladen <= 0:
                r.delete()
            else:
                r.aantal = r.aantal_geladen
                r.save(update_fields=['aantal'])
        for r in regels:
            if r.aantal_geladen != r.aantal:
                r.aantal_geladen = r.aantal
                r.save(update_fields=['aantal_geladen'])
            if r.toestel:
                Toestel.objects.filter(pk=r.toestel_id).update(status=Toestel.Status.UITGEGEVEN)
            elif r.artikel.is_verbruik:
                Artikel.objects.filter(pk=r.artikel_id).update(voorraad=F('voorraad') - r.aantal)
                Voorraadmutatie.objects.create(organisatie=request.organisatie, artikel=r.artikel,
                                               hoeveelheid=-r.aantal, reden=f'Uitgegeven op {bon.nummer}',
                                               gebruiker=request.user)
        bon.status = Uitleverbon.Status.UITGEGEVEN
        bon.uitgegeven_door = request.user
        if not bon.datum_uit or bon.datum_uit > timezone.now():
            bon.datum_uit = timezone.now()
        bon.save()
        o = bon.opdracht
        if o.status in (Opdracht.Status.OPTIE, Opdracht.Status.BEVESTIGD):
            o.status = Opdracht.Status.LOPEND
            o.save(update_fields=['status'])
    if niet_geladen:
        messages.info(request, f'{len(niet_geladen)} regel(s) werden niet (volledig) geladen en gingen niet mee. '
                               f'Ze blijven op de lijst "nog uit te leveren" voor een volgende bon.')
    if tekort:
        messages.warning(request, f'Volgens de kisten op de bon zijn niet alle toestellen gescand: {", ".join(tekort)}. '
                                  f'Enkel de gescande toestellen staan op de bon.')
    messages.success(request, f'Uitleverbon {bon.nummer} is uitgegeven. Laat de ontvanger tekenen.')
    return redirect(bon)


@module_vereist('uitleverbonnen', schrijven=True)
def bon_handtekening(request, pk):
    bon = get_object_or_404(Uitleverbon, pk=pk, organisatie=request.organisatie)
    if request.method == 'POST':
        data = request.POST.get('handtekening', '')
        naam = request.POST.get('ontvanger_naam', '').strip()
        if not data.startswith('data:image/png;base64,') or len(data) > 2_000_000:
            messages.error(request, 'Ongeldige handtekening, probeer opnieuw.')
        elif not naam:
            messages.error(request, 'Vul de naam van de ontvanger in.')
        else:
            bon.handtekening = data
            bon.ontvanger_naam = naam
            bon.getekend_op = timezone.now()
            bon.save(update_fields=['handtekening', 'ontvanger_naam', 'getekend_op'])
            messages.success(request, 'Handtekening opgeslagen.')
            return redirect(bon)
    return render(request, 'magazijn/handtekening.html', {'bon': bon,
                                                          'regels': bon.regels.select_related('artikel', 'toestel')})


@module_vereist('uitleverbonnen')
def bon_pdf(request, pk):
    bon = get_object_or_404(Uitleverbon.objects.select_related('opdracht', 'opdracht__klant'), pk=pk,
                            organisatie=request.organisatie)
    regels = bon.regels.select_related('artikel', 'artikel__categorie', 'toestel', 'kist')
    inst = Instellingen.voor(request.organisatie)
    return pdf_response('magazijn/bon_pdf.html', {'bon': bon, 'groepen': inst.groepeer_bon(regels),
                                                  'kisten': bon.kisten.select_related('kist'),
                                                  'org': request.organisatie, 'inst': inst},
                        f'Uitleverbon_{bon.nummer}.pdf', request, download='download' in request.GET)


def _dec(waarde):
    try:
        return max(Decimal(waarde or '0'), Decimal('0'))
    except InvalidOperation:
        return Decimal('0')


def boek_retour(request, regel, retour=Decimal('0'), schade=Decimal('0'), weg=Decimal('0'), opm=''):
    """Registreert een (gedeeltelijk) retour op een bonregel.

    Geeft een foutmelding terug als het niet kan, anders None. De bonstatus wordt hier niet bijgewerkt:
    roep daarna bon.werk_status_bij() op.
    """
    r = regel
    bon = r.bon
    naam = r.toestel or r.artikel
    if r.is_verbruik:
        if retour <= 0:
            return None
        if r.aantal_retour + retour > r.aantal:
            return f'{r.artikel}: er kan niet meer terugkomen dan er meeging ({r.aantal:g} {r.artikel.eenheid}).'
        r.aantal_retour += retour
        r.save()
        Artikel.objects.filter(pk=r.artikel_id).update(voorraad=F('voorraad') + retour)
        Voorraadmutatie.objects.create(organisatie=bon.organisatie, artikel=r.artikel, hoeveelheid=retour,
                                       reden=f'Ongebruikt retour van {bon.nummer}', gebruiker=request.user)
        Retourbeweging.objects.create(regel=r, gebruiker=request.user, retour=retour)
        return None
    if retour + weg > r.buiten:
        return f'{naam}: meer verwerkt ({retour + weg:g}) dan er nog buiten is ({r.buiten:g}).'
    if schade > retour:
        return f'{naam}: beschadigd kan niet meer zijn dan het retour.'
    r.aantal_retour += retour
    r.aantal_beschadigd += schade
    r.aantal_ontbrekend += weg
    if opm:
        r.opmerking = opm[:200]
    r.save()
    Retourbeweging.objects.create(regel=r, gebruiker=request.user, retour=retour, beschadigd=schade, ontbrekend=weg)
    if r.toestel_id and retour and not schade:
        Toestel.objects.filter(pk=r.toestel_id).update(status=Toestel.Status.BESCHIKBAAR)
    if schade:
        Schademelding.objects.create(
            organisatie=bon.organisatie, artikel=r.artikel, toestel=r.toestel, opdracht=bon.opdracht,
            bonregel=r, aantal=int(schade), gemeld_door=request.user,
            omschrijving=opm or f'Beschadigd teruggekomen ({bon.nummer}).')
    if weg:
        Ontbrekend.objects.create(
            organisatie=bon.organisatie, artikel=r.artikel, toestel=r.toestel, opdracht=bon.opdracht,
            bonregel=r, aantal=int(weg), opmerking=opm or f'Niet teruggekomen ({bon.nummer}).')
    return None


def _melding_afronden(request, opdracht):
    if opdracht.status in ('bevestigd', 'lopend') and not opdracht.materiaal_buiten():
        messages.info(request, f'Al het materiaal van {opdracht} is terug. Je kan de opdracht nu afronden.')


@module_vereist('uitleverbonnen', schrijven=True)
def bon_retour(request, pk):
    bon = get_object_or_404(Uitleverbon.objects.select_related('opdracht'), pk=pk, organisatie=request.organisatie)
    if bon.status == Uitleverbon.Status.CONCEPT:
        messages.error(request, 'Deze bon is nog niet uitgegeven.')
        return redirect(bon)
    regels = list(bon.regels.select_related('artikel', 'toestel'))
    if request.method == 'POST':
        fouten, verwerkt = [], 0
        with transaction.atomic():
            for r in regels:
                p = f'r{r.pk}_'
                opm = request.POST.get(p + 'opm', '').strip()
                if r.is_verbruik:
                    retour, schade, weg = _dec(request.POST.get(p + 'retour')), Decimal('0'), Decimal('0')
                    if retour <= 0:
                        continue
                elif r.buiten <= 0:
                    continue
                elif r.toestel_id:
                    keuze = request.POST.get(p + 'keuze', '')
                    if not keuze:
                        continue
                    retour = Decimal('1') if keuze in ('ok', 'schade') else Decimal('0')
                    schade = Decimal('1') if keuze == 'schade' else Decimal('0')
                    weg = Decimal('1') if keuze == 'ontbrekend' else Decimal('0')
                else:
                    retour = _dec(request.POST.get(p + 'retour'))
                    schade = _dec(request.POST.get(p + 'schade'))
                    weg = _dec(request.POST.get(p + 'ontbrekend'))
                    if retour == schade == weg == 0:
                        continue
                fout = boek_retour(request, r, retour, schade, weg, opm)
                if fout:
                    fouten.append(fout)
                else:
                    verwerkt += 1
            kisten_terug = bon.kisten.filter(terug_op__isnull=True, pk__in=request.POST.getlist('kist_terug'))
            verwerkt += kisten_terug.update(terug_op=timezone.now())
            if fouten:
                transaction.set_rollback(True)
        if fouten:
            for f in fouten:
                messages.error(request, f)
            return redirect('magazijn:bon_retour', pk=bon.pk)
        bon.refresh_from_db()
        bon.werk_status_bij()
        if verwerkt:
            messages.success(request, f'Retour verwerkt ({verwerkt} regel(s)). Status: {bon.get_status_display()}.')
        else:
            messages.info(request, 'Niets aangeduid om te verwerken.')
        _melding_afronden(request, bon.opdracht)
        return redirect(bon)
    return render(request, 'magazijn/retour.html', {'bon': bon, 'regels': regels,
                                                    'kisten': bon.kisten.select_related('kist')})


def _open_regels(org):
    return BonRegel.objects.filter(bon__organisatie=org, bon__status__in=['uitgegeven', 'deels_retour']).select_related(
        'bon', 'bon__opdracht', 'artikel', 'toestel').order_by('bon__datum_uit', 'pk')


def _retour_url(opdracht):
    url = reverse('magazijn:retour_scan')
    return f'{url}?opdracht={opdracht.pk}' if opdracht else url


def _retour_een(request, org, code, opdracht, schade, opm, aantal):
    """Boekt één gescande code terug. Geeft (soort, tekst, opdracht) terug voor het logboek."""
    artikel, toestel = zoek_code(org, code)
    kist = zoek_kist(org, code) if artikel is None else None
    regels = _open_regels(org)
    if opdracht:
        regels = regels.filter(bon__opdracht=opdracht)
    waar = f' bij {opdracht}' if opdracht else ''
    if kist is not None:
        bks = BonKist.objects.filter(bon__organisatie=org, kist=kist, terug_op__isnull=True,
                                     bon__status__in=['uitgegeven', 'deels_retour']).select_related('bon',
                                                                                                    'bon__opdracht')
        if opdracht:
            bks = bks.filter(bon__opdracht=opdracht)
        bk = bks.first()
        if bk is None:
            return 'warning', f'{kist} staat niet als "buiten" op een uitgegeven bon{waar}.', None
        # materiaal op aantal in de kist komt mee terug; toestellen worden apart gescand
        los = [r for r in regels.filter(bon=bk.bon, kist=kist, toestel__isnull=True) if r.buiten > 0
               and not r.is_verbruik]
        with transaction.atomic():
            bk.terug_op = timezone.now()
            bk.save(update_fields=['terug_op'])
            stuks = Decimal('0')
            if not schade:
                for r in los:
                    stuks += r.buiten
                    boek_retour(request, r, r.buiten, opm=opm)
            bk.bon.werk_status_bij()
        o = bk.bon.opdracht
        if schade and los:
            return ('warning', f'{kist} is terug, maar de inhoud op aantal werd niet teruggeboekt omdat "beschadigd" '
                               f'aangeduid was. Verwerk die via "Retour per regel" op de bon.', o)
        extra = f', {stuks:g} stuk(s) inhoud teruggeboekt' if stuks else ''
        return 'success', f'{kist} terug{extra} ({o.titel}). Scan de toestellen met serienummer apart.', o
    if artikel is None:
        return 'danger', f'Onbekende code "{code}".', None
    if toestel is not None:
        regel = next((r for r in regels.filter(toestel=toestel) if r.buiten > 0), None)
        if regel is None:
            return 'warning', f'{toestel} staat niet als "buiten" op een uitgegeven bon{waar}.', None
        with transaction.atomic():
            fout = boek_retour(request, regel, Decimal('1'), Decimal('1') if schade else Decimal('0'), opm=opm)
            regel.bon.werk_status_bij()
        if fout:
            return 'danger', fout, None
        extra = ' – BESCHADIGD, schademelding aangemaakt' if schade else ''
        return ('warning' if schade else 'success',
                f'{toestel} terug{extra} ({regel.bon.opdracht.titel}, {regel.bon.nummer})', regel.bon.opdracht)
    if artikel.is_verbruik:
        kandidaten = [r for r in regels.filter(artikel=artikel) if r.aantal_retour < r.aantal]
        kan_terug = sum(r.aantal - r.aantal_retour for r in kandidaten)
    else:
        kandidaten = [r for r in regels.filter(artikel=artikel, toestel__isnull=True) if r.buiten > 0]
        kan_terug = sum(r.buiten for r in kandidaten)
    opdrachten = {r.bon.opdracht_id for r in kandidaten}
    if artikel.is_serie and not kandidaten:
        return 'warning', f'{artikel} heeft serienummers: scan het toestel zelf.', None
    if not kandidaten:
        return 'warning', f'Er staat geen {artikel} buiten{waar}.', None
    if len(opdrachten) > 1:
        return ('warning', f'{artikel} staat buiten bij {len(opdrachten)} opdrachten. Kies eerst de opdracht '
                           f'bovenaan en scan opnieuw.', None)
    if aantal > kan_terug:
        return 'danger', f'{artikel}: {aantal:g} gescand, maar er staat er maar {kan_terug:g} buiten.', None
    rest = aantal
    with transaction.atomic():
        for r in kandidaten:
            if rest <= 0:
                break
            deel = min(rest, r.aantal - r.aantal_retour if r.is_verbruik else r.buiten)
            boek_retour(request, r, deel, deel if schade and not r.is_verbruik else Decimal('0'), opm=opm)
            r.bon.werk_status_bij()
            rest -= deel
    o = kandidaten[0].bon.opdracht
    extra = ' – BESCHADIGD, schademelding aangemaakt' if schade and not artikel.is_verbruik else ''
    return 'warning' if extra else 'success', f'{aantal:g} × {artikel} terug{extra} ({o.titel})', o


@module_vereist('uitleverbonnen', schrijven=True)
def retour_scan(request):
    """Snel binnen scannen: scan een toestel of artikelcode en het retour wordt meteen geboekt."""
    org = request.organisatie
    opdracht = None
    opdracht_id = request.POST.get('opdracht') or request.GET.get('opdracht')
    if opdracht_id:
        opdracht = Opdracht.objects.filter(pk=opdracht_id, organisatie=org).first()
    log = request.session.get('retour_log', [])

    def logregel(soort, tekst):
        log.insert(0, {'soort': soort, 'tekst': tekst, 'tijd': timezone.localtime().strftime('%H:%M:%S')})
        del log[25:]
        request.session['retour_log'] = log

    if request.method == 'POST' and 'wis_log' in request.POST:
        request.session['retour_log'] = []
        return redirect(_retour_url(opdracht))
    if request.method == 'POST':
        schade = request.POST.get('toestand') == 'schade'
        opm = request.POST.get('opm', '').strip()
        codes = scan_codes(request)
        aantal = _dec(request.POST.get('aantal') or '1') or Decimal('1')
        if len(codes) > 1:
            aantal = Decimal('1')  # een reeks tags = elk één stuk
        resultaten, gevonden = [], None
        for code in codes:
            soort, tekst, o = _retour_een(request, org, code, opdracht, schade, opm, aantal)
            resultaten.append((soort, tekst))
            gevonden = gevonden or o
        opdracht = opdracht or gevonden
        if len(resultaten) == 1:
            logregel(*resultaten[0])
        elif resultaten:
            ok = sum(1 for s_, _ in resultaten if s_ == 'success')
            for soort, tekst in [r for r in resultaten if r[0] != 'success'][:20]:
                logregel(soort, tekst)
            logregel('success' if ok == len(resultaten) else 'warning',
                     f'{len(resultaten)} codes gescand: {ok} teruggeboekt, {len(resultaten) - ok} met een melding.')
        if opdracht:
            _melding_afronden(request, opdracht)
        return redirect(_retour_url(opdracht))

    buiten_bij = {}
    for r in _open_regels(org):
        if r.buiten > 0:
            x = buiten_bij.setdefault(r.bon.opdracht_id, {'opdracht': r.bon.opdracht, 'stuks': 0})
            x['stuks'] += r.buiten
    return render(request, 'magazijn/retour_scan.html', {
        'opdracht': opdracht,
        'opdrachten': sorted(buiten_bij.values(), key=lambda x: x['opdracht'].afbraak_einde),
        'nog_buiten': opdracht.materiaal_buiten() if opdracht else [],
        'log': log,
    })


@module_vereist('uitleverbonnen', schrijven=True)
@require_POST
def opdracht_alles_retour(request, pk):
    """Boekt al het materiaal dat nog buiten staat bij een opdracht in één keer als 'terug in orde'."""
    o = get_object_or_404(Opdracht, pk=pk, organisatie=request.organisatie)
    volgende = veilige_volgende(request, o.get_absolute_url())
    regels = [r for r in _open_regels(request.organisatie).filter(bon__opdracht=o) if r.buiten > 0]
    if not regels:
        messages.info(request, 'Er staat geen materiaal meer buiten.')
        return redirect(volgende)
    stuks = Decimal('0')
    with transaction.atomic():
        bonnen = {}
        for r in regels:
            stuks += r.buiten
            boek_retour(request, r, r.buiten)
            bonnen[r.bon_id] = r.bon
        for b in bonnen.values():
            b.werk_status_bij()
    messages.success(request, f'{stuks:g} stuk(s) teruggeboekt voor {o}.')
    _melding_afronden(request, o)
    return redirect(volgende)


# ---------------------------------------------------------------- schade, ontbrekend, onderhoud

class SchadeLijst(OrgListView):
    module = 'magazijn'
    model = Schademelding
    template_name = 'magazijn/schade_lijst.html'
    search_fields = ('artikel__naam', 'toestel__serienummer', 'omschrijving', 'opdracht__titel')

    def get_queryset(self):
        qs = super().get_queryset().select_related('artikel', 'toestel', 'opdracht', 'opdracht__klant')
        s = self.request.GET.get('status', 'open')
        if s == 'open':
            qs = qs.filter(status__in=['open', 'in_herstel'])
        elif s:
            qs = qs.filter(status=s)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Schademelding.Status.choices
        ctx['status'] = self.request.GET.get('status', 'open')
        return ctx


class SchadeNieuw(OrgCreateView):
    prijsvelden = ('herstelkosten', 'doorrekenen')
    module = 'magazijn'
    model = Schademelding
    form_class = SchadeForm
    titel = 'Schade registreren'
    success_url = reverse_lazy('magazijn:schade')

    def get_initial(self):
        init = super().get_initial()
        for k in ('artikel', 'toestel', 'opdracht'):
            if self.request.GET.get(k):
                init[k] = self.request.GET[k]
        return init

    def form_valid(self, form):
        form.instance.gemeld_door = self.request.user
        return super().form_valid(form)


class SchadeWijzig(OrgUpdateView):
    prijsvelden = ('herstelkosten', 'doorrekenen')
    module = 'magazijn'
    model = Schademelding
    form_class = SchadeForm
    titel = 'Schademelding'
    success_url = reverse_lazy('magazijn:schade')


class OntbrekendLijst(OrgListView):
    module = 'magazijn'
    model = Ontbrekend
    template_name = 'magazijn/ontbrekend_lijst.html'
    search_fields = ('artikel__naam', 'toestel__serienummer', 'opmerking', 'opdracht__titel')

    def get_queryset(self):
        qs = super().get_queryset().select_related('artikel', 'toestel', 'opdracht', 'opdracht__klant')
        s = self.request.GET.get('status', 'open')
        if s:
            qs = qs.filter(status=s)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Ontbrekend.Status.choices
        ctx['status'] = self.request.GET.get('status', 'open')
        return ctx


class OntbrekendNieuw(OrgCreateView):
    module = 'magazijn'
    model = Ontbrekend
    form_class = OntbrekendForm
    titel = 'Ontbrekend materiaal registreren'
    success_url = reverse_lazy('magazijn:ontbrekend')


class OntbrekendWijzig(OrgUpdateView):
    module = 'magazijn'
    model = Ontbrekend
    form_class = OntbrekendForm
    titel = 'Ontbrekend materiaal'
    success_url = reverse_lazy('magazijn:ontbrekend')


class OnderhoudLijst(OrgListView):
    module = 'magazijn'
    model = Onderhoud
    template_name = 'magazijn/onderhoud_lijst.html'
    search_fields = ('artikel__naam', 'toestel__serienummer', 'omschrijving')

    def get_queryset(self):
        qs = super().get_queryset().select_related('artikel', 'toestel')
        s = self.request.GET.get('status', 'open')
        if s == 'open':
            qs = qs.exclude(status='uitgevoerd')
        elif s:
            qs = qs.filter(status=s).order_by('-uitgevoerd_op')
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Onderhoud.Status.choices
        ctx['status'] = self.request.GET.get('status', 'open')
        ctx['vandaag'] = timezone.localdate()
        return ctx


class OnderhoudNieuw(OrgCreateView):
    prijsvelden = ('kosten',)
    nog_een_overnemen = ('soort', 'gepland_op')
    module = 'magazijn'
    model = Onderhoud
    form_class = OnderhoudForm
    titel = 'Onderhoud / keuring plannen'
    success_url = reverse_lazy('magazijn:onderhoud')

    def get_initial(self):
        init = super().get_initial()
        init.setdefault('gepland_op', timezone.localdate())
        for k in ('artikel', 'toestel', 'soort', 'schademelding'):
            if self.request.GET.get(k):
                init[k] = self.request.GET[k]
        return init


class OnderhoudWijzig(OrgUpdateView):
    prijsvelden = ('kosten',)
    module = 'magazijn'
    model = Onderhoud
    form_class = OnderhoudForm
    titel = 'Onderhoud'
    success_url = reverse_lazy('magazijn:onderhoud')
