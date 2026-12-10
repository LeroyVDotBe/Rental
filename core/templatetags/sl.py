from decimal import Decimal, InvalidOperation

from django import template
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def euro(waarde):
    if waarde in (None, ''):
        return '€ 0,00'
    try:
        waarde = Decimal(waarde)
    except (InvalidOperation, TypeError, ValueError):
        return waarde
    s = f'{waarde:,.2f}'.replace(',', 'X').replace('.', ',').replace('X', '.')
    return f'€ {s}'


@register.filter
def getal(waarde):
    """Toont 2,00 als 2 en 2,50 als 2,5."""
    try:
        waarde = Decimal(waarde)
    except (InvalidOperation, TypeError, ValueError):
        return waarde
    s = f'{waarde.normalize():f}'
    return s.replace('.', ',')


STATUS_KLEUREN = {
    # opdrachten
    'optie': 'warning', 'bevestigd': 'success', 'lopend': 'info', 'afgerond': 'secondary',
    'geannuleerd': 'danger',
    # offertes
    'concept': 'secondary', 'verzonden': 'info', 'aanvaard': 'success', 'geweigerd': 'danger',
    'omgezet': 'primary',
    # toestellen
    'beschikbaar': 'success', 'uitgegeven': 'info', 'onderhoud': 'warning', 'defect': 'danger',
    'verloren': 'danger', 'afgeschreven': 'secondary',
    # bonnen
    'deels_retour': 'warning', 'retour': 'success',
    # schade / ontbrekend / onderhoud
    'open': 'danger', 'in_herstel': 'warning', 'hersteld': 'success', 'teruggevonden': 'success',
    'doorgerekend': 'secondary', 'gepland': 'info', 'bezig': 'warning', 'uitgevoerd': 'success',
    # facturatie
    'te_factureren': 'warning', 'gefactureerd': 'success', 'niet_factureren': 'secondary',
    # externe inhuur
    'te_regelen': 'danger', 'aangevraagd': 'warning', 'ontvangen': 'info', 'teruggebracht': 'secondary',
}


@register.simple_tag
def status_badge(obj, veld='status'):
    waarde = getattr(obj, veld)
    label = getattr(obj, f'get_{veld}_display')()
    kleur = STATUS_KLEUREN.get(waarde, 'secondary')
    return mark_safe(f'<span class="badge text-bg-{kleur} badge-status">{label}</span>')


@register.filter
def veldtype(veld):
    return veld.field.widget.__class__.__name__


@register.simple_tag(takes_context=True)
def url_met(context, **kwargs):
    """Huidige querystring met aangepaste parameters."""
    params = context['request'].GET.copy()
    for k, v in kwargs.items():
        if v in (None, ''):
            params.pop(k, None)
        else:
            params[k] = v
    return '?' + params.urlencode()


@register.filter
def kolom(obj, spec):
    attr, _, filt = spec.partition('|')
    v = getattr(obj, attr, '')
    if callable(v):
        v = v()
    if filt == 'euro':
        return euro(v)
    return v


@register.filter
def breed(veld):
    """Velden die over de volle breedte van het formulier mogen."""
    return veld.field.widget.__class__.__name__ in ('Textarea', 'CheckboxSelectMultiple')


@register.filter
def get(d, sleutel):
    try:
        return d.get(sleutel)
    except AttributeError:
        return None
