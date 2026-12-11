from .meldingen import misschien_dagoverzicht


class DagoverzichtMiddleware:
    """Stuurt na het eerste verzoek van de dag (na 6 uur) het dagoverzicht van de organisatie."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(request, 'user', None) is not None and request.user.is_authenticated:
            misschien_dagoverzicht(request)
        return response
