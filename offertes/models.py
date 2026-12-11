from datetime import timedelta
from decimal import Decimal

from django.db import models
from django.urls import reverse
from django.utils import timezone

from accounts.models import OrganisatieModel
from core.utils import rond

BTW_KEUZES = [
    (Decimal('21.0'), '21%'),
    (Decimal('12.0'), '12%'),
    (Decimal('6.0'), '6%'),
    (Decimal('0.0'), '0% (verlegd / vrijgesteld)'),
]


def standaard_geldigheid():
    return timezone.localdate() + timedelta(days=30)


class Offerte(OrganisatieModel):
    class Status(models.TextChoices):
        CONCEPT = 'concept', 'Concept'
        VERZONDEN = 'verzonden', 'Verzonden'
        AANVAARD = 'aanvaard', 'Aanvaard'
        GEWEIGERD = 'geweigerd', 'Geweigerd'
        OMGEZET = 'omgezet', 'Omgezet naar opdracht'

    nummer = models.CharField(max_length=30, blank=True)
    titel = models.CharField(max_length=150)
    klant = models.ForeignKey('klanten.Klant', on_delete=models.PROTECT, related_name='offertes')
    contactpersoon = models.ForeignKey(
        'klanten.Contactpersoon', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.CONCEPT)
    datum = models.DateField(default=timezone.localdate)
    geldig_tot = models.DateField(default=standaard_geldigheid)
    type = models.CharField('Soort opdracht', max_length=10, choices=[('crew', 'Opdracht met crew'),
                                                                     ('verhuur', 'Losse verhuur')], default='crew')
    locatie_naam = models.CharField('Locatie / zaal', max_length=150, blank=True)
    locatie_adres = models.CharField('Adres locatie', max_length=250, blank=True)
    opbouw_start = models.DateTimeField('Start opbouw / ophaling', null=True, blank=True)
    event_start = models.DateTimeField('Start evenement', null=True, blank=True)
    event_einde = models.DateTimeField('Einde evenement', null=True, blank=True)
    afbraak_einde = models.DateTimeField('Einde afbraak / terugbrengen', null=True, blank=True)
    korting_pct = models.DecimalField('Globale korting (%)', max_digits=5, decimal_places=2, default=0)
    inleiding = models.TextField(blank=True, help_text='Tekst bovenaan de offerte.')
    opmerkingen = models.TextField(blank=True, help_text='Tekst onderaan de offerte.')
    opgemaakt_door = models.ForeignKey('accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL)
    opdracht = models.OneToOneField(
        'planning.Opdracht', null=True, blank=True, on_delete=models.SET_NULL, related_name='offerte'
    )
    octopus_nummer = models.CharField('Offerte-/factuurnummer Octopus', max_length=40, blank=True)

    # online bekijken en ondertekenen door de klant
    teken_token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)
    link_aangemaakt = models.DateTimeField(null=True, blank=True, editable=False)
    bekeken_op = models.DateTimeField('Eerst bekeken door klant', null=True, blank=True, editable=False)
    getekend_op = models.DateTimeField(null=True, blank=True, editable=False)
    getekend_naam = models.CharField('Getekend door', max_length=120, blank=True, editable=False)
    getekend_email = models.EmailField(blank=True, editable=False)
    getekend_ip = models.GenericIPAddressField(null=True, blank=True, editable=False)
    handtekening = models.TextField(blank=True, editable=False)
    getekende_versie = models.CharField(max_length=64, blank=True, editable=False)
    getekend_pdf = models.BinaryField(null=True, blank=True, editable=False)
    klant_reactie = models.TextField('Reactie van de klant', blank=True, editable=False)

    class Meta:
        ordering = ['-datum', '-nummer']
        verbose_name = 'offerte'
        verbose_name_plural = 'offertes'

    def __str__(self):
        return f'{self.nummer} {self.titel}'.strip()

    def get_absolute_url(self):
        return reverse('offertes:detail', args=[self.pk])

    @property
    def is_open(self):
        return self.status in (self.Status.CONCEPT, self.Status.VERZONDEN)

    @property
    def verlopen(self):
        return self.is_open and self.geldig_tot < timezone.localdate()

    def totalen(self):
        regels = list(self.regels.all())
        factor = (Decimal('100') - (self.korting_pct or 0)) / Decimal('100')
        per_soort = {}
        per_btw = {}
        subtotaal = Decimal('0')
        for r in regels:
            netto = r.netto
            subtotaal += netto
            per_soort[r.get_soort_display()] = per_soort.get(r.get_soort_display(), Decimal('0')) + netto
            na_korting = netto * factor
            per_btw.setdefault(r.btw_pct, Decimal('0'))
            per_btw[r.btw_pct] += na_korting
        subtotaal = rond(subtotaal)
        korting = rond(subtotaal * (Decimal('1') - factor))
        excl = subtotaal - korting
        btw_lijnen = []
        btw_totaal = Decimal('0')
        for pct in sorted(per_btw, reverse=True):
            basis = rond(per_btw[pct])
            bedrag = rond(basis * pct / Decimal('100'))
            btw_totaal += bedrag
            btw_lijnen.append({'pct': pct, 'basis': basis, 'bedrag': bedrag})
        return {
            'per_soort': {k: rond(v) for k, v in per_soort.items()},
            'subtotaal': subtotaal,
            'korting': korting,
            'excl': excl,
            'btw': btw_lijnen,
            'btw_totaal': rond(btw_totaal),
            'incl': rond(excl + btw_totaal),
        }

    @property
    def totaal_excl(self):
        return self.totalen()['excl']

    @property
    def is_getekend(self):
        return self.getekend_op is not None

    @property
    def kan_getekend_worden(self):
        return (self.status in (self.Status.CONCEPT, self.Status.VERZONDEN) and not self.is_getekend
                and self.geldig_tot >= timezone.localdate() and self.organisatie.actief)

    def versie(self):
        """Vingerafdruk van de inhoud, zodat een klant nooit een andere versie tekent dan hij zag."""
        import hashlib
        import json
        velden = [self.nummer, self.titel, self.klant_id, str(self.datum), str(self.geldig_tot), self.locatie_naam,
                  self.locatie_adres, str(self.opbouw_start), str(self.event_start), str(self.event_einde),
                  str(self.afbraak_einde), str(self.korting_pct), self.inleiding, self.opmerkingen]
        regels = [[r.soort, r.omschrijving, str(r.aantal), str(r.dagen), str(r.eenheidsprijs), str(r.korting_pct),
                   str(r.btw_pct)] for r in self.regels.all()]
        data = json.dumps([velden, regels, self.organisatie.offerte_voorwaarden], default=str)
        return hashlib.sha256(data.encode()).hexdigest()


class OfferteRegel(models.Model):
    class Soort(models.TextChoices):
        MATERIAAL = 'materiaal', 'Materiaal'
        VERBRUIK = 'verbruik', 'Verbruiksmateriaal'
        PERSONEEL = 'personeel', 'Personeel'
        TRANSPORT = 'transport', 'Transport'
        OVERIGE = 'overige', 'Overige'

    offerte = models.ForeignKey(Offerte, on_delete=models.CASCADE, related_name='regels')
    volgorde = models.PositiveIntegerField(default=0)
    soort = models.CharField(max_length=10, choices=Soort.choices, default=Soort.MATERIAAL)
    artikel = models.ForeignKey('inventaris.Artikel', null=True, blank=True, on_delete=models.SET_NULL)
    functie = models.ForeignKey('personeel.Functie', null=True, blank=True, on_delete=models.SET_NULL)
    omschrijving = models.CharField(max_length=250)
    aantal = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    dagen = models.DecimalField(max_digits=6, decimal_places=2, default=1)
    eenheidsprijs = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    korting_pct = models.DecimalField('Korting %', max_digits=5, decimal_places=2, default=0)
    btw_pct = models.DecimalField('Btw %', max_digits=4, decimal_places=1, choices=BTW_KEUZES, default=Decimal('21.0'))

    class Meta:
        ordering = ['volgorde', 'id']
        verbose_name = 'offerteregel'
        verbose_name_plural = 'offerteregels'

    def __str__(self):
        return self.omschrijving

    @property
    def bruto(self):
        return (self.aantal or 0) * (self.dagen or 0) * (self.eenheidsprijs or 0)

    @property
    def netto(self):
        return rond(self.bruto * (Decimal('100') - (self.korting_pct or 0)) / Decimal('100'))
