"""Offerte online laten bekijken en ondertekenen door de klant, via een geheime link (zonder account)."""
import logging
import secrets

from django.conf import settings
from django.contrib import messages
from django.core.mail import send_mail
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.beveiliging import client_ip
from core.mixins import module_vereist
from core.utils import maak_pdf, pdf_bytes_response

from .models import Offerte

logger = logging.getLogger(__name__)

MAX_HANDTEKENING = 2_000_000


def _groepen(o):
    groepen = {}
    for r in o.regels.select_related('artikel', 'functie'):
        groepen.setdefault(r.get_soort_display(), []).append(r)
    return groepen


def _pdf_context(o):
    return {'o': o, 'groepen': _groepen(o), 't': o.totalen(), 'org': o.organisatie, 'inst': _instellingen(o)}


def link_voor(request, o):
    return request.build_absolute_uri(reverse('offerte_online', args=[o.teken_token]))


def _ontvanger(o):
    if o.contactpersoon and o.contactpersoon.email:
        return o.contactpersoon.email
    return o.klant.email or ''


def _mail(onderwerp, tekst, aan):
    if not (aan and settings.EMAIL_HOST):
        return False
    try:
        send_mail(onderwerp, tekst, None, [aan])
        return True
    except Exception:  # noqa: BLE001 - een mailfout mag de actie niet tegenhouden
        logger.exception('Mail versturen mislukt: %s', onderwerp)
        return False


# ---------------------------------------------------------------- voor medewerkers

@module_vereist('offertes', schrijven=True)
@require_POST
def offerte_link(request, pk):
    """Maakt de tekenlink aan (en mailt hem eventueel), of trekt hem in."""
    o = get_object_or_404(Offerte, pk=pk, organisatie=request.organisatie)
    actie = request.POST.get('actie', 'maak')
    if actie == 'intrekken':
        if o.is_getekend:
            messages.error(request, 'Deze offerte is al ondertekend; de link blijft werken om ze te bekijken.')
        else:
            o.teken_token = None
            o.save(update_fields=['teken_token'])
            messages.success(request, 'De link werkt niet meer. Maak een nieuwe als de klant toch moet tekenen.')
        return redirect(o)
    if not o.kan_getekend_worden and not o.teken_token:
        messages.error(request, 'Deze offerte kan niet (meer) online getekend worden: kijk de status en de '
                                'geldigheidsdatum na.')
        return redirect(o)
    if not o.regels.exists():
        messages.error(request, 'Voeg eerst regels toe aan de offerte.')
        return redirect(o)
    if not o.teken_token:
        o.teken_token = secrets.token_urlsafe(32)
        o.link_aangemaakt = timezone.now()
        if o.status == Offerte.Status.CONCEPT:
            o.status = Offerte.Status.VERZONDEN
        o.save(update_fields=['teken_token', 'link_aangemaakt', 'status'])
    if actie == 'mail':
        aan = _ontvanger(o)
        van = request.user.get_full_name() or request.user.username
        naam = o.contactpersoon.naam if o.contactpersoon else ''
        ok = _mail(
            f'Offerte {o.nummer} – {o.titel}',
            f'Beste{" " + naam if naam else ""},\n\nVia onderstaande link kan je onze offerte {o.nummer} voor '
            f'"{o.titel}" bekijken, downloaden en meteen online ondertekenen:\n\n'
            f'{link_voor(request, o)}\n\nDe offerte is geldig tot {o.geldig_tot:%d/%m/%Y}.\n\n'
            f'Met vriendelijke groeten,\n{van}\n{o.organisatie}\n', aan)
        if ok:
            messages.success(request, f'Link gemaild naar {aan}.')
        elif not aan:
            messages.warning(request, 'Geen e-mailadres bij de klant of contactpersoon. Kopieer de link hieronder.')
        else:
            messages.warning(request, 'Mailen lukte niet (geen mailserver ingesteld?). Kopieer de link hieronder.')
    else:
        messages.success(request, 'Link klaar. Kopieer hem en stuur hem naar de klant.')
    return redirect(reverse('offertes:detail', args=[o.pk]) + '#online')


@module_vereist('offertes')
def offerte_getekend_pdf(request, pk):
    o = get_object_or_404(Offerte, pk=pk, organisatie=request.organisatie)
    if not o.getekend_pdf:
        raise Http404
    return pdf_bytes_response(bytes(o.getekend_pdf), f'Offerte_{o.nummer}_getekend.pdf', 'download' in request.GET)


# ---------------------------------------------------------------- voor de klant (publiek)

def _offerte_voor_token(token):
    o = Offerte.objects.select_related('organisatie', 'klant', 'contactpersoon').filter(teken_token=token).first()
    if o is None or not o.organisatie.actief:
        raise Http404
    return o


def offerte_online(request, token):
    o = _offerte_voor_token(token)
    fout = None
    if request.method == 'POST':
        actie = request.POST.get('actie')
        if not o.kan_getekend_worden:
            fout = 'Deze offerte kan niet meer ondertekend worden.'
        elif request.POST.get('versie') != o.versie():
            fout = 'De offerte werd intussen aangepast. Bekijk de nieuwe versie hieronder en teken opnieuw.'
        elif actie == 'weigeren':
            o.status = Offerte.Status.GEWEIGERD
            o.klant_reactie = request.POST.get('reden', '').strip()[:2000]
            o.save(update_fields=['status', 'klant_reactie'])
            _meld_medewerker(request, o, 'geweigerd')
            return redirect('offerte_online', token=token)
        elif actie == 'tekenen':
            naam = request.POST.get('naam', '').strip()[:120]
            email = request.POST.get('email', '').strip()[:254]
            data = request.POST.get('handtekening', '')
            if not naam:
                fout = 'Vul je naam in.'
            elif not request.POST.get('akkoord'):
                fout = 'Vink aan dat je akkoord gaat met de offerte en de voorwaarden.'
            elif not data.startswith('data:image/png;base64,') or len(data) > MAX_HANDTEKENING:
                fout = 'Teken in het vak voor je bevestigt.'
            else:
                with transaction.atomic():
                    o = Offerte.objects.select_for_update().select_related('organisatie', 'klant', 'contactpersoon') \
                        .get(pk=o.pk)
                    if o.is_getekend:
                        return redirect('offerte_online', token=token)
                    o.getekend_op = timezone.now()
                    o.getekend_naam = naam
                    o.getekend_email = email if '@' in email else ''
                    o.getekend_ip = client_ip(request)
                    o.handtekening = data
                    o.getekende_versie = o.versie()
                    o.klant_reactie = request.POST.get('opmerking', '').strip()[:2000]
                    o.status = Offerte.Status.AANVAARD
                    o.getekend_pdf = maak_pdf('offertes/pdf.html', _pdf_context(o))
                    o.save()
                _meld_medewerker(request, o, 'ondertekend')
                _kopie_naar_klant(o)
                return redirect('offerte_online', token=token)
    elif o.bekeken_op is None and not request.user.is_authenticated:
        o.bekeken_op = timezone.now()
        o.save(update_fields=['bekeken_op'])
    inst = _instellingen(o)
    return render(request, 'offertes/online.html', {
        'o': o, 'org': o.organisatie, 'groepen': _groepen(o), 't': o.totalen(), 'fout': fout,
        'versie': o.versie(), 'accent': inst.accent, 'post': request.POST if fout else {},
        'vandaag': timezone.localdate(),
    })


def offerte_online_pdf(request, token):
    o = _offerte_voor_token(token)
    if o.getekend_pdf:
        return pdf_bytes_response(bytes(o.getekend_pdf), f'Offerte_{o.nummer}_getekend.pdf', True)
    inhoud = maak_pdf('offertes/pdf.html', _pdf_context(o))
    if inhoud is None:
        return HttpResponse('Fout bij het maken van de PDF.', status=500)
    return pdf_bytes_response(inhoud, f'Offerte_{o.nummer}.pdf', True)


def _instellingen(o):
    from instellingen.models import Instellingen
    return Instellingen.voor(o.organisatie)


def _kopie_naar_klant(o):
    """Stuurt de klant een kopie van de getekende offerte (PDF)."""
    from core.meldingen import mail
    if not (_instellingen(o).mail_offerte_klant and o.getekend_pdf):
        return False
    aan = o.getekend_email or _ontvanger(o)
    org = o.organisatie
    tekst = (f'Beste {o.getekend_naam},\n\nBedankt voor uw akkoord. In bijlage vindt u de door u ondertekende '
             f'offerte {o.nummer} "{o.titel}" (getekend op {timezone.localtime(o.getekend_op):%d/%m/%Y om %H:%M}).'
             f'\n\nMet vriendelijke groeten,\n{org.naam}\n{org.telefoon}\n')
    antwoord = getattr(o.opgemaakt_door, 'email', None) or org.email or None
    return mail(f'Getekende offerte {o.nummer} – {org.naam}', tekst, aan,
                bijlagen=[(f'Offerte_{o.nummer}_getekend.pdf', bytes(o.getekend_pdf), 'application/pdf')],
                antwoord_aan=antwoord)


def _meld_medewerker(request, o, wat):
    if not (o.opgemaakt_door and o.opgemaakt_door.email):
        return
    url = request.build_absolute_uri(reverse('offertes:detail', args=[o.pk]))
    extra = f'\nReactie van de klant: {o.klant_reactie}\n' if o.klant_reactie else ''
    door = f' door {o.getekend_naam}' if wat == 'ondertekend' else ''
    _mail(f'Offerte {o.nummer} {wat}', f'Offerte {o.nummer} "{o.titel}" voor {o.klant} werd {wat}{door}.\n'
                                        f'{extra}\n{url}\n', o.opgemaakt_door.email)
