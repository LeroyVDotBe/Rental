"""Agenda-abonnement (iCal/ICS): de planning in Google Agenda, Outlook of de iPhone-agenda.

De link bevat een geheime sleutel; een agenda-app kan niet inloggen. Wie de link heeft, ziet de planning.
Een nieuwe link maken maakt de oude ongeldig.
"""
import secrets
from datetime import timedelta, timezone as dt_timezone

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.models import Lidmaatschap
from accounts.rollen import alleen_eigen, mag
from core.mixins import module_vereist
from core.utils import veilige_volgende
from personeel.models import Medewerker

from .models import CrewToewijzing, Opdracht

TERUG_DAGEN = 60  # zoveel dagen terug blijven afspraken in de agenda staan


def _esc(tekst):
    return (str(tekst or '').replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _vouw(regel):
    """Regels langer dan 75 bytes worden gevouwen (RFC 5545)."""
    data = regel.encode('utf-8')
    if len(data) <= 75:
        return regel
    delen, huidig = [], b''
    for teken in regel:
        b = teken.encode('utf-8')
        if len(huidig) + len(b) > (75 if not delen else 74):
            delen.append(huidig.decode('utf-8'))
            huidig = b''
        huidig += b
    delen.append(huidig.decode('utf-8'))
    return '\r\n '.join(delen)


def _utc(dt):
    return dt.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')


def _event(uid, start, einde, titel, locatie='', omschrijving='', url='', optie=False):
    regels = ['BEGIN:VEVENT', f'UID:{uid}', f'DTSTAMP:{_utc(timezone.now())}', f'DTSTART:{_utc(start)}',
              f'DTEND:{_utc(einde)}', f'SUMMARY:{_esc(titel)}',
              f'STATUS:{"TENTATIVE" if optie else "CONFIRMED"}']
    if locatie:
        regels.append(f'LOCATION:{_esc(locatie)}')
    if omschrijving:
        regels.append(f'DESCRIPTION:{_esc(omschrijving)}')
    if url:
        regels.append(f'URL:{url}')
    regels.append('END:VEVENT')
    return regels


def _omschrijving(o, extra=''):
    delen = [f'{o.nummer} – {o.klant}']
    if o.contactpersoon:
        delen.append(f'Contact: {o.contactpersoon.naam} {o.contactpersoon.telefoon}'.strip())
    if o.event_start:
        delen.append(f'Evenement: {timezone.localtime(o.event_start):%d/%m %H:%M} → '
                     f'{timezone.localtime(o.event_einde):%d/%m %H:%M}' if o.event_einde else '')
    if extra:
        delen.append(extra)
    if o.opmerkingen:
        delen.append(o.opmerkingen)
    return '\n'.join(d for d in delen if d)


def _locatie(o):
    return ', '.join(x for x in (o.locatie_naam, o.locatie_adres) if x)


def _ics(request, naam, events):
    regels = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Rental Manager//Planning//NL', 'CALSCALE:GREGORIAN',
              'METHOD:PUBLISH', f'X-WR-CALNAME:{_esc(naam)}', 'X-WR-TIMEZONE:Europe/Brussels',
              'REFRESH-INTERVAL;VALUE=DURATION:PT1H', 'X-PUBLISHED-TTL:PT1H']
    for e in events:
        regels.extend(e)
    regels.append('END:VCALENDAR')
    inhoud = '\r\n'.join(_vouw(r) for r in regels) + '\r\n'
    resp = HttpResponse(inhoud, content_type='text/calendar; charset=utf-8')
    resp['Content-Disposition'] = 'inline; filename="planning.ics"'
    resp['Cache-Control'] = 'private, max-age=900'
    return resp


def _crew_events(request, toewijzingen, host):
    for t in toewijzingen:
        o = t.opdracht
        functie = f' ({t.functie})' if t.functie else ''
        titel = f'{"[OPTIE] " if o.status == "optie" else ""}{o.titel}{functie}'
        url = request.build_absolute_uri(reverse('planning:opdracht_detail', args=[o.pk]))
        yield _event(f'crew-{t.pk}@{host}', t.start, t.einde, titel, _locatie(o),
                     _omschrijving(o, '' if t.bevestigd else 'Nog niet bevestigd'), url, o.status == 'optie')


def agenda_feed(request, token):
    if not token or len(token) < 20:
        raise Http404
    host = request.get_host().split(':')[0]
    van = timezone.now() - timedelta(days=TERUG_DAGEN)
    m = Medewerker.objects.filter(agenda_token=token, actief=True).select_related('organisatie').first()
    if m is not None:
        qs = m.toewijzingen.filter(einde__gte=van).exclude(opdracht__status='geannuleerd').select_related(
            'opdracht', 'opdracht__klant', 'opdracht__contactpersoon', 'functie')
        return _ics(request, f'{m.organisatie.naam} – {m.voornaam}', _crew_events(request, qs, host))
    lid = Lidmaatschap.objects.filter(agenda_token=token, actief=True, gebruiker__is_active=True).select_related(
        'organisatie', 'rol', 'gebruiker').first()
    if lid is None:
        raise Http404
    if alleen_eigen(lid.rol) or not mag(lid.rol, 'planning'):
        mw = Medewerker.objects.filter(organisatie=lid.organisatie, gebruiker=lid.gebruiker).first()
        qs = (mw.toewijzingen.filter(einde__gte=van).exclude(opdracht__status='geannuleerd').select_related(
            'opdracht', 'opdracht__klant', 'opdracht__contactpersoon', 'functie') if mw else [])
        return _ics(request, f'{lid.organisatie.naam} – mijn planning', _crew_events(request, qs, host))
    opdrachten = Opdracht.objects.filter(organisatie=lid.organisatie, afbraak_einde__gte=van).exclude(
        status='geannuleerd').select_related('klant', 'contactpersoon')
    events = []
    for o in opdrachten:
        titel = f'{"[OPTIE] " if o.status == "optie" else ""}{o.titel} – {o.klant}'
        url = request.build_absolute_uri(o.get_absolute_url())
        events.append(_event(f'opdracht-{o.pk}@{host}', o.opbouw_start, o.afbraak_einde, titel, _locatie(o),
                             _omschrijving(o), url, o.status == 'optie'))
    return _ics(request, f'{lid.organisatie.naam} – planning', events)


def feed_links(request, token):
    """(https-link, webcal-link) voor een sleutel, of (None, None)."""
    if not token:
        return None, None
    url = request.build_absolute_uri(reverse('agenda_feed', args=[token]))
    return url, 'webcal://' + url.split('://', 1)[1]


@module_vereist('planning')
@require_POST
def agenda_link(request):
    """Maakt een (nieuwe) agendalink of trekt ze in. doel: mijn | alles | medewerker."""
    doel = request.POST.get('doel')
    intrekken = request.POST.get('actie') == 'intrekken'
    if doel == 'medewerker':
        if not mag(request.rol, 'personeel', True):
            raise PermissionDenied
        obj = get_object_or_404(Medewerker, pk=request.POST.get('pk'), organisatie=request.organisatie)
    elif doel == 'mijn':
        obj = Medewerker.objects.filter(organisatie=request.organisatie, gebruiker=request.user).first()
        if obj is None:
            messages.error(request, 'Je account is nog niet gekoppeld aan een medewerker.')
            return redirect(veilige_volgende(request, reverse('planning:mijn')))
    elif doel == 'alles':
        obj = get_object_or_404(Lidmaatschap, organisatie=request.organisatie, gebruiker=request.user)
    else:
        raise Http404
    obj.agenda_token = None if intrekken else secrets.token_urlsafe(32)
    obj.save(update_fields=['agenda_token'])
    messages.success(request, 'Agendalink ingetrokken.' if intrekken else
                     'Nieuwe agendalink gemaakt. Een vorige link werkt niet meer.')
    return redirect(veilige_volgende(request, reverse('planning:mijn')))
