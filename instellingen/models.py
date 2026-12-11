import re
from datetime import time

from django.core.exceptions import ValidationError
from django.db import models

STANDAARD_BON_VOORWAARDEN = (
    'De ontvanger verklaart het materiaal in goede staat ontvangen te hebben en is er verantwoordelijk voor tot de '
    'retour. Schade en ontbrekend materiaal kunnen aangerekend worden.'
)


def valideer_kleur(waarde):
    if not re.fullmatch(r'#[0-9a-fA-F]{6}', waarde or ''):
        raise ValidationError('Geef een kleur in als #RRGGBB, bv. #3ecf74.')


class Instellingen(models.Model):
    """Configureerbare werking per organisatie. Wordt automatisch aangemaakt (zie voor())."""

    class Boeking(models.TextChoices):
        BLOKKEREN = 'blokkeren', 'Blokkeren (aanbevolen)'
        WAARSCHUWEN = 'waarschuwen', 'Enkel waarschuwen, toch toelaten'

    class Keuring(models.TextChoices):
        WAARSCHUWEN = 'waarschuwen', 'Waarschuwen'
        BLOKKEREN = 'blokkeren', 'Blokkeren: toestel kan niet mee'

    organisatie = models.OneToOneField('accounts.Organisatie', on_delete=models.CASCADE, related_name='instellingen')

    # weergave
    app_naam = models.CharField('Naam van de app', max_length=60, default='Rental Manager',
                                help_text='Getoond in de zijbalk.')
    accentkleur = models.CharField(max_length=7, default='#3ecf74', validators=[valideer_kleur],
                                   help_text='Kleur van knoppen, links en accenten. Handig om organisaties uit elkaar '
                                             'te houden.')

    # planning
    opbouw_uur = models.TimeField('Standaard start opbouw', default=time(8, 0),
                                  help_text='Voorgesteld uur bij een nieuwe opdracht vanuit de kalender.')
    afbraak_uur = models.TimeField('Standaard einde afbraak', default=time(23, 59))
    dubbele_boekingen = models.CharField('Bij een tekort aan materiaal', max_length=12, choices=Boeking.choices,
                                         default=Boeking.BLOKKEREN)

    # offertes
    offerte_geldigheid_dagen = models.PositiveIntegerField('Geldigheid offerte (dagen)', default=30)

    # magazijn
    keuring_vervallen = models.CharField('Toestel met vervallen keuring', max_length=12, choices=Keuring.choices,
                                         default=Keuring.WAARSCHUWEN)
    bon_groeperen_vanaf = models.PositiveIntegerField(
        'Uitleverbon per categorie indelen vanaf ... regels', default=30,
        help_text='Kleinere bonnen tonen het materiaal als één lijst. 0 = altijd per categorie indelen.')
    bon_voorwaarden = models.TextField('Tekst onderaan de uitleverbon', default=STANDAARD_BON_VOORWAARDEN, blank=True)

    # waarschuwingen
    keuring_waarschuwing_dagen = models.PositiveIntegerField('Keuring melden ... dagen op voorhand', default=30)
    overboeking_horizon_dagen = models.PositiveIntegerField('Overboekingen controleren tot ... dagen vooruit',
                                                            default=60)
    crew_bevestiging_dagen = models.PositiveIntegerField('Onbevestigde crew melden ... dagen op voorhand', default=7)
    vertrek_dagen = models.PositiveIntegerField('Magazijn: "te vertrekken" voor de komende ... dagen', default=2)
    uitlever_dagen = models.PositiveIntegerField('Magazijn: "nog uit te leveren" standaard ... dagen vooruit',
                                                 default=14)

    # e-mailmeldingen (enkel als er een mailserver ingesteld is)
    mail_crew = models.BooleanField(
        'Crew mailen bij inplannen, wijzigen en annuleren', default=True,
        help_text='Een medewerker met een e-mailadres krijgt een mail als hij of zij ingepland, verplaatst of '
                  'uitgepland wordt, en als de opdracht bevestigd of geannuleerd wordt. De projectleider krijgt een '
                  'mail als iemand zijn inplanning bevestigt.')
    mail_offerte_klant = models.BooleanField(
        'Getekende offerte naar de klant mailen', default=True,
        help_text='Na het online tekenen krijgt de klant een kopie van de getekende offerte (PDF).')
    mail_dagoverzicht = models.BooleanField(
        'Dagelijks overzicht mailen', default=True,
        help_text='Elke ochtend een mail met wat aandacht vraagt: vervallen keuringen, open crewposities, '
                  'materiaal dat te laat terug is, in te huren materiaal, ... en de opdrachten van vandaag en '
                  'morgen. Er wordt niets gestuurd als er niets te melden is.')
    dagoverzicht_aan = models.CharField(
        'Dagoverzicht naar', max_length=500, blank=True,
        help_text="E-mailadressen, gescheiden door komma's. Leeg = de eigenaars en beheerders.")
    laatste_dagoverzicht = models.DateField(null=True, blank=True, editable=False)

    # projectbestanden
    bestanden_quotum_mb = models.PositiveIntegerField(
        'Maximale opslag voor bestanden (MB)', default=2048,
        help_text='Samen voor alle opdrachten. Zit je aan het maximum, dan kan je pas uploaden na het opkuisen '
                  'van oude bestanden (Instellingen → Opslag). 0 = geen limiet.')
    bestanden_bewaren_maanden = models.PositiveIntegerField(
        'Bestanden automatisch verwijderen na ... maanden', default=0,
        help_text='Bestanden van afgeronde en geannuleerde opdrachten worden zoveel maanden na het einde van de '
                  'opdracht automatisch verwijderd. Lopende opdrachten blijven altijd ongemoeid. 0 = nooit.')
    laatste_opkuis = models.DateField(null=True, blank=True, editable=False)

    # beveiliging
    tweestap_verplicht = models.BooleanField(
        'Tweestapsverificatie verplicht', default=False,
        help_text='Iedereen met toegang tot deze organisatie moet bij het aanmelden ook een code uit een '
                  'authenticator-app ingeven. Wie dat nog niet ingesteld heeft, moet dat eerst doen.')

    gewijzigd = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'instellingen'
        verbose_name_plural = 'instellingen'

    def __str__(self):
        return f'Instellingen {self.organisatie}'

    @classmethod
    def voor(cls, organisatie):
        if organisatie is None:
            return cls()
        try:
            return organisatie.instellingen
        except cls.DoesNotExist:
            inst, _ = cls.objects.get_or_create(organisatie=organisatie)
            organisatie.instellingen = inst
            return inst

    def groepeer_bon(self, regels):
        """[(categorie of None, regels)]: enkel per categorie bij grote bonnen."""
        regels = list(regels)
        if len(regels) < self.bon_groeperen_vanaf:
            return [(None, regels)] if regels else []
        groepen = {}
        for r in regels:
            groepen.setdefault(r.artikel.categorie, []).append(r)
        return list(groepen.items())

    @property
    def blokkeer_tekort(self):
        return self.dubbele_boekingen == self.Boeking.BLOKKEREN

    @property
    def accent(self):
        """De accentkleur, of de standaardkleur als de ingevulde waarde (nog) ongeldig is."""
        return self.accentkleur if re.fullmatch(r'#[0-9a-fA-F]{6}', self.accentkleur or '') else '#3ecf74'

    @property
    def accent_rgb(self):
        k = self.accent.lstrip('#')
        return ', '.join(str(int(k[i:i + 2], 16)) for i in (0, 2, 4))

    @property
    def accent_licht(self):
        """Heel lichte tint van de accentkleur (achtergrond van tussentitels in PDF's)."""
        k = self.accent.lstrip('#')
        return '#' + ''.join(f'{int(int(k[i:i + 2], 16) * .12 + 255 * .88):02x}' for i in (0, 2, 4))

    @property
    def accent_donker(self):
        k = self.accent.lstrip('#')
        return '#' + ''.join(f'{int(int(k[i:i + 2], 16) * .8):02x}' for i in (0, 2, 4))
