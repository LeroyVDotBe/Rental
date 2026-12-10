from django.contrib import messages
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy

from core.mixins import OrgCreateView, OrgDeleteView, OrgListView, OrgUpdateView, module_vereist

from .forms import ContactpersoonForm, KlantForm
from .models import Contactpersoon, Klant


class KlantLijst(OrgListView):
    module = 'klanten'
    model = Klant
    template_name = 'klanten/lijst.html'
    search_fields = ('naam', 'email', 'gemeente', 'btw_nummer', 'contactpersonen__naam', 'octopus_klantcode')

    def get_queryset(self):
        qs = super().get_queryset().annotate(n_opdrachten=Count('opdrachten', distinct=True)).distinct().order_by('naam')
        if self.request.GET.get('type'):
            qs = qs.filter(type=self.request.GET['type'])
        if not self.request.GET.get('inactief'):
            qs = qs.filter(actief=True)
        return qs


@module_vereist('klanten')
def klant_detail(request, pk):
    k = get_object_or_404(Klant, pk=pk, organisatie=request.organisatie)
    from magazijn.models import Schademelding, Uitleverbon
    opdrachten = k.opdrachten.order_by('-opbouw_start')
    offertes = k.offertes.order_by('-datum')
    omzet = sum((o.totaal_excl for o in offertes if o.status in ('aanvaard', 'omgezet')), 0)
    ctx = {
        'klant': k,
        'contactpersonen': k.contactpersonen.all(),
        'opdrachten': opdrachten,
        'offertes': offertes,
        'bonnen': Uitleverbon.objects.filter(opdracht__klant=k).select_related('opdracht')[:30],
        'schade': Schademelding.objects.filter(opdracht__klant=k).select_related('artikel', 'toestel'),
        'omzet_offertes': omzet,
    }
    return render(request, 'klanten/detail.html', ctx)


class KlantNieuw(OrgCreateView):
    module = 'klanten'
    model = Klant
    form_class = KlantForm
    titel = 'Nieuwe klant'


class KlantWijzig(OrgUpdateView):
    module = 'klanten'
    model = Klant
    form_class = KlantForm

    def get_titel(self):
        return f'Klant wijzigen: {self.object}'


class KlantVerwijder(OrgDeleteView):
    module = 'klanten'
    model = Klant
    success_url = reverse_lazy('klanten:lijst')


@module_vereist('klanten', schrijven=True)
def contact_form(request, klant_pk, pk=None):
    k = get_object_or_404(Klant, pk=klant_pk, organisatie=request.organisatie)
    c = get_object_or_404(Contactpersoon, pk=pk, klant=k) if pk else None
    form = ContactpersoonForm(request.POST or None, instance=c, organisatie=request.organisatie)
    if request.method == 'POST' and form.is_valid():
        c = form.save(commit=False)
        c.klant = k
        c.save()
        if c.hoofdcontact:
            k.contactpersonen.exclude(pk=c.pk).update(hoofdcontact=False)
        messages.success(request, 'Contactpersoon opgeslagen.')
        return redirect(k)
    return render(request, 'core/form.html', {
        'form': form, 'titel': f'Contactpersoon – {k}', 'annuleer_url': k.get_absolute_url()})


@module_vereist('klanten', schrijven=True)
def contact_verwijder(request, klant_pk, pk):
    c = get_object_or_404(Contactpersoon, pk=pk, klant__pk=klant_pk, klant__organisatie=request.organisatie)
    if request.method == 'POST':
        c.delete()
        messages.success(request, 'Contactpersoon verwijderd.')
        return redirect(c.klant)
    return render(request, 'core/confirm_delete.html', {'object': c})


@module_vereist('planning')
def contactpersonen_json(request, klant_pk):
    k = get_object_or_404(Klant, pk=klant_pk, organisatie=request.organisatie)
    return JsonResponse({
        'contactpersonen': [{'id': c.pk, 'naam': str(c)} for c in k.contactpersonen.all()],
        'btw': k.standaard_btw, 'korting': str(k.standaard_korting),
        'adres': ', '.join(k.adres_regels[:2]),
    })
