from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone

from accounts.models import Rol
from accounts.rollen import mag
from core.mixins import OrgCreateView, OrgDeleteView, OrgListView, OrgUpdateView, module_vereist

from .forms import AfwezigheidForm, FunctieForm, MedewerkerForm
from .models import Afwezigheid, Functie, Medewerker


class MedewerkerLijst(OrgListView):
    module = 'personeel'
    model = Medewerker
    template_name = 'personeel/lijst.html'
    search_fields = ('voornaam', 'achternaam', 'email', 'functies__naam')

    def get_queryset(self):
        qs = super().get_queryset().prefetch_related('functies').distinct()
        if self.request.GET.get('type'):
            qs = qs.filter(type=self.request.GET['type'])
        if not self.request.GET.get('inactief'):
            qs = qs.filter(actief=True)
        return qs


@module_vereist('personeel')
def medewerker_detail(request, pk):
    m = get_object_or_404(Medewerker, pk=pk, organisatie=request.organisatie)
    nu = timezone.now()
    ctx = {
        'm': m,
        'komend': m.toewijzingen.filter(einde__gte=nu).select_related('opdracht', 'functie'),
        'verleden': m.toewijzingen.filter(einde__lt=nu).select_related('opdracht', 'functie').order_by('-start')[:20],
        'afwezigheden': m.afwezigheden.filter(einde__gte=timezone.localdate()),
    }
    if mag(request.rol, 'personeel', True):
        from planning.agenda import feed_links
        ctx['agenda_url'], ctx['agenda_webcal'] = feed_links(request, m.agenda_token)
        ctx['toon_agenda'] = True
    return render(request, 'personeel/detail.html', ctx)


class MedewerkerNieuw(OrgCreateView):
    prijsvelden = ('dagprijs',)
    nog_een_overnemen = ('type',)
    module = 'personeel'
    model = Medewerker
    form_class = MedewerkerForm
    titel = 'Nieuwe medewerker / freelancer'


class MedewerkerWijzig(OrgUpdateView):
    prijsvelden = ('dagprijs',)
    module = 'personeel'
    model = Medewerker
    form_class = MedewerkerForm

    def get_titel(self):
        return f'Medewerker wijzigen: {self.object}'


class MedewerkerVerwijder(OrgDeleteView):
    module = 'personeel'
    model = Medewerker
    success_url = reverse_lazy('personeel:lijst')


class FunctieLijst(OrgListView):
    module = 'personeel'
    model = Functie
    template_name = 'core/lijst_eenvoudig.html'
    extra_context = {'titel': 'Functies & dagprijzen',
                     'kolommen': [('Functie', 'naam'), ('Dagprijs klant', 'dagprijs|euro'),
                                  ('Kostprijs/dag', 'kostprijs|euro')],
                     'nieuw_url': 'personeel:functie_nieuw', 'wijzig_url': 'personeel:functie_wijzig',
                     'verwijder_url': 'personeel:functie_verwijder'}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        if not mag(self.request.rol, 'prijzen'):
            ctx['titel'] = 'Functies'
            ctx['kolommen'] = [k for k in ctx['kolommen'] if '|euro' not in k[1]]
        return ctx


class FunctieNieuw(OrgCreateView):
    prijsvelden = ('dagprijs', 'kostprijs')
    module = 'personeel'
    model = Functie
    form_class = FunctieForm
    titel = 'Nieuwe functie'
    success_url = reverse_lazy('personeel:functies')


class FunctieWijzig(OrgUpdateView):
    prijsvelden = ('dagprijs', 'kostprijs')
    module = 'personeel'
    model = Functie
    form_class = FunctieForm
    titel = 'Functie wijzigen'
    success_url = reverse_lazy('personeel:functies')


class FunctieVerwijder(OrgDeleteView):
    module = 'personeel'
    model = Functie
    success_url = reverse_lazy('personeel:functies')


# ---------------------------------------------------------------- beschikbaarheid

def _eigen_medewerker(request):
    return Medewerker.objects.filter(organisatie=request.organisatie, gebruiker=request.user).first()


@module_vereist('beschikbaarheid')
def beschikbaarheid(request):
    """Raster medewerkers × dagen met inplanningen en afwezigheden."""
    try:
        start = timezone.datetime.strptime(request.GET.get('start', ''), '%Y-%m-%d').date()
    except ValueError:
        start = timezone.localdate() - timedelta(days=timezone.localdate().weekday())
    dagen = [start + timedelta(days=i) for i in range(14)]
    alles = mag(request.rol, 'personeel')
    medewerkers = Medewerker.objects.filter(organisatie=request.organisatie, actief=True)
    if not alles:
        medewerkers = medewerkers.filter(gebruiker=request.user)
    begin_dt = timezone.make_aware(timezone.datetime.combine(dagen[0], timezone.datetime.min.time()))
    einde_dt = begin_dt + timedelta(days=14)
    rijen = []
    for m in medewerkers:
        tw = list(m.toewijzingen.filter(start__lt=einde_dt, einde__gt=begin_dt)
                  .exclude(opdracht__status='geannuleerd').select_related('opdracht'))
        afw = list(m.afwezigheden.filter(start__lte=dagen[-1], einde__gte=dagen[0]))
        cellen = []
        for d in dagen:
            items = [t for t in tw if timezone.localtime(t.start).date() <= d <= timezone.localtime(t.einde).date()]
            weg = [a for a in afw if a.start <= d <= a.einde]
            cellen.append({'dag': d, 'opdrachten': items, 'afwezig': weg})
        rijen.append({'m': m, 'cellen': cellen})
    ctx = {'dagen': dagen, 'rijen': rijen, 'vorige': start - timedelta(days=14), 'volgende': start + timedelta(days=14),
           'vandaag': timezone.localdate(), 'alles': alles}
    return render(request, 'personeel/beschikbaarheid.html', ctx)


@module_vereist('beschikbaarheid', schrijven=True)
def afwezigheid_nieuw(request):
    eigen = None
    if not mag(request.rol, 'personeel', True):
        eigen = _eigen_medewerker(request)
        if eigen is None:
            raise PermissionDenied('Je login is niet gekoppeld aan een medewerker.')
    initial = {}
    if request.GET.get('medewerker'):
        initial['medewerker'] = request.GET['medewerker']
    form = AfwezigheidForm(request.POST or None, organisatie=request.organisatie, eigen_medewerker=eigen,
                           initial=initial)
    if request.method == 'POST' and form.is_valid():
        a = form.save(commit=False)
        a.organisatie = request.organisatie
        a.save()
        messages.success(request, 'Afwezigheid geregistreerd.')
        return redirect('personeel:beschikbaarheid')
    return render(request, 'core/form.html', {'form': form, 'titel': 'Afwezigheid / onbeschikbaarheid',
                                              'annuleer_url': reverse_lazy('personeel:beschikbaarheid')})


@module_vereist('beschikbaarheid', schrijven=True)
def afwezigheid_verwijder(request, pk):
    a = get_object_or_404(Afwezigheid, pk=pk, organisatie=request.organisatie)
    if not mag(request.rol, 'personeel', True) and a.medewerker.gebruiker != request.user:
        raise PermissionDenied
    if request.method == 'POST':
        a.delete()
        messages.success(request, 'Afwezigheid verwijderd.')
        return redirect('personeel:beschikbaarheid')
    return render(request, 'core/confirm_delete.html', {'object': a})
