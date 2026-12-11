"""E-mailmeldingen: crew ingepland/gewijzigd/uitgepland, opdracht bevestigd/geannuleerd, dagoverzicht.

Zonder EMAIL_HOST wordt er niets verstuurd. Een mailfout houdt de actie nooit tegen.
"""
import logging
import threading
from datetime import datetime, time, timedelta

from django.conf import settings
from django.core.mail import EmailMessage
from django.db import connection
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

logger = logging.getLogger(__name__)

STATUS_ACTIEF = ('optie', 'bevestigd', 'lopend')


def mail(onderwerp, tekst, aan, bijlagen=(), antwoord_aan=None):
    """Verstuurt een tekstmail. ``aan`` is een adres of een lijst. ``bijlagen``: [(naam, bytes, mimetype)]."""
    adressen = [a for a in ([aan] if isinstance(aan, str) else aan) if a]
    if not (adressen and settings.EMAIL_HOST):
        return False
    try:
        m = EmailMessage(onderwerp, tekst, None, adressen, reply_to=[antwoord_aan] if antwoord_aan else None)
        for naam, inhoud, soort in bijlagen:
            m.attach(naam, inhoud, soort)
        m.send()
        return True
    except Exception:  # noqa: BLE001 - een mailfout mag de actie niet tegenhouden
        logger.exception('Mail versturen mislukt: %s', onderwerp)
        return False


def _inst(organisatie):
    from instellingen.models import Instellingen
    return Instellingen.voor(organisatie)


def _tijd(dt):
    return timezone.localtime(dt).strftime('%a %d/%m/%Y %H:%M')


def _opdracht_tekst(o, start=None, einde=None):
    regels = [f'Opdracht: {o.nummer} {o.titel}',
              f'Wanneer: {_tijd(start or o.opbouw_start)} → {_tijd(einde or o.afbraak_einde)}']
    waar = ', '.join(x for x in (o.locatie_naam, o.locatie_adres) if x)
    if waar:
        regels.append(f'Waar: {waar}')
    regels.append(f'Klant: {o.klant}')
    if o.status == 'optie':
        regels.append('Status: OPTIE (nog niet zeker)')
    if o.opmerkingen:
        regels.append(f'\nOpmerkingen:\n{o.opmerkingen}')
    return '\n'.join(regels)


def _links(request, medewerker):
    regels = []
    if medewerker.gebruiker_id:
        regels.append(f'Bekijk en bevestig in je planning: {request.build_absolute_uri(reverse("planning:mijn"))}')
    if getattr(medewerker, 'agenda_token', None):
        regels.append(f'Agenda-abonnement: {request.build_absolute_uri(reverse("agenda_feed", args=[medewerker.agenda_token]))}')
    return '\n'.join(regels)


def _mag_crew_mailen(o):
    return o.status in STATUS_ACTIEF and _inst(o.organisatie).mail_crew


def crew_gemeld(request, toewijzing, wat):
    """wat: 'ingepland', 'gewijzigd' of 'uitgepland'. Voor 'uitgepland' mag de toewijzing al verwijderd zijn."""
    m, o = toewijzing.medewerker, toewijzing.opdracht
    if not (m and m.email and _mag_crew_mailen(o)):
        return False
    functie = f' als {toewijzing.functie}' if toewijzing.functie else ''
    onderwerp = {
        'ingepland': f'Ingepland: {o.titel} ({timezone.localtime(toewijzing.start):%d/%m})',
        'gewijzigd': f'Gewijzigd: {o.titel} ({timezone.localtime(toewijzing.start):%d/%m})',
        'uitgepland': f'Niet meer ingepland: {o.titel} ({timezone.localtime(toewijzing.start):%d/%m})',
    }[wat]
    inleiding = {
        'ingepland': f'Je bent ingepland{functie}.',
        'gewijzigd': f'Je inplanning{functie} werd gewijzigd.',
        'uitgepland': f'Je staat niet meer ingepland{functie} voor deze opdracht.',
    }[wat]
    tekst = f'Hallo {m.voornaam},\n\n{inleiding}\n\n{_opdracht_tekst(o, toewijzing.start, toewijzing.einde)}\n'
    if wat != 'uitgepland':
        tekst += f'\n{_links(request, m)}\n'
    tekst += f'\n{o.organisatie.naam}\n'
    return mail(onderwerp, tekst, m.email, antwoord_aan=getattr(o.projectleider, 'email', None))


def opdracht_status_gemeld(request, o, oud):
    """Mailt de crew als een opdracht bevestigd of geannuleerd wordt."""
    if not _inst(o.organisatie).mail_crew:
        return 0
    if o.status == 'bevestigd' and oud == 'optie':
        wat, inleiding = 'Bevestigd', 'De opdracht waarvoor je ingepland bent, is bevestigd.'
    elif o.status == 'geannuleerd' and oud in STATUS_ACTIEF:
        wat, inleiding = 'Geannuleerd', 'De opdracht waarvoor je ingepland was, is geannuleerd. Je hoeft niet te komen.'
    else:
        return 0
    n = 0
    for t in o.toewijzingen.filter(medewerker__isnull=False).select_related('medewerker', 'functie'):
        m = t.medewerker
        if not m.email:
            continue
        tekst = f'Hallo {m.voornaam},\n\n{inleiding}\n\n{_opdracht_tekst(o, t.start, t.einde)}\n'
        if wat == 'Bevestigd':
            tekst += f'\n{_links(request, m)}\n'
        tekst += f'\n{o.organisatie.naam}\n'
        n += mail(f'{wat}: {o.titel} ({timezone.localtime(t.start):%d/%m})', tekst, m.email,
                  antwoord_aan=getattr(o.projectleider, 'email', None))
    return n


def crew_bevestigd(request, toewijzing):
    o = toewijzing.opdracht
    pl = o.projectleider
    if not (pl and pl.email and _inst(o.organisatie).mail_crew) or pl == request.user:
        return False
    url = request.build_absolute_uri(reverse('planning:opdracht_detail', args=[o.pk]) + '#crew')
    return mail(f'Bevestigd door {toewijzing.medewerker}: {o.titel}',
                f'{toewijzing.medewerker} bevestigde de inplanning voor {o.nummer} {o.titel} '
                f'({_tijd(toewijzing.start)}).\n\n{url}\n', pl.email)


# ---------------------------------------------------------------- dagoverzicht

def ontvangers_dagoverzicht(organisatie, inst=None):
    inst = inst or _inst(organisatie)
    if inst.dagoverzicht_aan.strip():
        return [a.strip() for a in inst.dagoverzicht_aan.split(',') if a.strip()]
    from accounts.models import Lidmaatschap
    leden = Lidmaatschap.objects.filter(organisatie=organisatie, actief=True, gebruiker__is_active=True).filter(
        Q(rol__is_eigenaar=True) | Q(rol__code='beheerder')).select_related('gebruiker')
    return sorted({l.gebruiker.email for l in leden if l.gebruiker.email})


def dagoverzicht(organisatie, basis_url):
    """Stelt het dagoverzicht samen en mailt het. Geeft True terug als er gemaild werd."""
    from core.views import waarschuwingen
    from planning.models import Opdracht
    aan = ontvangers_dagoverzicht(organisatie)
    if not aan:
        return False
    basis = basis_url.rstrip('/')
    vandaag = timezone.localdate()
    morgen_einde = timezone.make_aware(datetime.combine(vandaag + timedelta(days=2), time.min))
    opdrachten = Opdracht.objects.filter(organisatie=organisatie, status__in=STATUS_ACTIEF,
                                         opbouw_start__lt=morgen_einde, afbraak_einde__gte=timezone.now()) \
        .select_related('klant').order_by('opbouw_start')
    w = waarschuwingen(organisatie)
    if not w and not opdrachten:
        return False
    delen = [f'Dagoverzicht {organisatie.naam} – {vandaag:%d/%m/%Y}']
    if opdrachten:
        delen.append('\nVANDAAG EN MORGEN')
        for o in opdrachten:
            delen.append(f'- {timezone.localtime(o.opbouw_start):%a %d/%m %H:%M} {o.nummer} {o.titel} ({o.klant})'
                         f'{" – optie" if o.status == "optie" else ""}\n  {basis}{o.get_absolute_url()}')
    if w:
        delen.append('\nAANDACHTSPUNTEN')
        for _, _, tekst, url in w:
            delen.append(f'- {tekst}\n  {basis}{url}')
    delen.append(f'\nDit overzicht uitschakelen of naar andere adressen sturen: Instellingen > Werking > '
                 f'E-mailmeldingen.\n{basis}/')
    return mail(f'Dagoverzicht {vandaag:%d/%m}: {len(w)} aandachtspunt(en)', '\n'.join(delen), aan)


def _claim_vandaag(inst):
    """Zet het dagoverzicht van vandaag op naam van dit proces. Maar één proces wint."""
    from instellingen.models import Instellingen
    vandaag = timezone.localdate()
    return Instellingen.objects.filter(pk=inst.pk).filter(
        Q(laatste_dagoverzicht__isnull=True) | Q(laatste_dagoverzicht__lt=vandaag)
    ).update(laatste_dagoverzicht=vandaag) == 1


def misschien_dagoverzicht(request):
    """Vanuit de middleware: het eerste verzoek na 6 uur 's ochtends stuurt het overzicht (op de achtergrond)."""
    org = getattr(request, 'organisatie', None)
    if (org is None or not settings.EMAIL_HOST or not settings.DAGOVERZICHT_AUTOMATISCH
            or timezone.localtime().hour < 6):
        return
    inst = _inst(org)
    if not inst.mail_dagoverzicht or inst.laatste_dagoverzicht == timezone.localdate():
        return
    if not _claim_vandaag(inst):
        return
    basis = request.build_absolute_uri('/')

    def werk():
        try:
            dagoverzicht(org, basis)
        except Exception:  # noqa: BLE001
            logger.exception('Dagoverzicht mislukt voor %s', org)
        finally:
            connection.close()

    threading.Thread(target=werk, daemon=True).start()
