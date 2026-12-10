from django.contrib import admin

from .models import BonRegel, Onderhoud, Ontbrekend, Schademelding, Uitleverbon


class BonRegelInline(admin.TabularInline):
    model = BonRegel
    extra = 0


@admin.register(Uitleverbon)
class UitleverbonAdmin(admin.ModelAdmin):
    list_display = ('nummer', 'organisatie', 'opdracht', 'status', 'datum_uit', 'verwacht_retour')
    list_filter = ('organisatie', 'status')
    inlines = [BonRegelInline]


admin.site.register([Schademelding, Ontbrekend, Onderhoud])
