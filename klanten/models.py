from django.db import models
from django.urls import reverse

from accounts.models import OrganisatieModel


class Klant(OrganisatieModel):
    class Type(models.TextChoices):
        BEDRIJF = 'bedrijf', 'Bedrijf'
        PARTICULIER = 'particulier', 'Particulier'

    class BtwRegime(models.TextChoices):
        NORMAAL = 'normaal', 'Normaal (Belgische btw)'
        MEDECONTRACTANT = 'medecontractant', 'Medecontractant (btw verlegd)'
        INTRACOMMUNAUTAIR = 'intracom', 'Intracommunautair (EU-klant met btw-nr.)'
        EXPORT = 'export', 'Buiten EU'

    type = models.CharField(max_length=12, choices=Type.choices, default=Type.BEDRIJF)
    naam = models.CharField('Naam / bedrijfsnaam', max_length=150)
    btw_nummer = models.CharField('Btw-/ondernemingsnummer', max_length=30, blank=True)
    btw_regime = models.CharField('Btw-regime', max_length=16, choices=BtwRegime.choices, default=BtwRegime.NORMAAL)
    email = models.EmailField('E-mail', blank=True)
    email_facturatie = models.EmailField('E-mail facturatie', blank=True)
    telefoon = models.CharField(max_length=40, blank=True)
    gsm = models.CharField('Gsm', max_length=40, blank=True)
    website = models.CharField(max_length=150, blank=True)
    straat = models.CharField('Straat en nummer', max_length=200, blank=True)
    postcode = models.CharField(max_length=10, blank=True)
    gemeente = models.CharField(max_length=100, blank=True)
    land = models.CharField(max_length=60, default='België')
    standaard_korting = models.DecimalField('Standaardkorting (%)', max_digits=5, decimal_places=2, default=0)
    octopus_klantcode = models.CharField('Klantcode in Octopus', max_length=40, blank=True)
    notities = models.TextField(blank=True)
    actief = models.BooleanField(default=True)

    class Meta:
        ordering = ['naam']
        verbose_name = 'klant'
        verbose_name_plural = 'klanten'

    def __str__(self):
        return self.naam

    def get_absolute_url(self):
        return reverse('klanten:detail', args=[self.pk])

    @property
    def adres_regels(self):
        return [r for r in [self.straat, f'{self.postcode} {self.gemeente}'.strip(), self.land] if r]

    @property
    def kaart_adres(self):
        """Adres op één regel voor een kaart, of '' als er geen straat of gemeente is."""
        if not (self.straat or self.gemeente):
            return ''
        return ', '.join(self.adres_regels)

    @property
    def standaard_btw(self):
        return 21 if self.btw_regime == self.BtwRegime.NORMAAL else 0

    @property
    def btw_vermelding(self):
        return {
            'medecontractant': 'Btw verlegd – medecontractant (art. 20 KB nr. 1).',
            'intracom': 'Btw verlegd – intracommunautaire dienst (art. 21 §2 WBTW).',
            'export': 'Vrijgesteld van Belgische btw – dienst buiten de EU.',
        }.get(self.btw_regime, '')


class Contactpersoon(models.Model):
    klant = models.ForeignKey(Klant, on_delete=models.CASCADE, related_name='contactpersonen')
    naam = models.CharField(max_length=120)
    functie = models.CharField(max_length=80, blank=True)
    email = models.EmailField('E-mail', blank=True)
    telefoon = models.CharField(max_length=40, blank=True)
    hoofdcontact = models.BooleanField(default=False)

    class Meta:
        ordering = ['-hoofdcontact', 'naam']
        verbose_name = 'contactpersoon'
        verbose_name_plural = 'contactpersonen'

    def __str__(self):
        return f'{self.naam} ({self.klant})' if self.functie == '' else f'{self.naam} – {self.functie}'

    @property
    def organisatie_id(self):
        return self.klant.organisatie_id
