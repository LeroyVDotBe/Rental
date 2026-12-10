from django.contrib import admin

from .models import Offerte, OfferteRegel


class RegelInline(admin.TabularInline):
    model = OfferteRegel
    extra = 0


@admin.register(Offerte)
class OfferteAdmin(admin.ModelAdmin):
    list_display = ('nummer', 'titel', 'organisatie', 'klant', 'status', 'datum')
    list_filter = ('organisatie', 'status')
    inlines = [RegelInline]
