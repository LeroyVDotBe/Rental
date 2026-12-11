import logging
import time
from datetime import timedelta
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login, logout, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.core.exceptions import PermissionDenied
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from core.mixins import module_vereist

from . import beveiliging
from .forms import (AanmeldForm, CodeForm, LidmaatschapForm, LoginForm, NieuweGebruikerForm, OrganisatieForm,
                    ProfielForm, RolForm, UitnodigingForm, WachtwoordBevestigForm, WachtwoordForm)
from .models import Gebruiker, Lidmaatschap, Organisatie, Rol, Sessie, Uitnodiging
from .rollen import MODULES, SCHRIJVEN, mag

logger = logging.getLogger(__name__)


TWEESTAP_GELDIG_SECONDEN = 300
TWEESTAP_MAX_FOUTEN = 5


class Inloggen(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def form_valid(self, form):
        user = form.get_user()
        if user.heeft_tweestap:
            # wachtwoord klopt; nog niet aanmelden tot ook de code uit de app klopt
            self.request.session['tweestap_wacht'] = {
                'uid': user.pk, 'backend': user.backend, 'volgende': self.get_redirect_url(),
                'tijd': time.time(), 'fouten': 0,
            }
            return redirect('login_tweestap')
        return super().form_valid(form)


def admin_login(request, extra_context=None):
    """De Django-admin meldt aan via de gewone aanmelding, zodat tweestapsverificatie niet omzeild wordt."""
    volgende = request.GET.get('next') or reverse('admin:index')
    if request.user.is_authenticated:
        if not url_has_allowed_host_and_scheme(volgende, {request.get_host()}, request.is_secure()):
            volgende = reverse('admin:index')
        if request.user.is_staff:
            return redirect(volgende)
        raise PermissionDenied
    return redirect(f"{reverse('login')}?{urlencode({'next': volgende})}")


def inloggen_tweestap(request):
    """Tweede stap van het aanmelden: de code uit de authenticator-app of een herstelcode."""
    wacht = request.session.get('tweestap_wacht')
    gebruiker = None
    if wacht and time.time() - wacht['tijd'] <= TWEESTAP_GELDIG_SECONDEN:
        gebruiker = Gebruiker.objects.filter(pk=wacht['uid'], is_active=True).first()
    if gebruiker is None or not gebruiker.heeft_tweestap:
        request.session.pop('tweestap_wacht', None)
        if wacht:
            messages.warning(request, 'Je aanmelding is verlopen. Meld opnieuw aan.')
        return redirect('login')
    form = CodeForm(request.POST or None)
    fout = None
    if request.method == 'POST' and form.is_valid():
        sleutel = f'2fa:{gebruiker.pk}'
        if beveiliging.geblokkeerd(sleutel, beveiliging.MAX_TWEESTAP):
            fout = 'Te veel foute codes. Wacht een kwartier en probeer dan opnieuw.'
        else:
            soort = beveiliging.verifieer_tweestap(gebruiker, form.cleaned_data['code'])
            if soort:
                request.session.pop('tweestap_wacht', None)
                login(request, gebruiker, backend=wacht['backend'])
                if soort == 'herstel':
                    over = gebruiker.herstelcodes.filter(gebruikt_op=None).count()
                    messages.warning(request, f'Je meldde aan met een herstelcode; er blijven er nog {over} over. '
                                              f'Maak nieuwe aan bij Beveiliging als je ze bijna op zijn.')
                volgende = wacht.get('volgende')
                if not volgende or not url_has_allowed_host_and_scheme(volgende, {request.get_host()},
                                                                         request.is_secure()):
                    volgende = settings.LOGIN_REDIRECT_URL
                return redirect(volgende)
            beveiliging.registreer_mislukt(sleutel)
            wacht['fouten'] += 1
            if wacht['fouten'] >= TWEESTAP_MAX_FOUTEN:
                request.session.pop('tweestap_wacht', None)
                messages.error(request, 'Te veel foute codes. Meld opnieuw aan.')
                return redirect('login')
            request.session['tweestap_wacht'] = wacht
            fout = 'Die code klopt niet. Kijk of de klok van je telefoon juist staat.'
    return render(request, 'accounts/tweestap_login.html', {'form': form, 'fout': fout, 'gebruiker': gebruiker})


@login_required
@require_POST
def wissel_organisatie(request, pk):
    org = get_object_or_404(request.user.organisaties(), pk=pk)
    request.session['organisatie_id'] = org.pk
    request.user.laatste_organisatie = org
    request.user.save(update_fields=['laatste_organisatie'])
    messages.info(request, f'Je werkt nu in {org}.')
    return redirect('dashboard')


@login_required
def profiel(request):
    form = ProfielForm(request.POST or None, instance=request.user, prefix='p')
    pw = WachtwoordForm(request.user, request.POST or None, prefix='w')
    if request.method == 'POST':
        if 'profiel' in request.POST and form.is_valid():
            form.save()
            messages.success(request, 'Profiel opgeslagen.')
            return redirect('profiel')
        if 'wachtwoord' in request.POST and pw.is_valid():
            pw.save()
            update_session_auth_hash(request, pw.user)
            n = beveiliging.trek_sessies_in(request.user, behalve=request.session.session_key)
            messages.success(request, 'Wachtwoord gewijzigd.' + (
                f' Je bent afgemeld op {n} ander{"e" if n != 1 else ""} toestel{"len" if n != 1 else ""}.' if n else ''))
            return redirect('profiel')
    return render(request, 'accounts/profiel.html', {'form': form, 'pw': pw})


# ---------------------------------------------------------------- beveiliging (eigen account)

def _tweestap_verplicht_voor(gebruiker):
    from instellingen.models import Instellingen
    orgs = Organisatie.objects.filter(lidmaatschappen__gebruiker=gebruiker, lidmaatschappen__actief=True, actief=True)
    return list(Organisatie.objects.filter(pk__in=Instellingen.objects.filter(
        tweestap_verplicht=True, organisatie__in=orgs).values('organisatie')))


@login_required
def beveiliging_view(request):
    user = request.user
    huidige = request.session.session_key
    sessies = beveiliging.actieve_sessies(user)
    for s in sessies:
        s.huidige = s.sleutel == huidige
    sessies.sort(key=lambda s: (not s.huidige, -s.laatst_gezien.timestamp()))
    return render(request, 'accounts/beveiliging.html', {
        'sessies': sessies,
        'herstel_over': user.herstelcodes.filter(gebruikt_op=None).count() if user.heeft_tweestap else 0,
        'nieuwe_codes': request.session.pop('nieuwe_herstelcodes', None),
        'verplicht_door': _tweestap_verplicht_voor(user),
        'uit_form': WachtwoordBevestigForm(user, met_code=True, prefix='uit'),
        'codes_form': WachtwoordBevestigForm(user, prefix='codes'),
    })


@login_required
def tweestap_instellen(request):
    user = request.user
    if user.heeft_tweestap:
        return redirect('beveiliging')
    geheim = request.session.get('tweestap_nieuw')
    if not geheim:
        geheim = request.session['tweestap_nieuw'] = beveiliging.nieuw_geheim()
    form = CodeForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        stap = beveiliging.controleer_code(geheim, form.cleaned_data['code'])
        if stap is None:
            form.add_error('code', 'Die code klopt niet. Kijk of de klok van je telefoon juist staat en probeer '
                                   'de volgende code.')
        else:
            from .models import TweeStap
            with transaction.atomic():
                TweeStap.objects.create(gebruiker=user, geheim=geheim, laatste_stap=stap)
                codes = beveiliging.nieuwe_herstelcodes(user)
            request.session.pop('tweestap_nieuw', None)
            n = beveiliging.trek_sessies_in(user, behalve=request.session.session_key)
            request.session['nieuwe_herstelcodes'] = codes
            messages.success(request, 'Tweestapsverificatie staat aan.' + (
                f' Andere toestellen ({n}) zijn afgemeld en vragen voortaan ook een code.' if n else ''))
            return redirect('beveiliging')
    uri = beveiliging.otpauth_uri(geheim, user.username)
    return render(request, 'accounts/tweestap_instellen.html', {
        'form': form, 'qr': beveiliging.qr_svg(uri), 'geheim': beveiliging.geheim_leesbaar(geheim),
        'verplicht_door': _tweestap_verplicht_voor(user),
    })


@login_required
@require_POST
def tweestap_uit(request):
    user = request.user
    if not user.heeft_tweestap:
        return redirect('beveiliging')
    verplicht = _tweestap_verplicht_voor(user)
    if verplicht:
        messages.error(request, f'Uitschakelen kan niet: {", ".join(map(str, verplicht))} vraagt '
                                f'tweestapsverificatie.')
        return redirect('beveiliging')
    form = WachtwoordBevestigForm(user, request.POST, met_code=True, prefix='uit')
    if form.is_valid():
        beveiliging.tweestap_uitschakelen(user)
        messages.success(request, 'Tweestapsverificatie staat uit.')
    else:
        messages.error(request, 'Niet uitgeschakeld: ' + ' '.join(e for f in form.errors.values() for e in f))
    return redirect('beveiliging')


@login_required
@require_POST
def herstelcodes_nieuw(request):
    user = request.user
    form = WachtwoordBevestigForm(user, request.POST, prefix='codes')
    if not user.heeft_tweestap:
        return redirect('beveiliging')
    if form.is_valid():
        request.session['nieuwe_herstelcodes'] = beveiliging.nieuwe_herstelcodes(user)
        messages.success(request, 'Nieuwe herstelcodes aangemaakt; de oude werken niet meer.')
    else:
        messages.error(request, 'Wachtwoord is niet juist.')
    return redirect('beveiliging')


@login_required
@require_POST
def sessie_intrekken(request, pk):
    sessie = get_object_or_404(Sessie, pk=pk, gebruiker=request.user)
    if sessie.sleutel == request.session.session_key:
        return redirect('beveiliging')
    beveiliging._sessie_store()(session_key=sessie.sleutel).delete()
    sessie.delete()
    messages.success(request, f'{sessie.apparaat} is afgemeld.')
    return redirect('beveiliging')


@login_required
@require_POST
def sessies_intrekken(request):
    """Overal afmelden: alle andere toestellen, of met ook_hier=1 ook dit toestel."""
    if request.POST.get('ook_hier'):
        beveiliging.trek_sessies_in(request.user)
        logout(request)
        messages.success(request, 'Je bent op alle toestellen afgemeld.')
        return redirect('login')
    n = beveiliging.trek_sessies_in(request.user, behalve=request.session.session_key)
    messages.success(request, f'Afgemeld op {n} ander{"e" if n != 1 else ""} toestel{"len" if n != 1 else ""}.'
                     if n else 'Er waren geen andere toestellen aangemeld.')
    return redirect('beveiliging')


# ---------------------------------------------------------------- gebruikers

def _mag_beheren(request, lid):
    """Mag de huidige gebruiker dit lidmaatschap aanpassen? Geeft een foutmelding terug of None."""
    if lid.gebruiker_id == request.user.pk:
        return 'Je kan je eigen toegang hier niet aanpassen.'
    if not lid.rol.valt_binnen(request.rol):
        return f'{lid.gebruiker} heeft meer rechten dan jij; enkel een eigenaar kan dit aanpassen.'
    return None


def _laatste_eigenaar(lid, nieuwe_rol=None, actief=True, huidige_rol=None):
    """Zou deze wijziging de organisatie zonder actieve eigenaar achterlaten?"""
    huidige_rol = huidige_rol or lid.rol
    if not huidige_rol.is_eigenaar or (actief and nieuwe_rol is not None and nieuwe_rol.is_eigenaar):
        return False
    return not Lidmaatschap.objects.filter(organisatie=lid.organisatie, actief=True, rol__is_eigenaar=True) \
        .exclude(pk=lid.pk).exists()


@module_vereist('gebruikers')
def gebruikers(request):
    org = request.organisatie
    leden = Lidmaatschap.objects.filter(organisatie=org).select_related('gebruiker', 'rol', 'gebruiker__tweestap') \
        .order_by('-actief', 'gebruiker__first_name', 'gebruiker__username')
    for lid in leden:
        lid.beheerbaar = _mag_beheren(request, lid) is None
    uitnodigingen = [u for u in Uitnodiging.objects.filter(organisatie=org).select_related('rol', 'gebruikt_door')[:50]
                     if u.status == 'open' or u.aangemaakt > timezone.now() - timedelta(days=30)]
    rollen = Rol.objects.filter(organisatie=org).annotate(n_leden=Count('leden'))
    return render(request, 'accounts/gebruikers.html', {
        'leden': leden, 'uitnodigingen': uitnodigingen, 'rollen': rollen,
        'kan_beheren': mag(request.rol, 'gebruikers', True),
        'nieuwe_link': request.session.pop('nieuwe_uitnodiging', None),
    })


@module_vereist('gebruikers', schrijven=True)
def gebruiker_nieuw(request):
    form = NieuweGebruikerForm(request.POST or None, organisatie=request.organisatie, rol_van_aanmaker=request.rol)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        with transaction.atomic():
            gebruiker = Gebruiker(username=d['username'], first_name=d['first_name'],
                                  last_name=d['last_name'], email=d['email'])
            gebruiker.set_password(d['wachtwoord'])
            gebruiker.save()
            Lidmaatschap.objects.create(gebruiker=gebruiker, organisatie=request.organisatie, rol=d['rol'])
        messages.success(request, f'{gebruiker} aangemaakt als {d["rol"]}.')
        return redirect('gebruikers')
    return render(request, 'core/form.html', {
        'form': form, 'titel': 'Account aanmaken', 'annuleer_url': reverse('gebruikers'),
        'uitleg': 'Maakt meteen een account met een wachtwoord dat jij kiest. Liever laat je mensen zelf hun '
                  'account aanmaken via een uitnodiging; dat werkt ook voor wie al een account heeft '
                  'bij een andere organisatie.'})


@module_vereist('gebruikers', schrijven=True)
def gebruiker_wijzig(request, pk):
    lid = get_object_or_404(Lidmaatschap.objects.select_related('gebruiker', 'rol'), pk=pk,
                            organisatie=request.organisatie)
    fout = _mag_beheren(request, lid)
    if fout:
        messages.error(request, fout)
        return redirect('gebruikers')
    oude_rol = lid.rol
    form = LidmaatschapForm(request.POST or None, instance=lid, organisatie=request.organisatie,
                            rol_van_aanmaker=request.rol)
    if request.method == 'POST' and form.is_valid():
        if _laatste_eigenaar(lid, form.cleaned_data['rol'], form.cleaned_data['actief'], huidige_rol=oude_rol):
            messages.error(request, 'Er moet minstens één actieve eigenaar overblijven.')
        else:
            form.save()
            messages.success(request, f'Toegang van {lid.gebruiker} opgeslagen.')
            return redirect('gebruikers')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Toegang van {lid.gebruiker}',
                                              'annuleer_url': reverse('gebruikers')})


@module_vereist('gebruikers', schrijven=True)
@require_POST
def gebruiker_verwijder(request, pk):
    lid = get_object_or_404(Lidmaatschap.objects.select_related('gebruiker', 'rol'), pk=pk,
                            organisatie=request.organisatie)
    fout = _mag_beheren(request, lid) or (
        'Er moet minstens één actieve eigenaar overblijven.' if _laatste_eigenaar(lid, actief=False) else None)
    if fout:
        messages.error(request, fout)
    else:
        lid.delete()
        messages.success(request, f'{lid.gebruiker} heeft geen toegang meer tot {request.organisatie}. '
                                  f'Het account zelf blijft bestaan.')
    return redirect('gebruikers')


@module_vereist('gebruikers', schrijven=True)
@require_POST
def gebruiker_afmelden(request, pk):
    """Meldt een lid af op al zijn toestellen, bv. bij een verloren telefoon of laptop."""
    lid = get_object_or_404(Lidmaatschap.objects.select_related('gebruiker', 'rol'), pk=pk,
                            organisatie=request.organisatie)
    fout = _mag_beheren(request, lid)
    if fout:
        messages.error(request, fout)
    else:
        n = beveiliging.trek_sessies_in(lid.gebruiker)
        messages.success(request, f'{lid.gebruiker} is afgemeld op alle toestellen ({n}).')
    return redirect('gebruikers')


@login_required
@require_POST
def account_beveiliging_reset(request, pk):
    """Superadmin: tweestapsverificatie van een account wissen (verloren telefoon zonder herstelcodes)."""
    if not request.user.is_superuser:
        raise PermissionDenied
    g = get_object_or_404(Gebruiker, pk=pk)
    if g == request.user:
        messages.error(request, 'Je eigen tweestapsverificatie beheer je bij Beveiliging.')
        return redirect('alle_gebruikers')
    beveiliging.tweestap_uitschakelen(g)
    n = beveiliging.trek_sessies_in(g)
    logger.warning('Tweestapsverificatie van %s gewist door %s', g.username, request.user.username)
    messages.success(request, f'Tweestapsverificatie van {g} gewist en afgemeld op {n} toestel(len). '
                              f'Bij de volgende aanmelding kan {g} ze opnieuw instellen.')
    return redirect('alle_gebruikers')


@login_required
def alle_gebruikers(request):
    """Superadmin: alle accounts met hun organisaties."""
    if not request.user.is_superuser:
        raise PermissionDenied
    gebruikers = Gebruiker.objects.select_related('tweestap').prefetch_related(
        Prefetch('lidmaatschappen', queryset=Lidmaatschap.objects.select_related('organisatie', 'rol'))
    ).order_by('username')
    return render(request, 'accounts/alle_gebruikers.html', {'gebruikers': gebruikers})


# ---------------------------------------------------------------- rollen

@module_vereist('gebruikers', schrijven=True)
def rol_bewerk(request, pk=None):
    org = request.organisatie
    rol = get_object_or_404(Rol, pk=pk, organisatie=org) if pk else Rol(organisatie=org)
    if pk and not rol.valt_binnen(request.rol):
        messages.error(request, 'Deze rol heeft meer rechten dan jij; enkel een eigenaar kan hem aanpassen.')
        return redirect('gebruikers')
    if not pk and request.GET.get('kopie'):
        bron = get_object_or_404(Rol, pk=request.GET['kopie'], organisatie=org)
        rol.rechten, rol.alleen_eigen_opdrachten = dict(bron.rechten), bron.alleen_eigen_opdrachten
        rol.beschrijving = bron.beschrijving
        if bron.is_eigenaar:
            rol.rechten = {m: SCHRIJVEN for m in MODULES}
    form = RolForm(request.POST or None, instance=rol, organisatie=org,
                   initial={'naam': f'{bron.naam} (kopie)'} if not pk and request.GET.get('kopie') else None)
    if request.method == 'POST' and form.is_valid():
        nieuw = form.save(commit=False)
        nieuw.organisatie = org
        if not nieuw.valt_binnen(request.rol):
            messages.error(request, 'Je kan een rol geen rechten geven die je zelf niet hebt.')
        else:
            nieuw.save()
            messages.success(request, f'Rol "{nieuw}" opgeslagen.')
            return redirect('gebruikers')
    return render(request, 'accounts/rol_form.html', {'form': form, 'rol': rol})


@module_vereist('gebruikers', schrijven=True)
@require_POST
def rol_verwijder(request, pk):
    rol = get_object_or_404(Rol, pk=pk, organisatie=request.organisatie)
    if rol.is_eigenaar:
        messages.error(request, 'De eigenaarsrol kan niet verwijderd worden.')
    elif not rol.valt_binnen(request.rol):
        messages.error(request, 'Deze rol heeft meer rechten dan jij.')
    elif rol.leden.exists():
        messages.error(request, f'Rol "{rol}" wordt nog gebruikt door {rol.leden.count()} gebruiker(s). '
                                f'Geef hen eerst een andere rol.')
    else:
        rol.delete()
        messages.success(request, f'Rol "{rol}" verwijderd.')
    return redirect('gebruikers')


# ---------------------------------------------------------------- uitnodigingen

def _mail_uitnodiging(request, u, link):
    if not (u.email and settings.EMAIL_HOST):
        return False
    van = request.user.get_full_name() or request.user.username
    try:
        send_mail(
            f'Uitnodiging voor {u.organisatie}',
            f'Hallo{" " + u.naam if u.naam else ""},\n\n{van} nodigt je uit voor {u.organisatie} '
            f'als {u.rol}.\n\nOpen deze link om je account aan te maken of je bestaande account toegang te '
            f'geven:\n{link}\n\nDe link is geldig tot {timezone.localtime(u.verloopt_op):%d/%m/%Y %H:%M} en '
            f'werkt één keer.\n',
            None, [u.email])
        return True
    except Exception:  # noqa: BLE001 - mailfout mag het aanmaken niet tegenhouden
        logger.exception('Uitnodiging mailen mislukt')
        return False


@module_vereist('gebruikers', schrijven=True)
def uitnodiging_nieuw(request):
    form = UitnodigingForm(request.POST or None, organisatie=request.organisatie, rol_van_aanmaker=request.rol)
    if request.method == 'POST' and form.is_valid():
        u = form.save(commit=False)
        u.organisatie = request.organisatie
        u.aangemaakt_door = request.user
        u.verloopt_op = timezone.now() + timedelta(days=form.cleaned_data['geldig_dagen'])
        u.save()
        link = request.build_absolute_uri(reverse('uitnodiging', args=[u.token]))
        request.session['nieuwe_uitnodiging'] = {'link': link, 'voor': u.naam or u.email or str(u.rol),
                                                 'gemaild': _mail_uitnodiging(request, u, link)}
        return redirect('gebruikers')
    return render(request, 'core/form.html', {
        'form': form, 'titel': 'Iemand uitnodigen', 'annuleer_url': reverse('gebruikers'),
        'uitleg': f'Je krijgt een link die je doorstuurt (mail, WhatsApp, ...). Wie de link opent, maakt een '
                  f'account aan of logt in met een bestaand account, en krijgt dan toegang tot '
                  f'{request.organisatie} met de gekozen rol. De link werkt één keer.'})


@module_vereist('gebruikers', schrijven=True)
def uitnodiging_link(request, pk):
    u = get_object_or_404(Uitnodiging, pk=pk, organisatie=request.organisatie)
    if u.status == 'open':
        request.session['nieuwe_uitnodiging'] = {
            'link': request.build_absolute_uri(reverse('uitnodiging', args=[u.token])),
            'voor': u.naam or u.email or str(u.rol), 'gemaild': False}
    return redirect('gebruikers')


@module_vereist('gebruikers', schrijven=True)
@require_POST
def uitnodiging_intrekken(request, pk):
    u = get_object_or_404(Uitnodiging, pk=pk, organisatie=request.organisatie)
    if u.status == 'open':
        u.ingetrokken = True
        u.save(update_fields=['ingetrokken'])
        messages.success(request, 'Uitnodiging ingetrokken; de link werkt niet meer.')
    return redirect('gebruikers')


def _accepteer(request, u, gebruiker):
    with transaction.atomic():
        u = Uitnodiging.objects.select_for_update().get(pk=u.pk)
        if not u.geldig:
            return False
        lid = Lidmaatschap.objects.filter(gebruiker=gebruiker, organisatie=u.organisatie).first()
        if lid is None:
            Lidmaatschap.objects.create(gebruiker=gebruiker, organisatie=u.organisatie, rol=u.rol)
            messages.success(request, f'Welkom! Je hebt nu toegang tot {u.organisatie} als {u.rol}.')
        elif not lid.actief:
            lid.actief, lid.rol = True, u.rol
            lid.save(update_fields=['actief', 'rol'])
            messages.success(request, f'Je toegang tot {u.organisatie} is opnieuw actief ({u.rol}).')
        else:
            messages.info(request, f'Je had al toegang tot {u.organisatie} als {lid.rol}; dat blijft zo.')
        u.gebruikt_door, u.gebruikt_op = gebruiker, timezone.now()
        u.save(update_fields=['gebruikt_door', 'gebruikt_op'])
    request.session['organisatie_id'] = u.organisatie_id
    gebruiker.laatste_organisatie = u.organisatie
    gebruiker.save(update_fields=['laatste_organisatie'])
    return True


def uitnodiging(request, token):
    """Openbare pagina achter de uitnodigingslink."""
    u = Uitnodiging.objects.select_related('organisatie', 'rol').filter(token=token).first()
    if u is None or not u.geldig:
        return render(request, 'accounts/uitnodiging.html', {'ongeldig': True, 'u': u}, status=404 if u is None else 410)
    form = None
    if request.user.is_authenticated:
        if request.method == 'POST':
            if not _accepteer(request, u, request.user):
                return redirect('uitnodiging', token=token)
            return redirect('dashboard')
    else:
        form = AanmeldForm(request.POST or None, initial={'email': u.email})
        if request.method == 'POST' and form.is_valid():
            with transaction.atomic():
                gebruiker = form.save()
                login(request, gebruiker, backend='django.contrib.auth.backends.ModelBackend')
                if not _accepteer(request, u, gebruiker):
                    raise PermissionDenied
            return redirect('dashboard')
    return render(request, 'accounts/uitnodiging.html', {'u': u, 'form': form})


# ---------------------------------------------------------------- organisaties

@module_vereist('organisaties')
def organisaties(request):
    orgs = request.user.organisaties() if not request.user.is_superuser else Organisatie.objects.all()
    orgs = orgs.annotate(n_leden=Count('lidmaatschappen', filter=Q(lidmaatschappen__actief=True)))
    return render(request, 'accounts/organisaties.html', {'organisaties': orgs})


@module_vereist('organisaties', schrijven=True)
def organisatie_nieuw(request):
    form = OrganisatieForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        org = form.save()
        Lidmaatschap.objects.get_or_create(gebruiker=request.user, organisatie=org,
                                           defaults={'rol': Rol.eigenaar_van(org)})
        messages.success(request, f'Organisatie {org} aangemaakt. Je bent er eigenaar van.')
        return redirect('organisaties')
    return render(request, 'core/form.html', {'form': form, 'titel': 'Nieuwe organisatie',
                                              'annuleer_url': '/organisaties/', 'multipart': True})


@module_vereist('organisaties', schrijven=True)
def organisatie_wijzig(request, pk):
    org = get_object_or_404(Organisatie, pk=pk)
    rol = request.user.rol_in(org)
    if not (rol and rol.is_eigenaar):
        messages.error(request, 'Je bent geen eigenaar van deze organisatie.')
        return redirect('organisaties')
    form = OrganisatieForm(request.POST or None, request.FILES or None, instance=org)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Organisatie opgeslagen.')
        return redirect('organisaties')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Organisatie {org}',
                                              'annuleer_url': '/organisaties/', 'multipart': True})
