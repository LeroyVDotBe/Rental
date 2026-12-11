import io
import os
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.http import HttpResponse
from django.template.loader import render_to_string
from django.utils import timezone

TWEE = Decimal('0.01')


def rond(bedrag):
    return Decimal(bedrag or 0).quantize(TWEE, rounding=ROUND_HALF_UP)


def volgend_nummer(model, organisatie, prefix, veld='nummer'):
    """Opeenvolgend nummer per organisatie en per jaar, bv. OF-2026-0007."""
    begin = f'{prefix}-{timezone.localdate().year}-'
    laatste = (
        model.objects.filter(organisatie=organisatie, **{f'{veld}__startswith': begin})
        .order_by(f'-{veld}')
        .values_list(veld, flat=True)
        .first()
    )
    volgnr = 1
    if laatste:
        try:
            volgnr = int(laatste.rsplit('-', 1)[1]) + 1
        except (ValueError, IndexError):
            volgnr = model.objects.filter(organisatie=organisatie).count() + 1
    return f'{begin}{volgnr:04d}'


def _link_callback(uri, rel):
    if uri.startswith('data:'):
        return uri
    if uri.startswith(settings.MEDIA_URL) or uri.startswith('/' + settings.MEDIA_URL):
        pad = os.path.join(settings.MEDIA_ROOT, uri.split(settings.MEDIA_URL, 1)[1])
        return pad
    if uri.startswith('/' + settings.STATIC_URL) or uri.startswith(settings.STATIC_URL):
        rel_pad = uri.split(settings.STATIC_URL, 1)[1]
        for d in settings.STATICFILES_DIRS:
            pad = os.path.join(d, rel_pad)
            if os.path.exists(pad):
                return pad
    return uri


def maak_pdf(template, context, request=None):
    """Rendert een template naar PDF-bytes, of None bij een fout."""
    from xhtml2pdf import pisa

    html = render_to_string(template, context, request=request)
    buffer = io.BytesIO()
    resultaat = pisa.CreatePDF(html, dest=buffer, encoding='utf-8', link_callback=_link_callback)
    return None if resultaat.err else buffer.getvalue()


def pdf_bytes_response(inhoud, bestandsnaam, download=False):
    resp = HttpResponse(inhoud, content_type='application/pdf')
    soort = 'attachment' if download else 'inline'
    resp['Content-Disposition'] = f'{soort}; filename="{bestandsnaam}"'
    return resp


def pdf_response(template, context, bestandsnaam, request=None, download=False):
    inhoud = maak_pdf(template, context, request)
    if inhoud is None:
        return HttpResponse('Fout bij het maken van de PDF.', status=500)
    return pdf_bytes_response(inhoud, bestandsnaam, download)


def qr_svg(data, schaal=8):
    import qrcode
    import qrcode.image.svg

    img = qrcode.make(data, image_factory=qrcode.image.svg.SvgPathImage, box_size=schaal, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode('utf-8')


def qr_png_datauri(data):
    import base64

    import qrcode

    img = qrcode.make(data, box_size=6, border=1)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()


def veilige_volgende(request, standaard):
    """Geeft de 'volgende'-URL uit POST/GET terug als die naar deze site wijst, anders de standaard."""
    from django.utils.http import url_has_allowed_host_and_scheme
    volgende = request.POST.get('volgende') or request.GET.get('volgende')
    if volgende and url_has_allowed_host_and_scheme(volgende, allowed_hosts={request.get_host()},
                                                     require_https=request.is_secure()):
        return volgende
    return standaard
