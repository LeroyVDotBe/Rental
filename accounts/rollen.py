"""Rechten per module.

Elke organisatie heeft haar eigen rollen (model ``accounts.Rol``). Een rol geeft per module een niveau:
0 = geen toegang, 1 = lezen, 2 = lezen en schrijven. De eigenaarsrol mag altijd alles.
"""

GEEN, LEZEN, SCHRIJVEN = 0, 1, 2

# code: (naam, uitleg, (label lezen, label schrijven))
MODULES = {
    'dashboard': ('Dashboard', 'Startpagina met cijfers en meldingen.', ('Zien', 'Zien')),
    'planning': ('Opdrachten & planning', 'Kalender, opdrachten, gereserveerd materiaal en crew.',
                 ('Bekijken', 'Aanmaken en wijzigen')),
    'beschikbaarheid': ('Beschikbaarheid', 'Eigen afwezigheden en beschikbaarheid doorgeven.',
                        ('Bekijken', 'Doorgeven')),
    'inventaris': ('Inventaris', 'Artikels, toestellen, categorieën en keuringen.',
                   ('Bekijken', 'Aanmaken en wijzigen')),
    'magazijn': ('Magazijn', 'Schade, ontbrekend materiaal, onderhoud en externe inhuur.',
                 ('Bekijken', 'Aanmaken en wijzigen')),
    'uitleverbonnen': ('Uitleverbonnen', 'Bonnen maken, laden, uitleveren en retour nemen.',
                       ('Bekijken', 'Maken en verwerken')),
    'klanten': ('Klanten', 'Klanten en contactpersonen.', ('Bekijken', 'Aanmaken en wijzigen')),
    'offertes': ('Offertes', 'Offertes opmaken en versturen (bevat altijd prijzen).',
                 ('Bekijken', 'Aanmaken en wijzigen')),
    'personeel': ('Personeel', 'Medewerkers, freelancers en functies.', ('Bekijken', 'Aanmaken en wijzigen')),
    'prijzen': ('Prijzen, tarieven en kosten', 'Huurprijzen, aankoopwaarde, dagprijzen, crewkost, '
                'herstelkosten en bedragen van projecten. Zonder dit recht worden alle bedragen verborgen.',
                ('Zien', 'Zien en aanpassen')),
    'gebruikers': ('Gebruikers & rollen', 'Gebruikers uitnodigen, rollen toekennen en rollen bewerken.',
                   ('Bekijken', 'Beheren')),
    'instellingen': ('Instellingen', 'Bedrijfsgegevens, werking, lijsten en exports.', ('Bekijken', 'Wijzigen')),
    'organisaties': ('Organisaties', 'Nieuwe organisaties aanmaken en organisaties wijzigen.',
                     ('Bekijken', 'Beheren')),
}

_ALLES = {m: SCHRIJVEN for m in MODULES}

# Standaardrollen die elke nieuwe organisatie krijgt. Daarna vrij aan te passen per organisatie.
# (Ook gebruikt door migratie accounts 0002: enkel gewone data, geen modellen importeren.)
STANDAARD_ROLLEN = [
    {'code': 'eigenaar', 'naam': 'Eigenaar', 'is_eigenaar': True, 'alleen_eigen_opdrachten': False,
     'beschrijving': 'Mag alles, ook rollen, instellingen en organisaties. Kan niet beperkt worden.',
     'rechten': dict(_ALLES)},
    {'code': 'beheerder', 'naam': 'Beheerder', 'is_eigenaar': False, 'alleen_eigen_opdrachten': False,
     'beschrijving': 'Alles binnen de organisatie, inclusief gebruikers en prijzen.',
     'rechten': {**_ALLES, 'instellingen': GEEN, 'organisaties': GEEN}},
    {'code': 'medewerker', 'naam': 'Medewerker', 'is_eigenaar': False, 'alleen_eigen_opdrachten': False,
     'beschrijving': 'Planning, offertes, klanten, inventaris en magazijn.',
     'rechten': {**_ALLES, 'personeel': LEZEN, 'prijzen': LEZEN, 'gebruikers': GEEN, 'instellingen': GEEN,
                 'organisaties': GEEN}},
    {'code': 'magazijn', 'naam': 'Magazijnmedewerker', 'is_eigenaar': False, 'alleen_eigen_opdrachten': False,
     'beschrijving': 'Inventaris, magazijn en uitleverbonnen; planning bekijken. Ziet geen bedragen.',
     'rechten': {'dashboard': LEZEN, 'planning': LEZEN, 'beschikbaarheid': SCHRIJVEN, 'inventaris': SCHRIJVEN,
                 'magazijn': SCHRIJVEN, 'uitleverbonnen': SCHRIJVEN}},
    {'code': 'freelancer', 'naam': 'Freelancer', 'is_eigenaar': False, 'alleen_eigen_opdrachten': True,
     'beschrijving': 'Enkel de eigen planning en de opdrachten waarop hij of zij ingepland staat. '
                     'Ziet geen bedragen.',
     'rechten': {'planning': LEZEN, 'beschikbaarheid': SCHRIJVEN}},
]


def niveau(rol, module):
    if rol is None or module not in MODULES:
        return GEEN
    if rol.is_eigenaar:
        return SCHRIJVEN
    return int((rol.rechten or {}).get(module, GEEN))


def mag(rol, module, schrijven=False):
    """Mag deze rol (een accounts.Rol of None) de module lezen, of schrijven?"""
    return niveau(rol, module) >= (SCHRIJVEN if schrijven else LEZEN)


def alleen_eigen(rol):
    """Ziet deze rol enkel de opdrachten waarop de gebruiker zelf ingepland staat?"""
    return rol is not None and not rol.is_eigenaar and rol.alleen_eigen_opdrachten
