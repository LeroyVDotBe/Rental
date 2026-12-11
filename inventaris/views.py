import re
from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.rollen import mag
from core.mixins import (OrgCreateView, OrgDeleteView, OrgListView, OrgUpdateView, module_vereist)
from core.utils import qr_svg

from .forms import (ArtikelForm, CategorieForm, KistForm, KistInhoudForm, LocatieForm, ToestelForm,
                    ToestellenBulkForm, VoorraadForm)
from .models import Artikel, Categorie, Kist, KistInhoud, Locatie, Toestel, Voorraadmutatie, zoek_code, zoek_kist


def _prijzen(request, schrijven=False):
    return mag(request.rol, 'prijzen', schrijven)


# ---------------------------------------------------------------- artikelen

class ArtikelLijst(OrgListView):
    module = 'inventaris'
    model = Artikel
    template_name = 'inventaris/artikel_lijst.html'
    search_fields = ('naam', 'merk', 'model', 'code', 'toestellen__serienummer')
    paginate_by = 100

    def get_queryset(self):
        qs = super().get_queryset().select_related('categorie', 'locatie').distinct()
        cat = self.request.GET.get('categorie')
        soort = self.request.GET.get('soort')
        if cat:
            qs = qs.filter(categorie_id=cat)
        if soort:
            qs = qs.filter(soort=soort)
        if not self.request.GET.get('inactief'):
            qs = qs.filter(actief=True)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['categorieen'] = Categorie.objects.filter(organisatie=self.request.organisatie)
        ctx['soorten'] = Artikel.Soort.choices
        ctx['toon_prijzen'] = _prijzen(self.request)
        for a in ctx['object_list']:
            a.c_totaal = a.totaal_in_bezit()
            a.c_inzetbaar = a.inzetbaar_aantal()
            a.c_buiten = a.aantal_buiten()
        return ctx


@module_vereist('inventaris')
def artikel_detail(request, pk):
    a = get_object_or_404(Artikel.objects.select_related('categorie', 'locatie'), pk=pk,
                          organisatie=request.organisatie)
    from planning.models import Reservering
    nu = timezone.now()
    reserveringen = Reservering.objects.filter(
        artikel=a, opdracht__afbraak_einde__gte=nu, opdracht__status__in=['optie', 'bevestigd', 'lopend']
    ).select_related('opdracht', 'opdracht__klant').order_by('opdracht__opbouw_start')
    from magazijn.models import BonRegel
    buiten = [r for r in BonRegel.objects.filter(artikel=a, bon__status__in=['uitgegeven', 'deels_retour'])
              .select_related('bon', 'bon__opdracht', 'toestel') if r.buiten > 0]
    ctx = {
        'artikel': a,
        'toestellen': a.toestellen.select_related('locatie'),
        'reserveringen': reserveringen,
        'buiten': buiten,
        'schade': a.schademeldingen.select_related('toestel')[:20],
        'onderhoud': a.onderhouden.select_related('toestel')[:20],
        'mutaties': a.mutaties.select_related('gebruiker')[:20],
        'totaal': a.totaal_in_bezit(),
        'inzetbaar': a.inzetbaar_aantal(),
        'toon_prijzen': _prijzen(request),
        'scan_url': request.build_absolute_uri(reverse('scan', args=[a.code])),
    }
    return render(request, 'inventaris/artikel_detail.html', ctx)


class ArtikelNieuw(OrgCreateView):
    module = 'inventaris'
    model = Artikel
    form_class = ArtikelForm
    titel = 'Nieuw artikel'
    annuleer_url = reverse_lazy('inventaris:artikelen')
    nog_een_overnemen = ('categorie', 'soort', 'locatie', 'merk', 'eenheid')

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw['prijzen'] = _prijzen(self.request, True)
        return kw

    def form_valid(self, form):
        resp = super().form_valid(form)
        if self.object.is_verbruik and self.object.voorraad:
            Voorraadmutatie.objects.create(organisatie=self.request.organisatie, artikel=self.object,
                                           hoeveelheid=self.object.voorraad, reden='Beginvoorraad',
                                           gebruiker=self.request.user)
        return resp


class ArtikelWijzig(OrgUpdateView):
    module = 'inventaris'
    model = Artikel
    form_class = ArtikelForm

    def get_titel(self):
        return f'Artikel wijzigen: {self.object}'

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw['prijzen'] = _prijzen(self.request, True)
        return kw


class ArtikelVerwijder(OrgDeleteView):
    module = 'inventaris'
    model = Artikel
    success_url = reverse_lazy('inventaris:artikelen')


@module_vereist('inventaris', schrijven=True)
def voorraad_aanpassen(request, pk):
    a = get_object_or_404(Artikel, pk=pk, organisatie=request.organisatie, soort=Artikel.Soort.VERBRUIK)
    form = VoorraadForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        h = form.cleaned_data['hoeveelheid']
        with transaction.atomic():
            a.voorraad += h
            a.save(update_fields=['voorraad'])
            Voorraadmutatie.objects.create(organisatie=request.organisatie, artikel=a, hoeveelheid=h,
                                           reden=form.cleaned_data['reden'], gebruiker=request.user)
        messages.success(request, f'Voorraad van {a} is nu {a.voorraad} {a.eenheid}.')
        return redirect(a)
    return render(request, 'core/form.html', {'form': form, 'titel': f'Voorraad aanpassen: {a}',
                                              'annuleer_url': a.get_absolute_url()})


# ---------------------------------------------------------------- toestellen

@module_vereist('inventaris')
def toestel_detail(request, pk):
    t = get_object_or_404(Toestel.objects.select_related('artikel', 'locatie'), pk=pk,
                          organisatie=request.organisatie)
    ctx = {
        'toestel': t,
        'historiek': t.bonregels.select_related('bon', 'bon__opdracht', 'bon__opdracht__klant')
                     .order_by('-bon__datum_uit')[:30],
        'schade': t.schademeldingen.all(),
        'onderhoud': t.onderhouden.all(),
        'scan_url': request.build_absolute_uri(reverse('scan', args=[t.code])),
        'toon_prijzen': _prijzen(request),
    }
    return render(request, 'inventaris/toestel_detail.html', ctx)


@module_vereist('inventaris', schrijven=True)
def toestel_nieuw(request, artikel_pk):
    a = get_object_or_404(Artikel, pk=artikel_pk, organisatie=request.organisatie, soort=Artikel.Soort.SERIE)
    form = ToestelForm(request.POST or None, organisatie=request.organisatie, prijzen=_prijzen(request, True),
                       initial={'locatie': a.locatie_id})
    if request.method == 'POST' and form.is_valid():
        t = form.save(commit=False)
        t.organisatie = request.organisatie
        t.artikel = a
        t.save()
        messages.success(request, f'Toestel {t} toegevoegd.')
        if 'nog_een' in request.POST:
            return redirect('inventaris:toestel_nieuw', artikel_pk=a.pk)
        return redirect(a)
    return render(request, 'core/form.html', {'form': form, 'titel': f'Nieuw toestel: {a}', 'nog_een': True,
                                              'annuleer_url': a.get_absolute_url()})


@module_vereist('inventaris', schrijven=True)
def toestellen_bulk(request, artikel_pk):
    a = get_object_or_404(Artikel, pk=artikel_pk, organisatie=request.organisatie, soort=Artikel.Soort.SERIE)
    form = ToestellenBulkForm(request.POST or None, organisatie=request.organisatie,
                              initial={'locatie': a.locatie_id})
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        sns = [s.strip() for s in d['serienummers'].splitlines() if s.strip()]
        bestaand = set(Toestel.objects.filter(organisatie=request.organisatie, serienummer__in=sns)
                       .values_list('serienummer', flat=True))
        nieuw = 0
        with transaction.atomic():
            for sn in sns:
                if sn in bestaand:
                    continue
                Toestel.objects.create(organisatie=request.organisatie, artikel=a, serienummer=sn,
                                       locatie=d['locatie'], aankoopdatum=d['aankoopdatum'])
                bestaand.add(sn)
                nieuw += 1
            for _ in range(d.get('aantal_zonder_sn') or 0):
                Toestel.objects.create(organisatie=request.organisatie, artikel=a, locatie=d['locatie'],
                                       aankoopdatum=d['aankoopdatum'])
                nieuw += 1
        messages.success(request, f'{nieuw} toestel(len) toegevoegd aan {a}.')
        return redirect(a)
    return render(request, 'core/form.html', {'form': form, 'titel': f'Meerdere toestellen toevoegen: {a}',
                                              'annuleer_url': a.get_absolute_url()})


class ToestelWijzig(OrgUpdateView):
    module = 'inventaris'
    model = Toestel
    form_class = ToestelForm

    def get_titel(self):
        return f'Toestel wijzigen: {self.object}'

    def get_form_kwargs(self):
        kw = super().get_form_kwargs()
        kw['prijzen'] = _prijzen(self.request, True)
        return kw


class ToestelVerwijder(OrgDeleteView):
    module = 'inventaris'
    model = Toestel

    def get_success_url(self):
        return self.object.artikel.get_absolute_url()


# ---------------------------------------------------------------- QR / scannen

@module_vereist('inventaris')
def qr(request, code):
    url = request.build_absolute_uri(reverse('scan', args=[code]))
    return HttpResponse(qr_svg(url), content_type='image/svg+xml')


@module_vereist('inventaris')
def labels(request, artikel_pk=None):
    if artikel_pk:
        a = get_object_or_404(Artikel, pk=artikel_pk, organisatie=request.organisatie)
        items = [(t.artikel.naam, t.serienummer, t.code) for t in a.toestellen.exclude(
            status__in=['afgeschreven', 'verloren'])] if a.is_serie else [(a.naam, '', a.code)]
    else:
        ids = request.GET.getlist('a')
        items = []
        for a in Artikel.objects.filter(organisatie=request.organisatie, pk__in=ids):
            if a.is_serie:
                items += [(a.naam, t.serienummer, t.code) for t in a.toestellen.all()]
            else:
                items.append((a.naam, '', a.code))
    labels_ = [{'naam': n, 'sn': sn, 'code': c,
                'svg': qr_svg(request.build_absolute_uri(reverse('scan', args=[c])), schaal=4)} for n, sn, c in items]
    return render(request, 'inventaris/labels.html', {'labels': labels_})


@module_vereist('inventaris')
def scan(request, code=None):
    code = code or request.GET.get('code', '')
    if code:
        artikel, toestel = zoek_code(request.organisatie, code)
        if toestel:
            return redirect(toestel)
        if artikel:
            return redirect(artikel)
        kist = zoek_kist(request.organisatie, code)
        if kist:
            return redirect(kist)
        messages.warning(request, f'Geen materiaal gevonden voor code "{code}".')
    return render(request, 'inventaris/scan.html', {'code': code})


# ---------------------------------------------------------------- categorieën & locaties

class CategorieLijst(OrgListView):
    module = 'inventaris'
    model = Categorie
    template_name = 'core/lijst_eenvoudig.html'
    extra_context = {'titel': 'Categorieën', 'kolommen': [('Naam', 'naam'), ('Icoon', 'icoon'), ('Volgorde', 'volgorde')],
                     'nieuw_url': 'inventaris:categorie_nieuw', 'wijzig_url': 'inventaris:categorie_wijzig',
                     'verwijder_url': 'inventaris:categorie_verwijder'}


class CategorieNieuw(OrgCreateView):
    module = 'inventaris'
    model = Categorie
    form_class = CategorieForm
    titel = 'Nieuwe categorie'
    success_url = reverse_lazy('inventaris:categorieen')


class CategorieWijzig(OrgUpdateView):
    module = 'inventaris'
    model = Categorie
    form_class = CategorieForm
    titel = 'Categorie wijzigen'
    success_url = reverse_lazy('inventaris:categorieen')


class CategorieVerwijder(OrgDeleteView):
    module = 'inventaris'
    model = Categorie
    success_url = reverse_lazy('inventaris:categorieen')


class LocatieLijst(OrgListView):
    module = 'inventaris'
    model = Locatie
    template_name = 'core/lijst_eenvoudig.html'
    extra_context = {'titel': 'Magazijnlocaties', 'kolommen': [('Naam', 'naam'), ('Omschrijving', 'omschrijving')],
                     'nieuw_url': 'inventaris:locatie_nieuw', 'wijzig_url': 'inventaris:locatie_wijzig',
                     'verwijder_url': 'inventaris:locatie_verwijder'}


class LocatieNieuw(OrgCreateView):
    module = 'inventaris'
    model = Locatie
    form_class = LocatieForm
    titel = 'Nieuwe magazijnlocatie'
    success_url = reverse_lazy('inventaris:locaties')


class LocatieWijzig(OrgUpdateView):
    module = 'inventaris'
    model = Locatie
    form_class = LocatieForm
    titel = 'Magazijnlocatie wijzigen'
    success_url = reverse_lazy('inventaris:locaties')


class LocatieVerwijder(OrgDeleteView):
    module = 'inventaris'
    model = Locatie
    success_url = reverse_lazy('inventaris:locaties')


# ---------------------------------------------------------------- JSON voor offertes / planning

@module_vereist('inventaris')
def artikel_zoek_json(request):
    from django.http import JsonResponse
    q = request.GET.get('q', '')
    qs = Artikel.objects.filter(organisatie=request.organisatie, actief=True)
    if q:
        qs = qs.filter(Q(naam__icontains=q) | Q(code__iexact=q) | Q(merk__icontains=q))
    toon = _prijzen(request)
    return JsonResponse({'resultaten': [
        {'id': a.pk, 'naam': a.naam, 'soort': a.soort,
         'prijs': str(a.verkoopprijs if a.is_verbruik else a.huurprijs_dag) if toon else '0'}
        for a in qs[:30]
    ]})


@module_vereist('inventaris')
def keuringen(request):
    tot = timezone.localdate() + timedelta(days=int(request.GET.get('dagen', 60)))
    toestellen = Toestel.objects.filter(organisatie=request.organisatie, volgende_keuring__lte=tot).exclude(
        status__in=['afgeschreven', 'verloren']).select_related('artikel').order_by('volgende_keuring')
    return render(request, 'inventaris/keuringen.html', {'toestellen': toestellen, 'vandaag': timezone.localdate()})


# ---------------------------------------------------------------- kisten

class KistLijst(OrgListView):
    module = 'inventaris'
    model = Kist
    template_name = 'inventaris/kist_lijst.html'
    search_fields = ('naam', 'code', 'omschrijving', 'inhoud__artikel__naam', 'inhoud__toestel__serienummer')

    def get_queryset(self):
        qs = super().get_queryset().select_related('locatie').prefetch_related(
            'inhoud', 'inhoud__artikel', 'inhoud__toestel', 'inhoud__toestel__artikel').distinct()
        if not self.request.GET.get('inactief'):
            qs = qs.filter(actief=True)
        return qs

    def get_context_data(self, **kwargs):
        from .kisten import bezet, bruikbare_inhoud
        ctx = super().get_context_data(**kwargs)
        bezette_kisten, bezette_toestellen = bezet(self.request.organisatie)
        for k in ctx['object_list']:
            k.c_bezet = k.pk in bezette_kisten
            _, k.c_problemen = bruikbare_inhoud(k, set() if k.c_bezet else bezette_toestellen)
        return ctx


class KistNieuw(OrgCreateView):
    module = 'inventaris'
    model = Kist
    form_class = KistForm
    titel = 'Nieuwe kist'
    nog_een_knop = False
    annuleer_url = reverse_lazy('inventaris:kisten')


class KistWijzig(OrgUpdateView):
    module = 'inventaris'
    model = Kist
    form_class = KistForm
    titel = 'Kist wijzigen'


class KistVerwijder(OrgDeleteView):
    module = 'inventaris'
    model = Kist
    success_url = reverse_lazy('inventaris:kisten')


def _vrije_toestellen(artikel):
    """Toestellen van een artikel die nog in geen enkele kist zitten."""
    return artikel.toestellen.exclude(status__in=['verloren', 'afgeschreven']).filter(in_kist__isnull=True) \
        .order_by('serienummer', 'pk')


def _vul_kist(kist, artikel, aantal):
    """Voegt inhoud toe. Geeft (toegevoegd, tekort) terug."""
    if artikel.is_serie:
        toestellen = list(_vrije_toestellen(artikel)[:aantal])
        for t in toestellen:
            KistInhoud.objects.create(kist=kist, artikel=artikel, toestel=t)
        return len(toestellen), aantal - len(toestellen)
    regel, nieuw = KistInhoud.objects.get_or_create(kist=kist, artikel=artikel, toestel=None,
                                                   defaults={'aantal': aantal})
    if not nieuw:
        regel.aantal += aantal
        regel.save(update_fields=['aantal'])
    return aantal, 0


@module_vereist('inventaris')
def kist_detail(request, pk):
    from .kisten import bezet, bruikbare_inhoud
    kist = get_object_or_404(Kist.objects.select_related('locatie'), pk=pk, organisatie=request.organisatie)
    kan_schrijven = mag(request.rol, 'inventaris', True)
    form = KistInhoudForm(request.POST or None, organisatie=request.organisatie)
    if request.method == 'POST':
        if not kan_schrijven:
            raise PermissionDenied
        if 'scan' in request.POST:
            artikel, toestel = zoek_code(request.organisatie, request.POST.get('code', ''))
            if toestel is None:
                messages.error(request, 'Scan of typ de code van een toestel met serienummer. Artikelen op aantal '
                                        'voeg je toe met het formulier.')
            elif KistInhoud.objects.filter(toestel=toestel).exists():
                andere = KistInhoud.objects.get(toestel=toestel).kist
                messages.error(request, f'{toestel} zit al in {andere}.')
            else:
                KistInhoud.objects.create(kist=kist, artikel=artikel, toestel=toestel)
                messages.success(request, f'{toestel} zit nu in {kist}.')
            return redirect(kist)
        if 'verwijder' in request.POST:
            KistInhoud.objects.filter(kist=kist, pk=request.POST.get('verwijder')).delete()
            messages.success(request, 'Verwijderd uit de kist.')
            return redirect(kist)
        if form.is_valid():
            artikel, aantal = form.cleaned_data['artikel'], form.cleaned_data['aantal']
            toegevoegd, tekort = _vul_kist(kist, artikel, aantal)
            if toegevoegd:
                messages.success(request, f'{toegevoegd} × {artikel} toegevoegd aan {kist}.')
            if tekort:
                messages.warning(request, f'Er {"zijn" if toegevoegd != 1 else "is"} maar {toegevoegd} toestel(len) '
                                          f'van {artikel} die nog in geen kist zitten.')
            return redirect(kist)
    bezette_kisten, bezette_toestellen = bezet(request.organisatie)
    op_bon = kist.pk in bezette_kisten
    _, problemen = bruikbare_inhoud(kist, set() if op_bon else bezette_toestellen)
    from magazijn.models import BonRegel
    laatste_bonnen = BonRegel.objects.filter(kist=kist).select_related('bon', 'bon__opdracht') \
        .order_by('-bon__datum_uit').values_list('bon__pk', 'bon__nummer', 'bon__opdracht__titel', 'bon__status',
                                                 'bon__datum_uit').distinct()[:10]
    return render(request, 'inventaris/kist_detail.html', {
        'kist': kist, 'inhoud': kist.inhoud.select_related('artikel', 'toestel'), 'form': form,
        'problemen': problemen, 'op_bon': op_bon, 'kan_schrijven': kan_schrijven,
        'bonnen': laatste_bonnen,
    })


@module_vereist('inventaris', schrijven=True)
@require_POST
def kist_kopie(request, pk):
    """Nieuwe kist met dezelfde soort inhoud (bv. MH-kist 2 naast MH-kist 1), gevuld met vrije toestellen."""
    bron = get_object_or_404(Kist, pk=pk, organisatie=request.organisatie)
    basis = re.sub(r'\s*\d+$', '', bron.naam) or bron.naam
    nr = 2
    while Kist.objects.filter(organisatie=request.organisatie, naam__iexact=f'{basis} {nr}').exists():
        nr += 1
    with transaction.atomic():
        kist = Kist.objects.create(organisatie=request.organisatie, naam=f'{basis} {nr}',
                                   omschrijving=bron.omschrijving, locatie=bron.locatie, gewicht_kg=bron.gewicht_kg)
        tekorten = []
        for artikel, aantal in bron.inhoud_per_artikel().items():
            _, tekort = _vul_kist(kist, artikel, int(aantal))
            if tekort:
                tekorten.append(f'{tekort} × {artikel}')
    messages.success(request, f'{kist} aangemaakt met dezelfde inhoud als {bron}.')
    if tekorten:
        messages.warning(request, f'Niet genoeg vrije toestellen voor: {", ".join(tekorten)}. Vul dit later aan.')
    return redirect(kist)


@module_vereist('inventaris')
def kist_labels(request):
    ids = request.GET.getlist('k')
    kisten = Kist.objects.filter(organisatie=request.organisatie)
    if ids:
        kisten = kisten.filter(pk__in=ids)
    labels_ = [{'naam': k.naam, 'info': k.samenvatting[:60], 'code': k.code,
                'svg': qr_svg(request.build_absolute_uri(reverse('scan', args=[k.code])), schaal=4)}
               for k in kisten.prefetch_related('inhoud', 'inhoud__artikel')]
    return render(request, 'inventaris/labels.html', {'labels': labels_})


@module_vereist('inventaris')
def kist_blad(request):
    """A4-blad voor op de flightcase: grote naam, eigenaar, QR-code en inhoud. Eén pagina per kist."""
    from decimal import Decimal

    from instellingen.models import Instellingen
    ids = request.GET.getlist('k')
    kisten = Kist.objects.filter(organisatie=request.organisatie).select_related('locatie').prefetch_related(
        'inhoud', 'inhoud__artikel', 'inhoud__toestel')
    if ids:
        kisten = kisten.filter(pk__in=ids)
    else:
        kisten = kisten.filter(actief=True)
    bladen = []
    for k in kisten:
        regels = {}
        for i in k.inhoud.all():
            x = regels.setdefault(i.artikel.pk, {'artikel': i.artikel, 'aantal': 0, 'sn': []})
            if i.toestel_id:
                x['aantal'] += 1
                x['sn'].append(i.toestel.serienummer or i.toestel.code)
            else:
                x['aantal'] += i.aantal
        gewicht = k.gewicht_kg or Decimal('0')
        volledig = True
        for x in regels.values():
            if x['artikel'].gewicht_kg:
                gewicht += x['artikel'].gewicht_kg * x['aantal']
            else:
                volledig = False
        bladen.append({'kist': k, 'regels': list(regels.values()), 'gewicht': gewicht if gewicht else None,
                       'gewicht_volledig': volledig,
                       'svg': qr_svg(request.build_absolute_uri(reverse('scan', args=[k.code])), schaal=10)})
    return render(request, 'inventaris/kist_blad.html', {
        'bladen': bladen, 'inst': Instellingen.voor(request.organisatie),
        'liggend': request.GET.get('richting', 'liggend') != 'staand',
        'zonder_sn': request.GET.get('sn') == '0',
    })
