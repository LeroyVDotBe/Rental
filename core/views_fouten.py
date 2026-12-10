from django.shortcuts import render


def geen_toegang(request, exception=None):
    return render(request, 'core/403.html', {'melding': str(exception) if exception else ''}, status=403)
