import math
from datetime import timedelta

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.mixins import OrgDeleteView, OrgListView, module_vereist
from core.utils import pdf_response, volgend_nummer
from instellingen.models import Instellingen
from inventaris.models import Artikel
from klanten.models import Klant
from personeel.models import Functie
from planning.beschikbaarheid import beschikbaar
from planning.models import CrewToewijzing, Opdracht, Reservering

from .forms import OfferteForm, RegelFormSet
from .models import Offerte


class OfferteLijst(OrgListView):
    module = 'offertes'
    model = Offerte
    template_name = 'offertes/lijst.html'
    search_fields = ('nummer', 'titel', 'klant__naam', 'octopus_nummer')

    def get_queryset(self):
        qs = super().get_queryset().select_related('klant').prefetch_related('regels')
        status = self.request.GET.get('status', 'open')
        if status == 'open':
            qs = qs.filter(status__in=['concept', 'verzonden'])
        elif status:
            qs = qs.filter(status=status)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['statussen'] = Offerte.Status.choices
        ctx['status'] = self.request.GET.get('status', 'open')
        return ctx


def _hulpdata(org):
    artikelen = {
        a.pk: {'naam': a.naam, 'prijs': str(a.verkoopprijs if a.is_verbruik else a.huurprijs_dag),
               'soort': 'verbruik' if a.is_verbruik else 'materiaal'}
        for a in Artikel.objects.filter(organisatie=org, actief=True)
    }
    functies = {f.pk: {'naam': f.naam, 'prijs': str(f.dagprijs)} for f in Functie.objects.filter(organisatie=org)}
    return {'artikelen': artikelen, 'functies': functies}


@module_vereist('offertes', schrijven=True)
def offerte_form(request, pk=None):
    org = request.organisatie
    offerte = get_object_or_404(Offerte, pk=pk, organisatie=org) if pk else None
    if offerte and offerte.is_getekend:
        messages.error(request, f'Offerte {offerte.nummer} is door de klant ondertekend en kan niet meer gewijzigd '
                                f'worden. Dupliceer ze om een nieuwe versie te maken.')
        return redirect(offerte)
    if offerte and offerte.status == Offerte.Status.OMGEZET:
        messages.warning(request, 'Deze offerte is al omgezet naar een opdracht. Wijzigingen worden niet '
                                  'automatisch doorgevoerd in de opdracht.')
    initial = {}
    if not offerte:
        initial['geldig_tot'] = timezone.localdate() + timedelta(
            days=Instellingen.voor(org).offerte_geldigheid_dagen)
    if not offerte and request.GET.get('klant'):
        k = Klant.objects.filter(organisatie=org, pk=request.GET['klant']).first()
        if k:
            initial.update({'klant': k.pk, 'korting_pct': k.standaard_korting})
    form = OfferteForm(request.POST or None, instance=offerte, organisatie=org, initial=initial)
    formset = RegelFormSet(request.POST or None, instance=offerte or Offerte(), prefix='regels',
                           form_kwargs={'organisatie': org})
    if request.method == 'POST' and form.is_valid() and formset.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            if not obj.pk:
                obj.organisatie = org
                obj.nummer = volgend_nummer(Offerte, org, org.prefix_offerte)
                obj.opgemaakt_door = request.user
            obj.save()
            formset.instance = obj
            regels = formset.save(commit=False)
            for r in formset.deleted_objects:
                r.delete()
            for r in regels:
                r.offerte = obj
                r.save()
        messages.success(request, f'Offerte {obj.nummer} opgeslagen.')
        if 'bewaar_blijf' in request.POST:
            return redirect('offertes:wijzig', pk=obj.pk)
        return redirect(obj)
    return render(request, 'offertes/form.html', {
        'form': form, 'formset': formset, 'offerte': offerte, 'hulpdata': _hulpdata(org),
        'titel': f'Offerte {offerte.nummer} wijzigen' if offerte else 'Nieuwe offerte',
    })


def _beschikbaarheid_regels(offerte):
    """Controleert per materiaalregel of het materiaal vrij is in de offerteperiode."""
    res = {}
    if not (offerte.opbouw_start and offerte.afbraak_einde):
        return res
    nodig = {}
    for r in offerte.regels.all():
        if r.artikel_id:
            nodig[r.artikel_id] = nodig.get(r.artikel_id, 0) + math.ceil(r.aantal)
    for artikel in Artikel.objects.filter(pk__in=nodig):
        vrij = beschikbaar(artikel, offerte.opbouw_start, offerte.afbraak_einde, exclude_opdracht=offerte.opdracht)
        res[artikel.pk] = {'vrij': max(vrij, 0), 'tekort': nodig[artikel.pk] > vrij}
    return res


@module_vereist('offertes')
def offerte_detail(request, pk):
    o = get_object_or_404(Offerte.objects.select_related('klant', 'contactpersoon', 'opdracht'), pk=pk,
                          organisatie=request.organisatie)
    regels = list(o.regels.select_related('artikel', 'functie'))
    besch = _beschikbaarheid_regels(o)
    for r in regels:
        r.c_besch = besch.get(r.artikel_id)
    from .online import _ontvanger, link_voor
    return render(request, 'offertes/detail.html', {
        'o': o, 'regels': regels, 't': o.totalen(), 'statussen': Offerte.Status.choices,
        'heeft_tekort': any(v['tekort'] for v in besch.values()),
        'online_link': link_voor(request, o) if o.teken_token else '',
        'mail_naar': _ontvanger(o),
        'gewijzigd_na_tekenen': o.is_getekend and o.getekende_versie != o.versie(),
    })


@module_vereist('offertes')
def offerte_pdf(request, pk):
    o = get_object_or_404(Offerte.objects.select_related('klant', 'contactpersoon'), pk=pk,
                          organisatie=request.organisatie)
    regels = o.regels.select_related('artikel', 'functie')
    groepen = {}
    for r in regels:
        groepen.setdefault(r.get_soort_display(), []).append(r)
    return pdf_response('offertes/pdf.html', {'o': o, 'groepen': groepen, 't': o.totalen(),
                                              'org': request.organisatie,
                                              'inst': Instellingen.voor(request.organisatie)},
                        f'Offerte_{o.nummer}.pdf', request, download='download' in request.GET)


@module_vereist('offertes', schrijven=True)
@require_POST
def offerte_status(request, pk):
    o = get_object_or_404(Offerte, pk=pk, organisatie=request.organisatie)
    nieuw = request.POST.get('status')
    if nieuw in Offerte.Status.values and nieuw != Offerte.Status.OMGEZET:
        o.status = nieuw
        o.save(update_fields=['status'])
        messages.success(request, f'Status gewijzigd naar {o.get_status_display()}.')
    return redirect(o)


@module_vereist('offertes', schrijven=True)
@require_POST
def offerte_dupliceer(request, pk):
    o = get_object_or_404(Offerte, pk=pk, organisatie=request.organisatie)
    regels = list(o.regels.all())
    o.pk = o.id = None
    o.nummer = volgend_nummer(Offerte, request.organisatie, request.organisatie.prefix_offerte)
    o.status = Offerte.Status.CONCEPT
    o.opdracht = None
    o.octopus_nummer = ''
    o.datum = timezone.localdate()
    o.geldig_tot = o.datum + timedelta(days=Instellingen.voor(request.organisatie).offerte_geldigheid_dagen)
    o.titel = f'{o.titel} (kopie)'
    o.opgemaakt_door = request.user
    # een kopie is nog niet verstuurd of getekend
    o.teken_token = o.link_aangemaakt = o.bekeken_op = o.getekend_op = o.getekend_ip = o.getekend_pdf = None
    o.getekend_naam = o.getekend_email = o.handtekening = o.getekende_versie = o.klant_reactie = ''
    o.save()
    for r in regels:
        r.pk = r.id = None
        r.offerte = o
        r.save()
    messages.success(request, f'Offerte gedupliceerd als {o.nummer}.')
    return redirect('offertes:wijzig', pk=o.pk)


@module_vereist('offertes', schrijven=True)
@require_POST
def offerte_omzetten(request, pk):
    o = get_object_or_404(Offerte, pk=pk, organisatie=request.organisatie)
    if o.opdracht_id:
        messages.info(request, 'Deze offerte werd al omgezet.')
        return redirect(o.opdracht)
    if not (o.opbouw_start and o.afbraak_einde):
        messages.error(request, 'Vul eerst de start (opbouw/ophaling) en het einde (afbraak/terugbrengen) in.')
        return redirect('offertes:wijzig', pk=o.pk)
    org = request.organisatie
    with transaction.atomic():
        opdracht = Opdracht.objects.create(
            organisatie=org, nummer=volgend_nummer(Opdracht, org, org.prefix_opdracht), titel=o.titel,
            klant=o.klant, contactpersoon=o.contactpersoon, type=o.type, status=Opdracht.Status.BEVESTIGD,
            locatie_naam=o.locatie_naam, locatie_adres=o.locatie_adres, opbouw_start=o.opbouw_start,
            event_start=o.event_start, event_einde=o.event_einde, afbraak_einde=o.afbraak_einde,
            projectleider=request.user, opmerkingen=o.opmerkingen,
            interne_notities=f'Aangemaakt vanuit offerte {o.nummer}.',
        )
        materiaal = {}
        for r in o.regels.select_related('artikel', 'functie'):
            if r.artikel_id:
                materiaal[r.artikel] = materiaal.get(r.artikel, 0) + math.ceil(r.aantal)
            elif r.soort == 'personeel':
                for _ in range(max(int(r.aantal), 1)):
                    CrewToewijzing.objects.create(opdracht=opdracht, functie=r.functie, start=o.opbouw_start,
                                                  einde=o.afbraak_einde, opmerking=r.omschrijving[:200])
        for artikel, aantal in materiaal.items():
            Reservering.objects.create(opdracht=opdracht, artikel=artikel, aantal=aantal)
        o.opdracht = opdracht
        o.status = Offerte.Status.OMGEZET
        o.save(update_fields=['opdracht', 'status'])
        # tekort uit eigen voorraad komt automatisch op de inhuurlijst
        from planning.beschikbaarheid import controleer_opdracht
        for r, vrij in controleer_opdracht(opdracht):
            if r.artikel.is_verbruik:
                messages.warning(request, f'Let op: {r.aantal} {r.artikel.eenheid} {r.artikel} nodig, '
                                          f'slechts {vrij} in voorraad.')
                continue
            r.aantal_extern += r.aantal_eigen - vrij
            r.save(update_fields=['aantal_extern'])
            messages.warning(request, f'{r.artikel}: slechts {vrij} van de {r.aantal} beschikbaar. De overige '
                                      f'{r.aantal_extern} staan op de lijst om extern in te huren.')
    messages.success(request, f'Offerte omgezet naar opdracht {opdracht.nummer}. Open crewposities moeten nog '
                              f'ingevuld worden.')
    return redirect(opdracht)


class OfferteVerwijder(OrgDeleteView):
    module = 'offertes'
    model = Offerte
    success_url = reverse_lazy('offertes:lijst')
