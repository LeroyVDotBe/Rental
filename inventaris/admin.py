from django.contrib import admin

from .models import Artikel, Categorie, Locatie, Toestel, Voorraadmutatie


class ToestelInline(admin.TabularInline):
    model = Toestel
    extra = 0
    fields = ('serienummer', 'code', 'rfid_tag', 'status', 'locatie')


@admin.register(Artikel)
class ArtikelAdmin(admin.ModelAdmin):
    list_display = ('naam', 'organisatie', 'categorie', 'soort', 'aantal', 'voorraad', 'huurprijs_dag', 'actief')
    list_filter = ('organisatie', 'categorie', 'soort', 'actief')
    search_fields = ('naam', 'code')
    inlines = [ToestelInline]


admin.site.register([Categorie, Locatie, Voorraadmutatie])


@admin.register(Toestel)
class ToestelAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'organisatie', 'status', 'code', 'volgende_keuring')
    list_filter = ('organisatie', 'status')
    search_fields = ('serienummer', 'code', 'rfid_tag', 'artikel__naam')
