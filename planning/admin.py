from django.contrib import admin

from .models import CrewToewijzing, Opdracht, Reservering


class ReserveringInline(admin.TabularInline):
    model = Reservering
    extra = 0


class CrewInline(admin.TabularInline):
    model = CrewToewijzing
    extra = 0


@admin.register(Opdracht)
class OpdrachtAdmin(admin.ModelAdmin):
    list_display = ('nummer', 'titel', 'organisatie', 'klant', 'status', 'opbouw_start', 'afbraak_einde')
    list_filter = ('organisatie', 'status', 'type')
    search_fields = ('nummer', 'titel', 'klant__naam')
    inlines = [ReserveringInline, CrewInline]
