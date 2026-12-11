from django.contrib.auth.signals import user_logged_in, user_logged_out
from django.dispatch import receiver


@receiver(user_logged_in, dispatch_uid='sessie_aanmelden')
def _aangemeld(sender, request, user, **kwargs):
    if request is not None and hasattr(request, 'session'):
        from .beveiliging import registreer_sessie
        registreer_sessie(request, user)


@receiver(user_logged_out, dispatch_uid='sessie_afmelden')
def _afgemeld(sender, request, user, **kwargs):
    if request is not None and getattr(request, 'session', None) is not None and request.session.session_key:
        from .models import Sessie
        Sessie.objects.filter(sleutel=request.session.session_key).delete()
