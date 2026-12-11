from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from django.views.decorators.http import require_POST

from accounts.rollen import alleen_eigen, mag
from core.mixins import OrgCreateView, OrgDeleteView, OrgListView, OrgUpdateView, module_vereist
from core.utils import veilige_volgende, volgend_nummer
from instellingen.models import Instellingen
from inventaris.models import Artikel

from .beschikbaarheid import beschikbaar, controleer_opdracht
from .forms import CrewForm, InhuurForm, OpdrachtForm, ReserveringForm
from .models import ACTIEVE_STATUSSEN, CrewToewijzing, Opdracht, Reservering

STATUS_KLEUR = {'optie': '#d4a017', 'bevestigd': '#2fbf71', 'lopend': '#2b9fd6',
                'afgerond': '#6c757d', 'geannuleerd': '#a33'}


def _opdrachten_voor(request):
    qs = Opdracht.objects.filter(organisatie=request.organisatie)
    if alleen_eigen(request.rol):
        qs = qs.filter(toewijzingen__medewerker__gebruiker=request.user).distinct()
    return qs


def _check_tekorten(request, opdracht):
    tekorten = controleer_opdracht(opdracht)
    for r, vrij in tekorten:
        messages.error(request, f'Overboeking: {r.aantal_eigen} × {r.artikel} uit eigen voorraad nodig, maar slechts '
                                f'{vrij} beschikbaar. Pas de reservering aan of huur het tekort extern in.')
    return tekorten


# ---------------------------------------------------------------- kalender

@module_vereist('planning')
def kalender(request):
    return render(request, 'planning/kalender.html')


@module_vereist('planning')
def kalender_json(request):
    start = parse_datetime(request.GET.get('start', '')) or timezone.now() - timedelta(days=31)
    einde = parse_datetime(request.GET.get('end', '')) or timezone.now() + timedelta(days=62)
    qs = _opdrachten_voor(request).filter(opbouw_start__lt=einde, afbraak_einde__gt=start).select_related('klant')
    if not request.GET.get('geannuleerd'):
        qs = qs.exclude(status='geannuleerd')
    events = []
    for o in qs:
        kleur = STATUS_KLEUR.get(o.status, '#6c757d')
        url = reverse('planning:opdracht_detail', args=[o.pk])
        basis = {'url': url, 'color': kleur, 'extendedProps': {
            'klant': str(o.klant), 'status': o.get_status_display(), 'type': o.get_type_display(),
            'locatie': o.locatie_naam}}
        titel = f'{o.titel} – {o.klant}'
        if o.event_start and o.event_einde:
            if o.event_start > o.opbouw_start:
                events.append({**basis, 'title': f'Opbouw: {titel}', 'start': o.opbouw_start.isoformat(),
                               'end': o.event_start.isoformat(), 'classNames': ['fc-opbouw']})
            events.append({**basis, 'title': titel, 'start': o.event_start.isoformat(),
                           'end': o.event_einde.isoformat()})
            if o.afbraak_einde > o.event_einde:
                events.append({**basis, 'title': f'Afbraak: {titel}', 'start': o.event_einde.isoformat(),
                               'end': o.afbraak_einde.isoformat(), 'classNames': ['fc-opbouw']})
        else:
            prefix = 'Verhuur: ' if o.type == 'verhuur' else ''
            events.append({**basis, 'title': prefix + titel, 'start': o.opbouw_start.isoformat(),
                           'end': o.afbraak_einde.isoformat()})
    return JsonResponse(events, safe=False)


# ---------------------------------------------------------------- opdrachten

class OpdrachtLijst(OrgListView):
    module = 'planning'
    model = Opdracht
    template_name = 'planning/lijst.html'
    search_fields = ('nummer', 'titel', 'klant__naam', 'locatie_naam')

    def get_queryset(self):
        qs = super().get_queryset().select_related('klant')
        if alleen_eigen(self.request.rol):
            qs = qs.filter(toewijzingen__medewerker__gebruiker=self.request.user).distinct()
        g = self.request.GET
        if g.get('status'):
            qs = qs.filter(status=g['status'])
        if g.get('type'):
            qs = qs.filter(type=g['type'])
        if g.get('facturatie'):
            qs = qs.filter(facturatie=g['facturatie'])
        periode = g.get('periode', 'komend')
        nu = timezone.now()
        if periode == 'komend':
            qs = qs.filter(afbraak_einde__gte=nu).order_by('opbouw_start')
        elif periode == 'voorbij':
            qs = qs.filter(afbraak_einde__lt=nu)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Opdracht.Status.choices
        ctx['facturatie_keuzes'] = Opdracht.Facturatie.choices
        ctx['periode'] = self.request.GET.get('periode', 'komend')
        return ctx


@module_vereist('planning')
def opdracht_detail(request, pk):
    o = get_object_or_404(_opdrachten_voor(request).select_related('klant', 'contactpersoon', 'projectleider'), pk=pk)
    freelancer = alleen_eigen(request.rol)
    materiaal = o.materiaal_status()
    tekort_ids = {r.pk: vrij for r, vrij in controleer_opdracht(o)}
    for x in materiaal:
        r = x['reservering']
        x['tekort'] = r is not None and r.pk in tekort_ids
        x['vrij'] = tekort_ids.get(r.pk) if r else None
    if not freelancer:
        from inventaris.kisten import kisten_hint
        hint = kisten_hint(request.organisatie, {x['artikel']: x['reservering'].aantal_eigen for x in materiaal
                                                 if x['reservering'] and not x['artikel'].is_verbruik})
        for x in materiaal:
            x['kisten'] = hint.get(x['artikel'].pk, [])
    toewijzingen = list(o.toewijzingen.select_related('medewerker', 'functie'))
    for t in toewijzingen:
        t.c_conflicten = t.medewerker.conflicten(t.start, t.einde, exclude_toewijzing=t) if t.medewerker else []
    ctx = {
        'o': o,
        'materiaal': materiaal,
        'n_reserveringen': sum(1 for x in materiaal if x['reservering']),
        'totaal_buiten': sum(x['buiten'] for x in materiaal),
        'totaal_te_leveren': sum(x['nog_te_leveren'] for x in materiaal if not x['artikel'].is_verbruik),
        'toewijzingen': toewijzingen,
        'bonnen': o.uitleverbonnen.all(),
        'buiten': o.materiaal_buiten(),
        'schade': o.schademeldingen.select_related('artikel', 'toestel'),
        'ontbrekend': o.ontbrekend.select_related('artikel', 'toestel'),
        'res_form': ReserveringForm(organisatie=request.organisatie, opdracht=o),
        'statussen': Opdracht.Status.choices,
        'freelancer': freelancer,
        'kan_schrijven': mag(request.rol, 'planning', True),
        'kan_bonnen': mag(request.rol, 'uitleverbonnen', True),
        'offerte': getattr(o, 'offerte', None) if not freelancer else None,
        'toon_kost': mag(request.rol, 'prijzen'),
    }
    return render(request, 'planning/detail.html', ctx)


class OpdrachtNieuw(OrgCreateView):
    module = 'planning'
    model = Opdracht
    form_class = OpdrachtForm
    template_name = 'planning/opdracht_form.html'
    titel = 'Nieuwe opdracht'
    nog_een_knop = False  # na een nieuwe opdracht wil je meteen materiaal en crew toevoegen

    def get_initial(self):
        init = super().get_initial()
        g = self.request.GET
        if g.get('klant'):
            init['klant'] = g['klant']
        if g.get('datum'):
            try:
                d = timezone.datetime.strptime(g['datum'][:10], '%Y-%m-%d')
                inst = Instellingen.voor(self.request.organisatie)
                init['opbouw_start'] = d.replace(hour=inst.opbouw_uur.hour, minute=inst.opbouw_uur.minute)
                init['afbraak_einde'] = d.replace(hour=inst.afbraak_uur.hour, minute=inst.afbraak_uur.minute)
            except ValueError:
                pass
        init['projectleider'] = self.request.user.pk
        return init

    def form_valid(self, form):
        form.instance.nummer = volgend_nummer(Opdracht, self.request.organisatie,
                                              self.request.organisatie.prefix_opdracht)
        return super().form_valid(form)


class OpdrachtWijzig(OrgUpdateView):
    module = 'planning'
    model = Opdracht
    form_class = OpdrachtForm
    template_name = 'planning/opdracht_form.html'

    def get_titel(self):
        return f'Opdracht wijzigen: {self.object}'

    def form_valid(self, form):
        with transaction.atomic():
            self.object = form.save()
            tekorten = controleer_opdracht(self.object)
            blokkeer = Instellingen.voor(self.request.organisatie).blokkeer_tekort
            if tekorten and blokkeer:
                transaction.set_rollback(True)
        if tekorten and not blokkeer:
            for r, vrij in tekorten:
                messages.warning(self.request, f'Let op, overboeking: {r.aantal_eigen} × {r.artikel} nodig, '
                                               f'slechts {vrij} beschikbaar.')
        elif tekorten:
            for r, vrij in tekorten:
                form.add_error(None, f'Overboeking: {r.aantal_eigen} × {r.artikel} uit eigen voorraad nodig, maar in '
                                     f'de nieuwe periode zijn er slechts {vrij} beschikbaar. Pas eerst de reservering '
                                     f'aan of huur het tekort extern in.')
            return self.form_invalid(form)
        messages.success(self.request, f'"{self.object}" werd opgeslagen.')
        return redirect(self.object)


class OpdrachtVerwijder(OrgDeleteView):
    module = 'planning'
    model = Opdracht
    success_url = reverse_lazy('planning:lijst')


@module_vereist('planning', schrijven=True)
@require_POST
def opdracht_status(request, pk):
    o = get_object_or_404(Opdracht, pk=pk, organisatie=request.organisatie)
    nieuw = request.POST.get('status')
    if nieuw not in Opdracht.Status.values:
        return redirect(o)
    oud = o.status
    with transaction.atomic():
        o.status = nieuw
        o.save(update_fields=['status'])
        if (nieuw in ACTIEVE_STATUSSEN and oud not in ACTIEVE_STATUSSEN and _check_tekorten(request, o)
                and Instellingen.voor(request.organisatie).blokkeer_tekort):
            transaction.set_rollback(True)
            o.status = oud
            messages.error(request, 'Status niet gewijzigd: los eerst de overboekingen op.')
            return redirect(o)
    messages.success(request, f'Status gewijzigd naar {o.get_status_display()}.')
    return redirect(o)


@module_vereist('planning', schrijven=True)
@require_POST
def opdracht_kopieer(request, pk):
    o = get_object_or_404(Opdracht, pk=pk, organisatie=request.organisatie)
    reserveringen = list(o.reserveringen.all())
    o.pk = None
    o.id = None
    o.nummer = volgend_nummer(Opdracht, request.organisatie, request.organisatie.prefix_opdracht)
    o.titel = f'{o.titel} (kopie)'
    o.status = Opdracht.Status.OPTIE
    o.facturatie = Opdracht.Facturatie.TE_FACTUREREN
    o.octopus_factuurnummer = ''
    o.save()
    for r in reserveringen:
        Reservering.objects.create(opdracht=o, artikel=r.artikel, aantal=r.aantal, aantal_extern=r.aantal_extern,
                                   opmerking=r.opmerking)
    messages.success(request, 'Opdracht gekopieerd als optie. Pas de data aan en controleer de beschikbaarheid.')
    return redirect('planning:opdracht_wijzig', pk=o.pk)


# ---------------------------------------------------------------- reserveringen

@module_vereist('planning', schrijven=True)
def reservering_nieuw(request, pk):
    o = get_object_or_404(Opdracht, pk=pk, organisatie=request.organisatie)
    form = ReserveringForm(request.POST or None, organisatie=request.organisatie, opdracht=o)
    if request.method == 'POST':
        if form.is_valid():
            d = form.cleaned_data
            bestaand = o.reserveringen.filter(artikel=d['artikel']).first()
            if bestaand:
                bestaand.aantal += d['aantal']
                bestaand.aantal_extern += d['aantal_extern']
                bestaand.save()
            else:
                r = form.save(commit=False)
                r.opdracht = o
                r.save()
            if form.waarschuwing:
                messages.warning(request, form.waarschuwing)
            if d['aantal_extern']:
                messages.success(request, f'{d["aantal"]} × {d["artikel"]} gereserveerd, waarvan {d["aantal_extern"]} '
                                          f'extern in te huren (staat op de inhuurlijst).')
            else:
                messages.success(request, f'{d["aantal"]} × {d["artikel"]} gereserveerd.')
        else:
            for fout in form.non_field_errors():
                messages.error(request, fout)
            for veld, fouten in form.errors.items():
                if veld != '__all__':
                    messages.error(request, f'{form.fields[veld].label}: {fouten[0]}')
    return redirect(reverse('planning:opdracht_detail', args=[o.pk]) + '#materiaal')


@module_vereist('planning', schrijven=True)
def reservering_wijzig(request, pk):
    r = get_object_or_404(Reservering, pk=pk, opdracht__organisatie=request.organisatie)
    form = ReserveringForm(request.POST or None, instance=r, organisatie=request.organisatie, opdracht=r.opdracht)
    if request.method == 'POST' and form.is_valid():
        form.save()
        if form.waarschuwing:
            messages.warning(request, form.waarschuwing)
        messages.success(request, 'Reservering aangepast.')
        return redirect(reverse('planning:opdracht_detail', args=[r.opdracht_id]) + '#materiaal')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Reservering – {r.opdracht}',
                                              'annuleer_url': r.opdracht.get_absolute_url()})


@module_vereist('planning', schrijven=True)
@require_POST
def reservering_verwijder(request, pk):
    r = get_object_or_404(Reservering, pk=pk, opdracht__organisatie=request.organisatie)
    r.delete()
    messages.success(request, f'Reservering {r} verwijderd.')
    return redirect(reverse('planning:opdracht_detail', args=[r.opdracht_id]) + '#materiaal')


@module_vereist('planning')
def beschikbaar_json(request):
    artikel = get_object_or_404(Artikel, pk=request.GET.get('artikel'), organisatie=request.organisatie)
    o = Opdracht.objects.filter(pk=request.GET.get('opdracht'), organisatie=request.organisatie).first()
    if o:
        start, einde = o.opbouw_start, o.afbraak_einde
    else:
        start = parse_datetime(request.GET.get('start', '')) or timezone.now()
        einde = parse_datetime(request.GET.get('einde', '')) or start + timedelta(days=1)
        if timezone.is_naive(start):
            start = timezone.make_aware(start)
        if timezone.is_naive(einde):
            einde = timezone.make_aware(einde)
    vrij = beschikbaar(artikel, start, einde, exclude_opdracht=o)
    if o and not artikel.is_verbruik:
        vrij -= sum(r.aantal_eigen for r in o.reserveringen.filter(artikel=artikel))
    elif o:
        vrij -= sum(r.aantal for r in o.reserveringen.filter(artikel=artikel))
    return JsonResponse({'artikel': str(artikel), 'beschikbaar': max(vrij, 0), 'totaal': artikel.inzetbaar_aantal(),
                         'eenheid': artikel.eenheid, 'verbruik': artikel.is_verbruik})


# ---------------------------------------------------------------- externe inhuur

def _mag_inhuur_wijzigen(rol):
    return mag(rol, 'planning', True) or mag(rol, 'magazijn', True)


@module_vereist('planning')
def inhuur_lijst(request):
    if alleen_eigen(request.rol):
        raise PermissionDenied
    qs = Reservering.objects.filter(opdracht__organisatie=request.organisatie, aantal_extern__gt=0).select_related(
        'opdracht', 'opdracht__klant', 'artikel').order_by('opdracht__opbouw_start', 'artikel__naam')
    status = request.GET.get('status', 'open')
    if status == 'open':
        qs = qs.exclude(inhuur_status='teruggebracht').exclude(opdracht__status='geannuleerd')
    elif status:
        qs = qs.filter(inhuur_status=status)
    rijen = list(qs)
    for r in rijen:
        r.c_form = InhuurForm(instance=r, prefix=f'i{r.pk}')
        for naam, veld in r.c_form.fields.items():
            veld.widget.attrs.update({'form': f'inh{r.pk}', 'class': 'form-select form-select-sm' if naam == 'inhuur_status'
                                      else 'form-control form-control-sm'})
    return render(request, 'planning/inhuur.html', {
        'rijen': rijen, 'status': status, 'statussen': Reservering.InhuurStatus.choices,
        'kan_wijzigen': _mag_inhuur_wijzigen(request.rol), 'toon_kost': mag(request.rol, 'prijzen'),
    })


@module_vereist('planning')
@require_POST
def inhuur_wijzig(request, pk):
    if not _mag_inhuur_wijzigen(request.rol):
        raise PermissionDenied
    r = get_object_or_404(Reservering, pk=pk, opdracht__organisatie=request.organisatie, aantal_extern__gt=0)
    oude_kost = r.inhuur_kost
    form = InhuurForm(request.POST, instance=r, prefix=f'i{r.pk}')
    if form.is_valid():
        r = form.save(commit=False)
        if not mag(request.rol, 'prijzen'):
            r.inhuur_kost = oude_kost
        r.save()
        messages.success(request, f'Inhuur bijgewerkt: {r.aantal_extern} × {r.artikel} ({r.get_inhuur_status_display()}).')
    else:
        messages.error(request, 'Ongeldige invoer bij de inhuur.')
    return redirect(veilige_volgende(request, reverse('planning:inhuur')))


# ---------------------------------------------------------------- crew

@module_vereist('planning', schrijven=True)
def crew_form(request, opdracht_pk, pk=None):
    o = get_object_or_404(Opdracht, pk=opdracht_pk, organisatie=request.organisatie)
    t = get_object_or_404(CrewToewijzing, pk=pk, opdracht=o) if pk else None
    form = CrewForm(request.POST or None, instance=t, organisatie=request.organisatie, opdracht=o)
    if not mag(request.rol, 'prijzen', True):
        form.fields.pop('dagprijs', None)
    if request.method == 'POST' and form.is_valid():
        t = form.save(commit=False)
        t.opdracht = o
        t.save()
        messages.success(request, f'Crew opgeslagen: {t}.')
        if 'nog_een' in request.POST:
            return redirect('planning:crew_nieuw', opdracht_pk=o.pk)
        return redirect(reverse('planning:opdracht_detail', args=[o.pk]) + '#crew')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Crew – {o}', 'nog_een': not pk,
                                              'annuleer_url': o.get_absolute_url()})


@module_vereist('planning', schrijven=True)
@require_POST
def crew_verwijder(request, pk):
    t = get_object_or_404(CrewToewijzing, pk=pk, opdracht__organisatie=request.organisatie)
    t.delete()
    messages.success(request, 'Crewlid verwijderd van de opdracht.')
    return redirect(reverse('planning:opdracht_detail', args=[t.opdracht_id]) + '#crew')


@module_vereist('planning')
@require_POST
def crew_bevestig(request, pk):
    """Freelancer/medewerker bevestigt zijn eigen inplanning."""
    t = get_object_or_404(CrewToewijzing, pk=pk, opdracht__organisatie=request.organisatie)
    if not (mag(request.rol, 'planning', True) or (t.medewerker and t.medewerker.gebruiker == request.user)):
        raise PermissionDenied
    t.bevestigd = True
    t.save(update_fields=['bevestigd'])
    messages.success(request, 'Inplanning bevestigd.')
    return redirect(veilige_volgende(request, t.opdracht.get_absolute_url()))


@module_vereist('planning')
def mijn_planning(request):
    from personeel.models import Medewerker
    m = Medewerker.objects.filter(organisatie=request.organisatie, gebruiker=request.user).first()
    toewijzingen = []
    if m:
        toewijzingen = m.toewijzingen.filter(einde__gte=timezone.now() - timedelta(days=1)).exclude(
            opdracht__status='geannuleerd').select_related('opdracht', 'opdracht__klant', 'functie')
    return render(request, 'planning/mijn_planning.html', {'medewerker': m, 'toewijzingen': toewijzingen})
