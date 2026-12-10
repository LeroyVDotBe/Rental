#!/bin/sh
# Start van de container: rechten op /data, geheime sleutel, migraties, eerste configuratie.
set -e

DATA_DIR="${DATA_DIR:-/data}"

# Als root gestart: zorg dat /data van de app-gebruiker is (ook bij een bind mount) en herstart als 'app'.
if [ "$(id -u)" = "0" ]; then
  mkdir -p "$DATA_DIR"
  chown -R app:app "$DATA_DIR"
  exec setpriv --reuid=app --regid=app --init-groups "$0" "$@"
fi

mkdir -p "$DATA_DIR/media"

# Geheime sleutel: uit DJANGO_SECRET_KEY, anders eenmalig aangemaakt en bewaard op het volume.
if [ -z "$DJANGO_SECRET_KEY" ] && [ ! -s "$DATA_DIR/secret_key" ]; then
  echo "Geen DJANGO_SECRET_KEY opgegeven: nieuwe sleutel aangemaakt in $DATA_DIR/secret_key"
  python -c "import secrets; print(secrets.token_urlsafe(64))" > "$DATA_DIR/secret_key"
  chmod 600 "$DATA_DIR/secret_key"
fi

python manage.py migrate --noinput
python manage.py opstart

exec "$@"
