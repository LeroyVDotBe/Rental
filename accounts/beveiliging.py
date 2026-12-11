"""Beveiliging: tweestapsverificatie (TOTP), herstelcodes, sessiebeheer en het afremmen van raadpogingen."""
import base64
import hashlib
import hmac
import re
import secrets
import struct
import time
from datetime import timedelta
from importlib import import_module
from urllib.parse import quote

from django.conf import settings
from django.utils import timezone

# ---------------------------------------------------------------- TOTP (RFC 6238)

STAP_SECONDEN = 30


def nieuw_geheim():
    return base64.b32encode(secrets.token_bytes(20)).decode()


def _code(geheim, teller):
    sleutel = base64.b32decode(geheim + '=' * (-len(geheim) % 8), casefold=True)
    h = hmac.new(sleutel, struct.pack('>Q', teller), hashlib.sha1).digest()
    o = h[-1] & 0x0F
    return f'{(struct.unpack(">I", h[o:o + 4])[0] & 0x7FFFFFFF) % 1_000_000:06d}'


def huidige_stap(nu=None):
    return int((time.time() if nu is None else nu) // STAP_SECONDEN)


def controleer_code(geheim, code, na_stap=0, nu=None):
    """Geeft de tijdstap van een geldige code terug (1 stap speling voor een klok die wat afwijkt), anders None.

    Codes van stappen tot en met ``na_stap`` zijn al gebruikt en worden geweigerd.
    """
    code = re.sub(r'\s', '', code or '')
    if not re.fullmatch(r'\d{6}', code):
        return None
    s = huidige_stap(nu)
    for stap in (s, s - 1, s + 1):
        if stap > na_stap and hmac.compare_digest(_code(geheim, stap), code):
            return stap
    return None


def otpauth_uri(geheim, account):
    uitgever = settings.TWEESTAP_UITGEVER
    return (f'otpauth://totp/{quote(uitgever)}:{quote(account)}?secret={geheim}&issuer={quote(uitgever)}'
            f'&algorithm=SHA1&digits=6&period={STAP_SECONDEN}')


def qr_svg(tekst):
    import qrcode
    import qrcode.image.svg
    return qrcode.make(tekst, image_factory=qrcode.image.svg.SvgPathImage, box_size=10, border=2) \
        .to_string(encoding='unicode')


def geheim_leesbaar(geheim):
    return ' '.join(geheim[i:i + 4] for i in range(0, len(geheim), 4))


def verifieer_tweestap(gebruiker, code):
    """Controleert een app-code of herstelcode. Geeft 'app', 'herstel' of None terug."""
    from .models import TweeStap
    ts = TweeStap.objects.filter(gebruiker=gebruiker).first()
    if ts is None:
        return None
    stap = controleer_code(ts.geheim, code, na_stap=ts.laatste_stap)
    # atomair: een code kan maar één keer gebruikt worden, ook bij twee gelijktijdige pogingen
    if stap is not None and TweeStap.objects.filter(pk=ts.pk, laatste_stap__lt=stap).update(laatste_stap=stap):
        return 'app'
    if gebruik_herstelcode(gebruiker, code):
        return 'herstel'
    return None


# ---------------------------------------------------------------- herstelcodes

_HERSTEL_TEKENS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'  # zonder 0/O en 1/I


def _normaliseer(code):
    return re.sub(r'[^A-Z0-9]', '', (code or '').upper())


def _herstel_hash(code):
    return hmac.new(settings.SECRET_KEY.encode(), _normaliseer(code).encode(), hashlib.sha256).hexdigest()


def nieuwe_herstelcodes(gebruiker, aantal=10):
    """Vervangt alle herstelcodes van de gebruiker en geeft de nieuwe (leesbare) codes terug."""
    from .models import HerstelCode
    codes = []
    for _ in range(aantal):
        c = ''.join(secrets.choice(_HERSTEL_TEKENS) for _ in range(10))
        codes.append(f'{c[:5]}-{c[5:]}')
    HerstelCode.objects.filter(gebruiker=gebruiker).delete()
    HerstelCode.objects.bulk_create(HerstelCode(gebruiker=gebruiker, code_hash=_herstel_hash(c)) for c in codes)
    return codes


def gebruik_herstelcode(gebruiker, code):
    from .models import HerstelCode
    if len(_normaliseer(code)) != 10:
        return False
    return bool(HerstelCode.objects.filter(gebruiker=gebruiker, code_hash=_herstel_hash(code), gebruikt_op=None)
                .update(gebruikt_op=timezone.now()))


def tweestap_uitschakelen(gebruiker):
    from .models import HerstelCode, TweeStap
    TweeStap.objects.filter(gebruiker=gebruiker).delete()
    HerstelCode.objects.filter(gebruiker=gebruiker).delete()


# ---------------------------------------------------------------- raadpogingen afremmen

VENSTER_MINUTEN = 15
MAX_PER_GEBRUIKER = 10
MAX_PER_IP = 50
MAX_TWEESTAP = 10


def client_ip(request):
    if settings.IP_HEADER:
        waarde = request.META.get(settings.IP_HEADER, '')
        if waarde:
            return waarde.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR') or None


def _poging_sleutels(request, gebruikersnaam):
    sleutels = [f'gebr:{(gebruikersnaam or "").strip().lower()[:150]}']
    ip = client_ip(request) if request is not None else None
    if ip:
        sleutels.append(f'ip:{ip}')
    return sleutels


def geblokkeerd(sleutel, maximum):
    from .models import Inlogpoging
    grens = timezone.now() - timedelta(minutes=VENSTER_MINUTEN)
    return Inlogpoging.objects.filter(sleutel=sleutel, tijd__gte=grens).count() >= maximum


def aanmelden_geblokkeerd(request, gebruikersnaam):
    gebr, *ip = _poging_sleutels(request, gebruikersnaam)
    return geblokkeerd(gebr, MAX_PER_GEBRUIKER) or any(geblokkeerd(s, MAX_PER_IP) for s in ip)


def registreer_mislukt(*sleutels):
    from .models import Inlogpoging
    Inlogpoging.objects.bulk_create(Inlogpoging(sleutel=s) for s in sleutels)
    if secrets.randbelow(50) == 0:  # af en toe opruimen
        Inlogpoging.objects.filter(tijd__lt=timezone.now() - timedelta(days=1)).delete()


def aanmelden_mislukt(request, gebruikersnaam):
    registreer_mislukt(*_poging_sleutels(request, gebruikersnaam))


def aanmelden_gelukt(gebruikersnaam):
    from .models import Inlogpoging
    Inlogpoging.objects.filter(sleutel=f'gebr:{(gebruikersnaam or "").strip().lower()[:150]}').delete()


# ---------------------------------------------------------------- sessies

SESSIE_BIJWERKEN_SECONDEN = 300


def _sessie_store():
    return import_module(settings.SESSION_ENGINE).SessionStore


def _db_sessies():
    return settings.SESSION_ENGINE in ('django.contrib.sessions.backends.db',
                                       'django.contrib.sessions.backends.cached_db')


def registreer_sessie(request, gebruiker):
    """Houdt bij welk toestel met welke sessie aangemeld is (bij aanmelden en daarna om de paar minuten)."""
    from .models import Sessie
    if not request.session.session_key:
        request.session.save()
    nu = timezone.now()
    Sessie.objects.update_or_create(
        sleutel=request.session.session_key,
        defaults={'gebruiker': gebruiker, 'ip': client_ip(request),
                  'user_agent': request.META.get('HTTP_USER_AGENT', '')[:300], 'laatst_gezien': nu},
        create_defaults={'gebruiker': gebruiker, 'ip': client_ip(request),
                         'user_agent': request.META.get('HTTP_USER_AGENT', '')[:300], 'laatst_gezien': nu,
                         'aangemaakt': nu},
    )
    request.session['sessie_gezien'] = time.time()


def actieve_sessies(gebruiker):
    """De nog geldige sessies van een gebruiker; verlopen sessies worden opgeruimd."""
    from .models import Sessie
    sessies = list(Sessie.objects.filter(gebruiker=gebruiker))
    if _db_sessies() and sessies:
        from django.contrib.sessions.models import Session
        geldig = set(Session.objects.filter(session_key__in=[s.sleutel for s in sessies],
                                            expire_date__gt=timezone.now()).values_list('session_key', flat=True))
        verlopen = [s.pk for s in sessies if s.sleutel not in geldig]
        if verlopen:
            Sessie.objects.filter(pk__in=verlopen).delete()
        sessies = [s for s in sessies if s.sleutel in geldig]
    return sessies


def trek_sessies_in(gebruiker, behalve=None):
    """Meldt de gebruiker af op alle toestellen (behalve de sessie ``behalve``). Geeft het aantal terug."""
    from .models import Sessie
    store = _sessie_store()
    sleutels = set(Sessie.objects.filter(gebruiker=gebruiker).values_list('sleutel', flat=True))
    if _db_sessies():
        # ook sessies van voor het bijhouden van toestellen
        from django.contrib.sessions.models import Session
        for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
            if s.get_decoded().get('_auth_user_id') == str(gebruiker.pk):
                sleutels.add(s.session_key)
    sleutels.discard(behalve)
    sleutels.discard(None)
    for sleutel in sleutels:
        store(session_key=sleutel).delete()
    Sessie.objects.filter(gebruiker=gebruiker, sleutel__in=sleutels).delete()
    return len(sleutels)
