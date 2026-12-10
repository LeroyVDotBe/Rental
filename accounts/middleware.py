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
