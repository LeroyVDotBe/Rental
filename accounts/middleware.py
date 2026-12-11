import time

from django.contrib import messages
from django.shortcuts import redirect
from django.urls import Resolver404, resolve

from .models import Organisatie


class OrganisatieMiddleware:
    """Bepaalt de actieve organisatie en rol van de ingelogde gebruiker.

    Alle data wordt in de views gefilterd op ``request.organisatie``; een
    gebruiker kan enkel organisaties kiezen waarvan hij lid is.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.organisatie = None
        request.rol = None
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            toegestaan = user.organisaties()
            org_id = request.session.get('organisatie_id')
            org = toegestaan.filter(pk=org_id).first() if org_id else None
            if org is None and user.laatste_organisatie_id:
                org = toegestaan.filter(pk=user.laatste_organisatie_id).first()
            if org is None:
                org = toegestaan.first()
            if org is not None:
                request.session['organisatie_id'] = org.pk
                request.organisatie = org
                request.rol = user.rol_in(org)
        return self.get_response(request)


class BeveiligingMiddleware:
    """Houdt aangemelde toestellen bij en dwingt tweestapsverificatie af waar de organisatie dat vraagt."""

    VRIJ = {'tweestap_instellen', 'logout', 'wissel_organisatie', 'gezond', 'login', 'login_tweestap'}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            from .beveiliging import SESSIE_BIJWERKEN_SECONDEN, registreer_sessie
            if time.time() - request.session.get('sessie_gezien', 0) > SESSIE_BIJWERKEN_SECONDEN:
                registreer_sessie(request, user)
            if self._tweestap_ontbreekt(request, user):
                naam = getattr(resolve_or_none(request.path_info), 'url_name', None)
                if naam not in self.VRIJ and not request.path_info.startswith(('/static/', '/media/')):
                    messages.warning(request, f'{request.organisatie} vraagt tweestapsverificatie. Stel ze eerst in '
                                              f'om verder te gaan.')
                    return redirect('tweestap_instellen')
        return self.get_response(request)

    @staticmethod
    def _tweestap_ontbreekt(request, user):
        org = getattr(request, 'organisatie', None)
        if org is None:
            return False
        from instellingen.models import Instellingen
        return Instellingen.voor(org).tweestap_verplicht and not user.heeft_tweestap


def resolve_or_none(pad):
    try:
        return resolve(pad)
    except Resolver404:
        return None
