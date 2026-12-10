# S&L Rental Manager – productie-image (Django + Gunicorn + WhiteNoise, SQLite op volume /data)
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_DEBUG=0 \
    DATA_DIR=/data \
    PORT=8000 \
    TZ=Europe/Brussels

WORKDIR /app

RUN useradd --create-home --uid 1000 --shell /usr/sbin/nologin app

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Windows-regeleindes wegwerken (voor de zekerheid) en statische bestanden verzamelen.
# De sleutel hieronder dient enkel voor deze build-stap; bij het draaien wordt een echte sleutel gebruikt.
RUN sed -i 's/\r$//' docker/entrypoint.sh \
 && chmod +x docker/entrypoint.sh \
 && DJANGO_SECRET_KEY=enkel-voor-collectstatic DATA_DIR=/tmp python manage.py collectstatic --noinput \
 && mkdir -p /data \
 && chown -R app:app /data

VOLUME ["/data"]
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/gezond/', timeout=4)"

ENTRYPOINT ["/app/docker/entrypoint.sh"]
CMD ["sh", "-c", "exec gunicorn config.wsgi:application --bind 0.0.0.0:${PORT} --workers ${GUNICORN_WORKERS:-2} --threads ${GUNICORN_THREADS:-4} --timeout 120 --access-logfile - --error-logfile -"]
