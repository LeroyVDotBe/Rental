"""Projectbestanden en het financiële overzicht van een opdracht."""
import mimetypes
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.rollen import alleen_eigen, mag
from core.mixins import module_vereist

from .forms import BestandForm, ExtraKostForm
from .models import Bestand, ExtraKost, Opdracht

# deze types mag de browser zelf tonen; al de rest wordt gedownload (geen html/svg in onze eigen site)
TOON_IN_BROWSER = {'application/pdf', 'image/png', 'image/jpeg', 'image/gif', 'image/webp', 'text/plain'}


def _opdracht(request, pk):
    qs = Opdracht.objects.filter(organisatie=request.organisatie)
    if alleen_eigen(request.rol):
        qs = qs.filter(toewijzingen__medewerker__gebruiker=request.user).distinct()
    return get_object_or_404(qs, pk=pk)


def bestanden_voor(request, opdracht):
    qs = opdracht.bestanden.select_related('geupload_door')
    return qs.filter(voor_crew=True) if alleen_eigen(request.rol) else qs


def _terug(opdracht, anker):
    return redirect(reverse('planning:opdracht_detail', args=[opdracht.pk]) + anker)


# ------------------------------------------------------------------ bestanden

@module_vereist('planning', schrijven=True)
@require_POST
def bestand_nieuw(request, pk):
    o = _opdracht(request, pk)
    bestanden = request.FILES.getlist('bestand')
    if not bestanden:
        messages.error(request, 'Kies eerst een bestand.')
        return _terug(o, '#bestanden')
    from .opslag import MB, stand
    st = stand(request.organisatie)
    vrij = st['vrij']
    n = 0
    for f in bestanden:
        if vrij is not None and f.size > vrij:
            messages.error(request, f'{f.name}: de opslag voor bestanden zit vol ({round(st["gebruikt"] / MB)} van '
                                    f'{round(st["quotum"] / MB)} MB). Kuis oude bestanden op via Instellingen → '
                                    f'Opslag, of verhoog het maximum.')
            continue
        form = BestandForm(request.POST, {'bestand': f})
        if not form.is_valid():
            for fouten in form.errors.values():
                for fout in fouten:
                    messages.error(request, f'{f.name}: {fout}')
            continue
        b = form.save(commit=False)
        b.opdracht = o
        b.naam = f.name[:150]
        b.grootte = f.size
        b.geupload_door = request.user
        if len(bestanden) > 1:
            b.omschrijving = ''  # één omschrijving voor meerdere bestanden zegt niets; de naam volstaat
        b.save()
        n += 1
        if vrij is not None:
            vrij -= f.size
    if n:
        messages.success(request, f'{n} bestand{"en" if n != 1 else ""} toegevoegd.')
    return _terug(o, '#bestanden')


@module_vereist('planning')
def bestand_open(request, pk):
    b = get_object_or_404(Bestand.objects.select_related('opdracht'), pk=pk,
                          opdracht__organisatie=request.organisatie)
    if alleen_eigen(request.rol):
        if not b.voor_crew or not b.opdracht.toewijzingen.filter(medewerker__gebruiker=request.user).exists():
            raise Http404
    try:
        fh = b.bestand.open('rb')
    except FileNotFoundError:
        raise Http404('Het bestand is niet meer aanwezig op de server.')
    soort = mimetypes.guess_type(b.naam)[0] or 'application/octet-stream'
    inline = soort in TOON_IN_BROWSER and 'download' not in request.GET
    resp = FileResponse(fh, as_attachment=not inline, filename=b.naam,
                        content_type=soort if inline else 'application/octet-stream')
    resp['Cache-Control'] = 'private, no-store'
    resp['Content-Security-Policy'] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    return resp


@module_vereist('planning', schrijven=True)
@require_POST
def bestand_wijzig(request, pk):
    b = get_object_or_404(Bestand, pk=pk, opdracht__organisatie=request.organisatie)
    if request.POST.get('soort') in Bestand.Soort.values:
        b.soort = request.POST['soort']
    b.omschrijving = request.POST.get('omschrijving', b.omschrijving)[:150]
    b.voor_crew = bool(request.POST.get('voor_crew'))
    b.save(update_fields=['soort', 'omschrijving', 'voor_crew'])
    messages.success(request, f'{b} bijgewerkt.')
    return _terug(b.opdracht, '#bestanden')


@module_vereist('planning', schrijven=True)
@require_POST
def bestand_verwijder(request, pk):
    b = get_object_or_404(Bestand, pk=pk, opdracht__organisatie=request.organisatie)
    o = b.opdracht
    b.delete()
    messages.success(request, f'{b} verwijderd.')
    return _terug(o, '#bestanden')


# ------------------------------------------------------------------ financieel

def _mag_financieel(request, schrijven=False):
    if alleen_eigen(request.rol) or not mag(request.rol, 'prijzen'):
        raise PermissionDenied
    if schrijven and not mag(request.rol, 'planning', True):
        raise PermissionDenied


@module_vereist('planning')
@require_POST
def vraagprijs(request, pk):
    _mag_financieel(request, schrijven=True)
    o = _opdracht(request, pk)
    waarde = request.POST.get('vraagprijs', '').strip().replace('€', '').replace(' ', '')
    if not waarde:
        o.vraagprijs = None
    else:
        # 1.234,56 (Belgisch) of 1234.56
        if ',' in waarde:
            waarde = waarde.replace('.', '').replace(',', '.')
        try:
            o.vraagprijs = Decimal(waarde).quantize(Decimal('0.01'))
        except InvalidOperation:
            messages.error(request, 'Dat is geen geldig bedrag.')
            return _terug(o, '#financieel')
        if o.vraagprijs < 0 or o.vraagprijs >= Decimal('100000000'):
            messages.error(request, 'Dat is geen geldig bedrag.')
            return _terug(o, '#financieel')
    o.save(update_fields=['vraagprijs'])
    messages.success(request, 'Vraagprijs bijgewerkt.')
    return _terug(o, '#financieel')


@module_vereist('planning')
@require_POST
def extra_kost_nieuw(request, pk):
    _mag_financieel(request, schrijven=True)
    o = _opdracht(request, pk)
    form = ExtraKostForm(request.POST)
    if form.is_valid():
        k = form.save(commit=False)
        k.opdracht = o
        k.save()
        messages.success(request, f'Kost "{k}" toegevoegd.')
    else:
        messages.error(request, 'Vul een omschrijving en een geldig bedrag in.')
    return _terug(o, '#financieel')


@module_vereist('planning')
@require_POST
def extra_kost_verwijder(request, pk):
    _mag_financieel(request, schrijven=True)
    k = get_object_or_404(ExtraKost, pk=pk, opdracht__organisatie=request.organisatie)
    k.delete()
    messages.success(request, f'Kost "{k}" verwijderd.')
    return _terug(k.opdracht, '#financieel')
