import secrets

from django.db import models
from django.db.models import Sum
from django.urls import reverse

from accounts.models import OrganisatieModel

STANDAARD_CATEGORIEEN = [
    ('Licht', 'lightbulb'),
    ('Geluid', 'speaker'),
    ('Video', 'display'),
    ('Bekabeling', 'plug'),
    ('Truss & Rigging', 'bounding-box'),
    ('SFX', 'stars'),
    ('Overige', 'box-seam'),
]


class Categorie(OrganisatieModel):
    naam = models.CharField(max_length=80)
    icoon = models.CharField('Icoon (Bootstrap Icons)', max_length=40, default='box-seam', blank=True)
    volgorde = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['volgorde', 'naam']
        verbose_name = 'categorie'
        verbose_name_plural = 'categorieën'
        unique_together = ('organisatie', 'naam')

    def __str__(self):
        return self.naam

    @classmethod
    def maak_standaard(cls, organisatie):
        for i, (naam, icoon) in enumerate(STANDAARD_CATEGORIEEN):
            cls.objects.get_or_create(organisatie=organisatie, naam=naam, defaults={'icoon': icoon, 'volgorde': i})


class Locatie(OrganisatieModel):
    naam = models.CharField('Magazijnlocatie', max_length=100, help_text='Bv. "Magazijn 1 – Rek B – Vak 3"')
    omschrijving = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['naam']
        verbose_name = 'magazijnlocatie'
        verbose_name_plural = 'magazijnlocaties'
        unique_together = ('organisatie', 'naam')

    def __str__(self):
        return self.naam


def nieuwe_code(prefix='T'):
    return f'{prefix}{secrets.token_hex(4).upper()}'


class Artikel(OrganisatieModel):
    class Soort(models.TextChoices):
        SERIE = 'serie', 'Individuele toestellen (met serienummer)'
        AANTAL = 'aantal', 'Op aantal (zonder serienummer)'
        VERBRUIK = 'verbruik', 'Verbruiksmateriaal'

    naam = models.CharField(max_length=150)
    code = models.CharField(
        'Artikel-/scancode', max_length=60, blank=True,
        help_text='Code voor QR, barcode, RFID of NFC. Wordt automatisch ingevuld indien leeg.',
    )
    categorie = models.ForeignKey(Categorie, on_delete=models.PROTECT, related_name='artikelen')
    soort = models.CharField(max_length=10, choices=Soort.choices, default=Soort.AANTAL)
    merk = models.CharField(max_length=80, blank=True)
    model = models.CharField(max_length=80, blank=True)
    omschrijving = models.TextField(blank=True)
    locatie = models.ForeignKey(Locatie, null=True, blank=True, on_delete=models.SET_NULL, related_name='artikelen')
    aantal = models.PositiveIntegerField(
        'Aantal in bezit', default=0, help_text='Enkel voor artikelen op aantal.'
    )
    voorraad = models.DecimalField(
        'Voorraad', max_digits=10, decimal_places=2, default=0, help_text='Enkel voor verbruiksmateriaal.'
    )
    eenheid = models.CharField(max_length=20, default='stuk', help_text='Bv. stuk, rol, liter, doos')
    min_voorraad = models.DecimalField('Minimale voorraad', max_digits=10, decimal_places=2, default=0)
    huurprijs_dag = models.DecimalField('Verhuurprijs per dag (excl. btw)', max_digits=10, decimal_places=2, default=0)
    verkoopprijs = models.DecimalField(
        'Verkoopprijs per eenheid (excl. btw)', max_digits=10, decimal_places=2, default=0,
        help_text='Voor verbruiksmateriaal dat aangerekend wordt.',
    )
    aankoopprijs = models.DecimalField('Aankoopprijs (per stuk)', max_digits=10, decimal_places=2, default=0)
    gewicht_kg = models.DecimalField('Gewicht (kg)', max_digits=8, decimal_places=2, null=True, blank=True)
    vermogen_w = models.PositiveIntegerField('Vermogen (W)', null=True, blank=True)
    keuring_interval_maanden = models.PositiveIntegerField(
        'Keuringsinterval (maanden)', null=True, blank=True,
        help_text='Bv. 12 voor jaarlijkse keuring van hijsmiddelen of elektrische toestellen.',
    )
    octopus_code = models.CharField('Artikelcode in Octopus', max_length=40, blank=True)
    actief = models.BooleanField(default=True)

    class Meta:
        ordering = ['categorie__volgorde', 'naam']
        verbose_name = 'artikel'
        verbose_name_plural = 'artikelen'

    def __str__(self):
        return self.naam

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = nieuwe_code('A')
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('inventaris:artikel_detail', args=[self.pk])

    @property
    def is_serie(self):
        return self.soort == self.Soort.SERIE

    @property
    def is_verbruik(self):
        return self.soort == self.Soort.VERBRUIK

    def totaal_in_bezit(self):
        if self.is_serie:
            return self.toestellen.exclude(status__in=['verloren', 'afgeschreven']).count()
        if self.is_verbruik:
            return self.voorraad
        return self.aantal

    def inzetbaar_aantal(self):
        """Aantal dat (los van de planning) gebruikt kan worden."""
        if self.is_serie:
            return self.toestellen.filter(status__in=['beschikbaar', 'uitgegeven']).count()
        if self.is_verbruik:
            return int(self.voorraad)
        from magazijn.models import Ontbrekend, Schademelding
        defect = Schademelding.objects.filter(
            artikel=self, toestel__isnull=True, status__in=['open', 'in_herstel']
        ).aggregate(s=Sum('aantal'))['s'] or 0
        weg = Ontbrekend.objects.filter(
            artikel=self, toestel__isnull=True, status='open'
        ).aggregate(s=Sum('aantal'))['s'] or 0
        return max(self.aantal - defect - weg, 0)

    def aantal_buiten(self):
        from magazijn.models import BonRegel
        return sum(r.buiten for r in BonRegel.objects.filter(
            artikel=self, bon__status__in=['uitgegeven', 'deels_retour']))

    @property
    def onder_minimum(self):
        return self.is_verbruik and self.min_voorraad and self.voorraad < self.min_voorraad

    def aankoopwaarde(self):
        if self.is_serie:
            totaal = 0
            for t in self.toestellen.exclude(status__in=['verloren', 'afgeschreven']):
                totaal += t.aankoopprijs if t.aankoopprijs is not None else self.aankoopprijs
            return totaal
        return self.aankoopprijs * self.totaal_in_bezit()


class Toestel(OrganisatieModel):
    class Status(models.TextChoices):
        BESCHIKBAAR = 'beschikbaar', 'Beschikbaar'
        UITGEGEVEN = 'uitgegeven', 'Uitgegeven'
        ONDERHOUD = 'onderhoud', 'In onderhoud'
        DEFECT = 'defect', 'Defect'
        VERLOREN = 'verloren', 'Verloren / ontbrekend'
        AFGESCHREVEN = 'afgeschreven', 'Afgeschreven'

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name='toestellen')
    serienummer = models.CharField(max_length=80, blank=True)
    code = models.CharField('Scancode (QR)', max_length=40, blank=True, help_text='Leeg laten voor automatische code.')
    rfid_tag = models.CharField('RFID/NFC-tag', max_length=80, blank=True)
    status = models.CharField(max_length=15, choices=Status.choices, default=Status.BESCHIKBAAR)
    locatie = models.ForeignKey(Locatie, null=True, blank=True, on_delete=models.SET_NULL, related_name='toestellen')
    aankoopdatum = models.DateField(null=True, blank=True)
    aankoopprijs = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    laatste_keuring = models.DateField(null=True, blank=True)
    volgende_keuring = models.DateField(null=True, blank=True)
    notities = models.TextField(blank=True)

    class Meta:
        ordering = ['artikel__naam', 'serienummer']
        verbose_name = 'toestel'
        verbose_name_plural = 'toestellen'

    def __str__(self):
        sn = self.serienummer or self.code
        return f'{self.artikel.naam} – {sn}'

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = nieuwe_code('T')
            while Toestel.objects.filter(organisatie=self.organisatie, code=self.code).exists():
                self.code = nieuwe_code('T')
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('inventaris:toestel_detail', args=[self.pk])

    @property
    def keuring_vervallen(self):
        from django.utils import timezone
        return self.volgende_keuring and self.volgende_keuring < timezone.localdate()


class Voorraadmutatie(OrganisatieModel):
    """Logboek van voorraadwijzigingen voor verbruiksmateriaal."""

    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name='mutaties')
    hoeveelheid = models.DecimalField(max_digits=10, decimal_places=2, help_text='Positief = bij, negatief = af')
    reden = models.CharField(max_length=200)
    gebruiker = models.ForeignKey('accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL)

    class Meta:
        ordering = ['-aangemaakt']
        verbose_name = 'voorraadmutatie'
        verbose_name_plural = 'voorraadmutaties'


class Kist(OrganisatieModel):
    """Flightcase, kabelkist, ... met een vaste inhoud. Scan de kist en de hele inhoud gaat mee of komt terug."""

    naam = models.CharField(max_length=100, help_text='Bv. "MH-kist 1" of "Kabelkist A"')
    code = models.CharField('Scancode (QR)', max_length=40, blank=True,
                            help_text='Leeg laten voor een automatische code.')
    omschrijving = models.CharField(max_length=200, blank=True)
    locatie = models.ForeignKey(Locatie, null=True, blank=True, on_delete=models.SET_NULL, related_name='kisten')
    gewicht_kg = models.DecimalField('Gewicht lege kist (kg)', max_digits=8, decimal_places=2, null=True, blank=True)
    actief = models.BooleanField(default=True)

    class Meta:
        ordering = ['naam']
        verbose_name = 'kist'
        verbose_name_plural = 'kisten'
        unique_together = ('organisatie', 'naam')

    def __str__(self):
        return self.naam

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = nieuwe_code('K')
            while Kist.objects.filter(organisatie=self.organisatie, code=self.code).exists():
                self.code = nieuwe_code('K')
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('inventaris:kist_detail', args=[self.pk])

    def inhoud_per_artikel(self):
        """{artikel: aantal} van wat in de kist hoort."""
        res = {}
        for i in self.inhoud.all():
            res[i.artikel] = res.get(i.artikel, 0) + (1 if i.toestel_id else i.aantal)
        return res

    @property
    def samenvatting(self):
        return ', '.join(f'{n:g} × {a}' for a, n in self.inhoud_per_artikel().items()) or 'leeg'


class KistInhoud(models.Model):
    """Wat in een kist hoort: een specifiek toestel (met serienummer) of een aantal van een artikel."""

    kist = models.ForeignKey(Kist, on_delete=models.CASCADE, related_name='inhoud')
    artikel = models.ForeignKey(Artikel, on_delete=models.CASCADE, related_name='in_kisten')
    toestel = models.ForeignKey(Toestel, null=True, blank=True, on_delete=models.CASCADE, related_name='in_kist')
    aantal = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['artikel__naam', 'toestel__serienummer']
        verbose_name = 'kistinhoud'
        verbose_name_plural = 'kistinhoud'
        constraints = [
            # een toestel zit in hoogstens één kist
            models.UniqueConstraint(fields=['toestel'], condition=models.Q(toestel__isnull=False),
                                    name='toestel_in_een_kist'),
            models.UniqueConstraint(fields=['kist', 'artikel'], condition=models.Q(toestel__isnull=True),
                                    name='artikel_eenmaal_per_kist'),
        ]

    def __str__(self):
        return str(self.toestel) if self.toestel_id else f'{self.aantal} × {self.artikel}'


def zoek_kist(organisatie, code):
    code = (code or '').strip()
    return Kist.objects.filter(organisatie=organisatie, code__iexact=code).first() if code else None


def zoek_code(organisatie, code):
    """Zoekt een toestel of artikel op scancode, serienummer of RFID/NFC-tag."""
    code = (code or '').strip()
    if not code:
        return None, None
    toestel = Toestel.objects.filter(organisatie=organisatie).filter(
        models.Q(code__iexact=code) | models.Q(serienummer__iexact=code) | models.Q(rfid_tag__iexact=code)
    ).select_related('artikel').first()
    if toestel:
        return toestel.artikel, toestel
    artikel = Artikel.objects.filter(organisatie=organisatie, code__iexact=code).first()
    return artikel, None
