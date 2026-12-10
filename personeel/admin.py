from django.contrib import admin

from .models import Afwezigheid, Functie, Medewerker

admin.site.register([Functie, Afwezigheid])


@admin.register(Medewerker)
class MedewerkerAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'organisatie', 'type', 'dagprijs', 'actief')
    list_filter = ('organisatie', 'type')
