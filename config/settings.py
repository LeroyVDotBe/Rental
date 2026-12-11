"""
Instellingen voor S&L Rental Manager.
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _env_lijst(naam, standaard=''):
    return [x.strip() for x in os.environ.get(naam, standaard).split(',') if x.strip()]


def _env_bool(naam, standaard='0'):
    return os.environ.get(naam, standaard).strip().lower() in ('1', 'true', 'ja', 'yes', 'on')


# Map voor alles wat bewaard moet blijven (database, uploads, geheime sleutel).
# In de container is dit /data (een volume); lokaal de projectmap.
DATA_DIR = Path(os.environ.get('DATA_DIR', BASE_DIR))

DEBUG = _env_bool('DJANGO_DEBUG', '1')


def _geheime_sleutel():
    if os.environ.get('DJANGO_SECRET_KEY'):
        return os.environ['DJANGO_SECRET_KEY']
    bestand = DATA_DIR / 'secret_key'  # wordt door docker/entrypoint.sh aangemaakt
    if bestand.exists():
        return bestand.read_text().strip()
    if DEBUG:
        return 'django-insecure-1_dq8o6m0@dp(3wpgt#%10g#&@#$3e6s8ml*t!^6^d6*78gm=1'
    raise RuntimeError('Stel DJANGO_SECRET_KEY in of zorg voor een bestand secret_key in DATA_DIR.')


SECRET_KEY = _geheime_sleutel()
ALLOWED_HOSTS = _env_lijst('DJANGO_ALLOWED_HOSTS', '*') + ['localhost', '127.0.0.1']  # localhost: healthcheck
# Volledige adressen waarmee de app bereikt wordt, bv. https://rental.voorbeeld.be (nodig voor formulieren achter HTTPS)
CSRF_TRUSTED_ORIGINS = _env_lijst('DJANGO_CSRF_TRUSTED_ORIGINS')

# Achter een reverse proxy (Traefik, Nginx Proxy Manager, Caddy …) die HTTPS afhandelt
if _env_bool('DJANGO_ACHTER_PROXY'):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
    USE_X_FORWARDED_HOST = True
if _env_bool('DJANGO_HTTPS'):
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = int(os.environ.get('DJANGO_HSTS_SECONDEN', 60 * 60 * 24 * 30))
    if _env_bool('DJANGO_ACHTER_PROXY'):
        # http -> https doorsturen; de healthcheck in de container blijft op gewone http werken
        SECURE_SSL_REDIRECT = True
        SECURE_REDIRECT_EXEMPT = [r'^gezond/$']

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',
    'django.contrib.humanize',
    'accounts',
    'core',
    'inventaris',
    'klanten',
    'personeel',
    'planning',
    'offertes',
    'magazijn',
    'instellingen',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
    'accounts.middleware.OrganisatieMiddleware',
    'accounts.middleware.BeveiligingMiddleware',
    'core.middleware.DagoverzichtMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'accounts.context_processors.organisatie',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': DATA_DIR / 'db.sqlite3',
        'OPTIONS': {
            # WAL + immediate transacties: meerdere gelijktijdige gebruikers zonder "database is locked"
            'timeout': 20,
            'transaction_mode': 'IMMEDIATE',
            'init_command': 'PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;',
        },
    }
}

AUTH_USER_MODEL = 'accounts.Gebruiker'

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator'},
]

LANGUAGE_CODE = 'nl-be'
TIME_ZONE = 'Europe/Brussels'
USE_I18N = True
USE_TZ = True
USE_THOUSAND_SEPARATOR = True

STATIC_URL = 'static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'
MEDIA_URL = 'media/'
MEDIA_ROOT = DATA_DIR / 'media'
STORAGES = {
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage' if DEBUG
                    else 'whitenoise.storage.CompressedManifestStaticFilesStorage'},
}
# Uploads (logo's) laat Django zelf serveren; volstaat voor deze kleine hoeveelheid bestanden.
SERVEER_MEDIA = _env_bool('DJANGO_SERVEER_MEDIA', '1')
# Projectbestanden (showfiles, parkeerkaarten, ...) staan in DATA_DIR/bestanden en gaan enkel via een view
# met rechtencontrole naar buiten. Let op: een Cloudflare-tunnel laat (gratis) maximaal 100 MB per upload toe.
MAX_BESTAND_MB = int(os.environ.get('DJANGO_MAX_BESTAND_MB', '100'))
# Oude projectbestanden dagelijks opkuisen volgens de bewaartermijn per organisatie (0 = enkel via `manage.py opkuisen`).
OPKUIS_AUTOMATISCH = _env_bool('DJANGO_OPKUIS_AUTOMATISCH', '1')

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

LOGIN_URL = 'login'
LOGIN_REDIRECT_URL = 'dashboard'
LOGOUT_REDIRECT_URL = 'login'

MESSAGE_TAGS = {40: 'danger'}

LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'handlers': {'console': {'class': 'logging.StreamHandler'}},
    'root': {'handlers': ['console'], 'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO')},
    'loggers': {'django': {'handlers': ['console'], 'level': os.environ.get('DJANGO_LOG_LEVEL', 'INFO'),
                           'propagate': False}},
}

# E-mail (optioneel, voor uitnodigingen). Zonder EMAIL_HOST wordt er niets gemaild; je kopieert de link dan zelf.
EMAIL_HOST = os.environ.get('EMAIL_HOST', '')
EMAIL_PORT = int(os.environ.get('EMAIL_PORT', '587'))
EMAIL_HOST_USER = os.environ.get('EMAIL_HOST_USER', '')
EMAIL_HOST_PASSWORD = os.environ.get('EMAIL_HOST_PASSWORD', '')
EMAIL_USE_TLS = _env_bool('EMAIL_USE_TLS', '1')
EMAIL_USE_SSL = _env_bool('EMAIL_USE_SSL', '0')
DEFAULT_FROM_EMAIL = os.environ.get('DEFAULT_FROM_EMAIL') or EMAIL_HOST_USER or 'webmaster@localhost'
EMAIL_TIMEOUT = 15
# Adres van de app voor links in mails die niet vanuit een verzoek vertrekken (bv. het commando dagoverzicht).
# Dagoverzicht automatisch versturen bij het eerste bezoek van de dag (anders: commando 'dagoverzicht' via cron).
DAGOVERZICHT_AUTOMATISCH = _env_bool('DJANGO_DAGOVERZICHT_AUTOMATISCH', '1')
BASIS_URL = os.environ.get('DJANGO_BASIS_URL') or (CSRF_TRUSTED_ORIGINS[0] if CSRF_TRUSTED_ORIGINS else '')

# Beveiliging
# Header met het echte IP-adres van de bezoeker achter een proxy, bv. HTTP_CF_CONNECTING_IP (Cloudflare) of
# HTTP_X_REAL_IP. Leeg = het IP van de rechtstreekse verbinding. Gebruikt voor het blokkeren van raadpogingen en
# in het overzicht van aangemelde toestellen.
IP_HEADER = os.environ.get('DJANGO_IP_HEADER', '').strip()
SESSION_COOKIE_AGE = int(os.environ.get('DJANGO_SESSIE_DAGEN', '14')) * 24 * 3600
TWEESTAP_UITGEVER = os.environ.get('TWEESTAP_UITGEVER', 'Rental Manager')

