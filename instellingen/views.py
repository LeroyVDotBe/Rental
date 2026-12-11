import csv
import os
import platform
import sqlite3
import tempfile

import django
from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.forms import OrganisatieForm
from accounts.models import Gebruiker, Lidmaatschap, Organisatie
from core.mixins import module_vereist
from inventaris.models import Artikel, Categorie, Locatie, Toestel
from klanten.models import Klant
from personeel.models import Functie, Medewerker
from planning.models import Opdracht

from .forms import InstellingenForm
from .models import Instellingen

TABS = [
    ('bedrijf', 'building', 'Bedrijfsgegevens'),
    ('werking', 'sliders', 'Werking'),
    ('lijsten', 'list-ul', 'Keuzelijsten'),
    ('export', 'download', 'Export'),
    ('opslag', 'hdd', 'Opslag'),
    ('systeem', 'cpu', 'Systeem'),
]


def _url(tab):
    return f"{reverse('instellingen:pagina')}?tab={tab}"


@module_vereist('instellingen')
def pagina(request):
    org = request.organisatie
    superadmin = request.user.is_superuser
    tab = request.GET.get('tab', 'bedrijf')
    if tab not in {t[0] for t in TABS} or (tab == 'systeem' and not superadmin):
        tab = 'bedrijf'
    inst = Instellingen.voor(org)
    ctx = {'tab': tab, 'tabs': [t for t in TABS if t[0] != 'systeem' or superadmin], 'inst': inst}

    if tab == 'bedrijf':
        form = OrganisatieForm(request.POST or None, request.FILES or None, instance=org)
        form.fields.pop('actief')  # (de)activeren gebeurt in het tabblad Systeem
        if request.method == 'POST' and form.is_valid():
            form.save()
            messages.success(request, 'Bedrijfsgegevens opgeslagen.')
            return redirect(_url(tab))
        ctx['form'] = form
    elif tab == 'werking':
        form = InstellingenForm(request.POST or None, instance=inst, organisatie=org)
        if request.method == 'POST' and form.is_valid():
            form.save()
            messages.success(request, 'Instellingen opgeslagen.')
            return redirect(_url(tab))
        ctx['form'] = form
    elif tab == 'lijsten':
        ctx['lijsten'] = [
            ('Categorieën', 'tags', reverse('inventaris:categorieen'), Categorie.objects.filter(organisatie=org).count(),
             'Indeling van de inventaris (Licht, Geluid, …).'),
            ('Magazijnlocaties', 'geo-alt', reverse('inventaris:locaties'),
             Locatie.objects.filter(organisatie=org).count(), 'Rekken en vakken in het magazijn.'),
            ('Functies & dagprijzen', 'person-workspace', reverse('personeel:functies'),
             Functie.objects.filter(organisatie=org).count(), 'Functies van crew met dagprijs en kostprijs.'),
            ('Gebruikers & rollen', 'person-gear', reverse('gebruikers'),
             Lidmaatschap.objects.filter(organisatie=org, actief=True).count(), 'Wie toegang heeft en met welke rol.'),
        ]
    elif tab == 'export':
        ctx['exports'] = [
            ('artikelen', 'Artikelen', 'boxes', Artikel.objects.filter(organisatie=org).count()),
            ('toestellen', 'Toestellen met serienummer', 'upc-scan', Toestel.objects.filter(organisatie=org).count()),
            ('klanten', 'Klanten', 'building', Klant.objects.filter(organisatie=org).count()),
            ('opdrachten', 'Opdrachten', 'briefcase', Opdracht.objects.filter(organisatie=org).count()),
            ('medewerkers', 'Medewerkers', 'people', Medewerker.objects.filter(organisatie=org).count()),
        ]
    elif tab == 'opslag':
        ctx.update(_opslag_context(request, inst))
    elif tab == 'systeem':
        ctx.update(_systeeminfo())
        ctx['organisaties'] = Organisatie.objects.all()
    return render(request, 'instellingen/pagina.html', ctx)


def _maanden(waarde, standaard):
    try:
        return max(int(waarde), 0)
    except (TypeError, ValueError):
        return standaard


def _opslag_context(request, inst):
    from planning import opslag
    from planning.models import Bestand
    org = request.organisatie
    maanden = _maanden(request.GET.get('maanden'), inst.bestanden_bewaren_maanden or 12)
    oud = opslag.oude_bestanden(org, maanden)
    return {
        'opslag': opslag.stand(org),
        'n_bestanden': Bestand.objects.filter(opdracht__organisatie=org).count(),
        'maanden': maanden,
        'oud_per_opdracht': list(opslag.per_opdracht(oud)),
        'oud_totaal': sum(b.grootte for b in oud.only('grootte')),
        'grootste': Bestand.objects.filter(opdracht__organisatie=org).select_related('opdracht')
        .order_by('-grootte')[:15],
    }


@module_vereist('instellingen')
@require_POST
def opslag_opkuisen(request):
    from planning import opslag
    from planning.models import Bestand
    org = request.organisatie
    if request.POST.get('bestanden'):
        qs = Bestand.objects.filter(opdracht__organisatie=org, pk__in=request.POST.getlist('bestanden'))
    else:
        # enkel opdrachten die nog altijd aan de voorwaarden voldoen (afgesloten en lang genoeg voorbij)
        maanden = _maanden(request.POST.get('maanden'), 12)
        qs = opslag.oude_bestanden(org, maanden).filter(opdracht__in=request.POST.getlist('opdrachten'))
    n, totaal = opslag.verwijder(qs)
    if n:
        messages.success(request, f'{n} bestand(en) verwijderd, {round(totaal / opslag.MB)} MB vrijgemaakt.')
    else:
        messages.info(request, 'Niets geselecteerd om te verwijderen.')
    return redirect(request.POST.get('terug') or _url('opslag'))


def _systeeminfo():
    db = settings.DATABASES['default']
    is_sqlite = db['ENGINE'].endswith('sqlite3')
    grootte = None
    if is_sqlite and os.path.exists(db['NAME']):
        grootte = os.path.getsize(db['NAME'])
    controles = [
        (not settings.DEBUG, 'DEBUG staat uit', 'Zet de omgevingsvariabele DJANGO_DEBUG=0 in productie.'),
        (not settings.SECRET_KEY.startswith('django-insecure'), 'Eigen geheime sleutel ingesteld',
         'Stel DJANGO_SECRET_KEY in op een lange willekeurige waarde.'),
        ('*' not in settings.ALLOWED_HOSTS, 'Toegelaten domeinen beperkt',
         'Stel DJANGO_ALLOWED_HOSTS in op je eigen domeinnaam.'),
        (not Gebruiker.objects.filter(username='eigenaar').exists() or
         not Gebruiker.objects.get(username='eigenaar').check_password('admin1234'),
         'Demowachtwoord van "eigenaar" gewijzigd', 'Wijzig het wachtwoord via Profiel & wachtwoord.'),
        (not is_sqlite, 'Productiedatabase (PostgreSQL)',
         'SQLite volstaat om te starten; voor meerdere gelijktijdige gebruikers is PostgreSQL beter.'),
    ]
    return {
        'is_sqlite': is_sqlite,
        'db_grootte': grootte,
        'db_engine': db['ENGINE'].rsplit('.', 1)[-1],
        'django_versie': django.get_version(),
        'python_versie': platform.python_version(),
        'n_gebruikers': Gebruiker.objects.filter(is_active=True).count(),
        'controles': controles,
        'debug': settings.DEBUG,
    }


# ---------------------------------------------------------------- export

def _csv(naam, kop, rijen):
    resp = HttpResponse(content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="{naam}_{timezone.localdate():%Y%m%d}.csv"'
    resp.write('﻿')  # BOM zodat Excel de accenten correct toont
    w = csv.writer(resp, delimiter=';')
    w.writerow(kop)
    for r in rijen:
        w.writerow(['' if v is None else v for v in r])
    return resp


def _dec(v):
    return str(v).replace('.', ',') if v is not None else ''


@module_vereist('instellingen')
def export(request, soort):
    org = request.organisatie
    if soort == 'artikelen':
        qs = Artikel.objects.filter(organisatie=org).select_related('categorie', 'locatie')
        return _csv('artikelen', ['Code', 'Naam', 'Categorie', 'Soort', 'Merk', 'Model', 'In bezit', 'Eenheid',
                                  'Huurprijs/dag', 'Verkoopprijs', 'Aankoopprijs', 'Locatie', 'Octopus-code', 'Actief'],
                    [(a.code, a.naam, a.categorie, a.get_soort_display(), a.merk, a.model,
                      _dec(a.totaal_in_bezit()), a.eenheid, _dec(a.huurprijs_dag), _dec(a.verkoopprijs),
                      _dec(a.aankoopprijs), a.locatie or '', a.octopus_code, 'ja' if a.actief else 'nee')
                     for a in qs])
    if soort == 'toestellen':
        qs = Toestel.objects.filter(organisatie=org).select_related('artikel', 'locatie')
        return _csv('toestellen', ['Artikel', 'Serienummer', 'Scancode', 'RFID/NFC', 'Status', 'Locatie',
                                   'Aankoopdatum', 'Laatste keuring', 'Volgende keuring'],
                    [(t.artikel.naam, t.serienummer, t.code, t.rfid_tag, t.get_status_display(), t.locatie or '',
                      t.aankoopdatum, t.laatste_keuring, t.volgende_keuring) for t in qs])
    if soort == 'klanten':
        qs = Klant.objects.filter(organisatie=org)
        return _csv('klanten', ['Naam', 'Type', 'Btw-nummer', 'Btw-regime', 'Straat', 'Postcode', 'Gemeente', 'Land',
                                'E-mail', 'E-mail facturatie', 'Telefoon', 'Gsm', 'Korting %', 'Octopus-klantcode',
                                'Actief'],
                    [(k.naam, k.get_type_display(), k.btw_nummer, k.get_btw_regime_display(), k.straat, k.postcode,
                      k.gemeente, k.land, k.email, k.email_facturatie, k.telefoon, k.gsm, _dec(k.standaard_korting),
                      k.octopus_klantcode, 'ja' if k.actief else 'nee') for k in qs])
    if soort == 'opdrachten':
        qs = Opdracht.objects.filter(organisatie=org).select_related('klant')
        fmt = '%d/%m/%Y %H:%M'
        return _csv('opdrachten', ['Nummer', 'Titel', 'Klant', 'Type', 'Status', 'Start', 'Einde', 'Locatie',
                                   'Facturatie', 'Factuurnummer Octopus'],
                    [(o.nummer, o.titel, o.klant, o.get_type_display(), o.get_status_display(),
                      timezone.localtime(o.opbouw_start).strftime(fmt), timezone.localtime(o.afbraak_einde).strftime(fmt),
                      o.locatie_naam, o.get_facturatie_display(), o.octopus_factuurnummer) for o in qs])
    if soort == 'medewerkers':
        qs = Medewerker.objects.filter(organisatie=org).prefetch_related('functies')
        return _csv('medewerkers', ['Voornaam', 'Achternaam', 'Type', 'Functies', 'E-mail', 'Telefoon',
                                    'Dagprijs (kost)', 'Btw-nummer', 'Actief'],
                    [(m.voornaam, m.achternaam, m.get_type_display(), ', '.join(f.naam for f in m.functies.all()),
                      m.email, m.telefoon, _dec(m.dagprijs), m.btw_nummer, 'ja' if m.actief else 'nee') for m in qs])
    raise PermissionDenied


# ---------------------------------------------------------------- systeem (enkel superadmin)

def _enkel_superadmin(request):
    if not request.user.is_superuser:
        raise PermissionDenied


def _bron_pad():
    return str(settings.DATABASES['default']['NAME'])


@module_vereist('instellingen')
def backup(request):
    """Download een consistente kopie van de volledige SQLite-database (alle organisaties)."""
    _enkel_superadmin(request)
    db = settings.DATABASES['default']
    if not db['ENGINE'].endswith('sqlite3'):
        messages.error(request, 'Back-up downloaden kan enkel bij SQLite. Gebruik pg_dump voor PostgreSQL.')
        return redirect(_url('systeem'))
    fd, pad = tempfile.mkstemp(suffix='.sqlite3')
    os.close(fd)
    # aparte verbinding naar het databasebestand: kopieert enkel vastgelegde gegevens, los van lopende transacties
    bron = sqlite3.connect(_bron_pad(), timeout=10)
    doel = sqlite3.connect(pad)
    try:
        bron.backup(doel)
    finally:
        doel.close()
        bron.close()
    bestand = open(pad, 'rb')
    resp = FileResponse(bestand, as_attachment=True,
                        filename=f'rental_backup_{timezone.localtime():%Y%m%d_%H%M}.sqlite3')
    # tijdelijk bestand opruimen zodra het antwoord verstuurd is
    oud_close = resp.close

    def close():
        oud_close()
        try:
            os.remove(pad)
        except OSError:
            pass
    resp.close = close
    return resp


@module_vereist('instellingen')
@require_POST
def organisatie_actief(request, pk):
    _enkel_superadmin(request)
    org = get_object_or_404(Organisatie, pk=pk)
    if org == request.organisatie and org.actief:
        messages.error(request, 'Je kan de organisatie waarin je nu werkt niet deactiveren. Wissel eerst van organisatie.')
    else:
        org.actief = not org.actief
        org.save(update_fields=['actief'])
        messages.success(request, f'{org} is {"geactiveerd" if org.actief else "gedeactiveerd"}.')
    return redirect(_url('systeem'))
