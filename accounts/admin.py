from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Gebruiker, Inlogpoging, Lidmaatschap, Organisatie, Rol, Sessie, Uitnodiging


class LidmaatschapInline(admin.TabularInline):
    model = Lidmaatschap
    extra = 0


@admin.register(Gebruiker)
class GebruikerAdmin(UserAdmin):
    inlines = [LidmaatschapInline]
    fieldsets = UserAdmin.fieldsets + (('S&L', {'fields': ('telefoon',)}),)


@admin.register(Organisatie)
class OrganisatieAdmin(admin.ModelAdmin):
    list_display = ('naam', 'ondernemingsnummer', 'actief')
    inlines = [LidmaatschapInline]


@admin.register(Rol)
class RolAdmin(admin.ModelAdmin):
    list_display = ('naam', 'organisatie', 'is_eigenaar', 'alleen_eigen_opdrachten')
    list_filter = ('organisatie',)


@admin.register(Uitnodiging)
class UitnodigingAdmin(admin.ModelAdmin):
    list_display = ('organisatie', 'naam', 'email', 'rol', 'aangemaakt', 'verloopt_op', 'gebruikt_op', 'ingetrokken')
    list_filter = ('organisatie',)
    readonly_fields = ('token',)


@admin.register(Sessie)
class SessieAdmin(admin.ModelAdmin):
    list_display = ('gebruiker', 'apparaat', 'ip', 'aangemaakt', 'laatst_gezien')
    fields = readonly_fields = ('gebruiker', 'ip', 'user_agent', 'aangemaakt', 'laatst_gezien')


@admin.register(Inlogpoging)
class InlogpogingAdmin(admin.ModelAdmin):
    list_display = ('sleutel', 'tijd')
    list_filter = ('tijd',)
