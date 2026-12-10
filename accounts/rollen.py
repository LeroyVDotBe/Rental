"""Rechtenmatrix per module.

Per module: (rollen die mogen lezen, rollen die mogen schrijven).
"""
from .models import Rol

E, B, M, W, F = Rol.EIGENAAR, Rol.BEHEERDER, Rol.MEDEWERKER, Rol.MAGAZIJN, Rol.FREELANCER
ALLE_INTERN = {E, B, M, W}

MODULES = {
    'dashboard': (ALLE_INTERN, ALLE_INTERN),
    'inventaris': (ALLE_INTERN, {E, B, M, W}),
    'inventaris_prijzen': ({E, B, M}, {E, B}),
    'planning': (ALLE_INTERN | {F}, {E, B, M}),
    'klanten': ({E, B, M}, {E, B, M}),
    'offertes': ({E, B, M}, {E, B, M}),
    'personeel': ({E, B, M}, {E, B}),
    'beschikbaarheid': (ALLE_INTERN | {F}, ALLE_INTERN | {F}),
    'magazijn': (ALLE_INTERN, {E, B, M, W}),
    'uitleverbonnen': (ALLE_INTERN, {E, B, M, W}),
    'gebruikers': ({E, B}, {E, B}),
    'organisaties': ({E}, {E}),
    'instellingen': ({E}, {E}),
}


def mag(rol, module, schrijven=False):
    if rol is None or module not in MODULES:
        return False
    lezen, schrijf = MODULES[module]
    return rol in (schrijf if schrijven else lezen)
