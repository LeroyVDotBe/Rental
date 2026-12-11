from .meldingen import misschien_dagoverzicht


class DagoverzichtMiddleware:
    """Dagelijkse taken bij het eerste verzoek van de dag: het dagoverzicht (na 6 uur) en het opkuisen van oude
    projectbestanden."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(request, 'user', None) is not None and request.user.is_authenticated:
            misschien_dagoverzicht(request)
            from planning.opslag import misschien_opkuisen
            misschien_opkuisen(request)
        return response
