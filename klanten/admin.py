from django.contrib import admin

from .models import Contactpersoon, Klant


class ContactInline(admin.TabularInline):
    model = Contactpersoon
    extra = 0


@admin.register(Klant)
class KlantAdmin(admin.ModelAdmin):
    list_display = ('naam', 'organisatie', 'type', 'gemeente', 'email', 'actief')
    list_filter = ('organisatie', 'type')
    search_fields = ('naam', 'email')
    inlines = [ContactInline]
