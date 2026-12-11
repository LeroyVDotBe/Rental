import calendar
from datetime import date

from django.db import models
from django.urls import reverse

from accounts.models import OrganisatieModel


def plus_maanden(d: date, maanden: int) -> date:
    m = d.month - 1 + maanden
    jaar, maand = d.year + m // 12, m % 12 + 1
    return date(jaar, maand, min(d.day, calendar.monthrange(jaar, maand)[1]))


class Uitleverbon(OrganisatieModel):
    class Status(models.TextChoices):
        CONCEPT = 'concept', 'Concept'
        UITGEGEVEN = 'uitgegeven', 'Uitgegeven'
        DEELS_RETOUR = 'deels_retour', 'Gedeeltelijk retour'
        RETOUR = 'retour', 'Volledig retour'

    nummer = models.CharField(max_length=30, blank=True)
    opdracht = models.ForeignKey('planning.Opdracht', on_delete=models.PROTECT, related_name='uitleverbonnen')
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.CONCEPT)
    omschrijving = models.CharField(max_length=150, blank=True, help_text='Bv. "Levering 1 – podium" of "Extra kabels"')
    datum_uit = models.DateTimeField('Datum uitgifte')
    verwacht_retour = models.DateTimeField('Verwachte retour')
    locatie = models.CharField('Leveringslocatie', max_length=250, blank=True)
    ontvanger_naam = models.CharField('Naam ontvanger', max_length=120, blank=True)
    handtekening = models.TextField(blank=True, editable=False)
    getekend_op = models.DateTimeField(null=True, blank=True, editable=False)
    uitgegeven_door = models.ForeignKey(
        'accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', editable=False
    )
    opmerkingen = models.TextField(blank=True)

    class Meta:
        ordering = ['-datum_uit']
        verbose_name = 'uitleverbon'
        verbose_name_plural = 'uitleverbonnen'

    def __str__(self):
        return self.nummer

    def get_absolute_url(self):
        return reverse('magazijn:bon_detail', args=[self.pk])

    @property
    def klant(self):
        return self.opdracht.klant

    @property
    def is_open(self):
        return self.status in (self.Status.UITGEGEVEN, self.Status.DEELS_RETOUR)

    def totaal_buiten(self):
        return sum(r.buiten for r in self.regels.all())

    def werk_status_bij(self):
        if self.status == self.Status.CONCEPT:
            return
        regels = [r for r in self.regels.all() if not r.is_verbruik]
        buiten = sum(r.buiten for r in regels)
        verwerkt = sum(r.aantal_retour + r.aantal_ontbrekend for r in regels)
        if buiten == 0:
            self.status = self.Status.RETOUR
            from django.utils import timezone
            self.kisten.filter(terug_op__isnull=True).update(terug_op=timezone.now())
        elif verwerkt > 0:
            self.status = self.Status.DEELS_RETOUR
        else:
            self.status = self.Status.UITGEGEVEN
        self.save(update_fields=['status'])


class BonRegel(models.Model):
    bon = models.ForeignKey(Uitleverbon, on_delete=models.CASCADE, related_name='regels')
    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.PROTECT, related_name='bonregels')
    toestel = models.ForeignKey(
        'inventaris.Toestel', null=True, blank=True, on_delete=models.PROTECT, related_name='bonregels'
    )
    aantal = models.DecimalField(max_digits=10, decimal_places=2, default=1)
    aantal_geladen = models.DecimalField(
        max_digits=10, decimal_places=2, default=0,
        help_text='Aangevinkt / gescand als effectief geladen (enkel bij een conceptbon).')
    extern = models.BooleanField('Extern ingehuurd', default=False)
    kist = models.ForeignKey('inventaris.Kist', null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='bonregels', help_text='Meegegaan in deze kist.')
    aantal_retour = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    aantal_beschadigd = models.DecimalField(
        max_digits=10, decimal_places=2, default=0, help_text='Deel van het retour dat beschadigd terugkwam.'
    )
    aantal_ontbrekend = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    opmerking = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['artikel__categorie__volgorde', 'artikel__naam', 'toestel__serienummer']
        verbose_name = 'bonregel'
        verbose_name_plural = 'bonregels'

    def __str__(self):
        return f'{self.aantal} × {self.toestel or self.artikel}'

    @property
    def is_verbruik(self):
        return self.artikel.soort == 'verbruik'

    @property
    def geladen(self):
        return self.aantal_geladen >= self.aantal

    @property
    def buiten(self):
        if self.bon.status == Uitleverbon.Status.CONCEPT or self.is_verbruik:
            return 0
        return max(self.aantal - self.aantal_retour - self.aantal_ontbrekend, 0)


class BonKist(models.Model):
    """Een kist die met een bon meegaat. Zegt hoeveel kisten buiten zijn, niet welke toestellen erin zitten."""

    bon = models.ForeignKey(Uitleverbon, on_delete=models.CASCADE, related_name='kisten')
    kist = models.ForeignKey('inventaris.Kist', on_delete=models.CASCADE, related_name='bonkisten')
    geladen = models.BooleanField(default=False)
    terug_op = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['kist__naam']
        verbose_name = 'kist op bon'
        verbose_name_plural = 'kisten op bon'
        constraints = [models.UniqueConstraint(fields=['bon', 'kist'], name='kist_eenmaal_per_bon')]

    def __str__(self):
        return f'{self.kist} op {self.bon}'

    @property
    def buiten(self):
        return self.bon.status != Uitleverbon.Status.CONCEPT and self.terug_op is None


class Retourbeweging(models.Model):
    """Logboek van (gedeeltelijke) retouren."""

    regel = models.ForeignKey(BonRegel, on_delete=models.CASCADE, related_name='retouren')
    datum = models.DateTimeField(auto_now_add=True)
    gebruiker = models.ForeignKey('accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL)
    retour = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    beschadigd = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    ontbrekend = models.DecimalField(max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['-datum']


class _StatusSync(OrganisatieModel):
    """Houdt de oorspronkelijke status bij om eenmalige acties uit te voeren."""

    class Meta:
        abstract = True

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._oude_status = getattr(self, 'status', None) if self.pk else None


class Schademelding(_StatusSync):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        IN_HERSTEL = 'in_herstel', 'In herstel'
        HERSTELD = 'hersteld', 'Hersteld'
        AFGESCHREVEN = 'afgeschreven', 'Afgeschreven'

    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.CASCADE, related_name='schademeldingen')
    toestel = models.ForeignKey(
        'inventaris.Toestel', null=True, blank=True, on_delete=models.CASCADE, related_name='schademeldingen'
    )
    opdracht = models.ForeignKey(
        'planning.Opdracht', null=True, blank=True, on_delete=models.SET_NULL, related_name='schademeldingen'
    )
    bonregel = models.ForeignKey(BonRegel, null=True, blank=True, on_delete=models.SET_NULL, editable=False)
    aantal = models.PositiveIntegerField(default=1)
    omschrijving = models.TextField('Omschrijving schade')
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPEN)
    herstelkosten = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    doorrekenen = models.BooleanField('Doorrekenen aan klant', default=False)
    gemeld_door = models.ForeignKey(
        'accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL, related_name='+', editable=False
    )

    class Meta:
        ordering = ['-aangemaakt']
        verbose_name = 'schademelding'
        verbose_name_plural = 'schademeldingen'

    def __str__(self):
        return f'Schade: {self.toestel or self.artikel}'

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.toestel_id:
            nieuw = {
                'open': 'defect', 'in_herstel': 'onderhoud', 'hersteld': 'beschikbaar', 'afgeschreven': 'afgeschreven',
            }[self.status]
            t = self.toestel
            if t.status not in ('uitgegeven',) or nieuw != 'beschikbaar':
                t.status = nieuw
                t.save(update_fields=['status'])
        elif self.status == 'afgeschreven' and self._oude_status != 'afgeschreven':
            a = self.artikel
            a.aantal = max(a.aantal - self.aantal, 0)
            a.save(update_fields=['aantal'])
        self._oude_status = self.status


class Ontbrekend(_StatusSync):
    class Status(models.TextChoices):
        OPEN = 'open', 'Open'
        TERUGGEVONDEN = 'teruggevonden', 'Teruggevonden'
        DOORGEREKEND = 'doorgerekend', 'Doorgerekend aan klant'
        AFGESCHREVEN = 'afgeschreven', 'Afgeschreven'

    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.CASCADE, related_name='ontbrekend')
    toestel = models.ForeignKey(
        'inventaris.Toestel', null=True, blank=True, on_delete=models.CASCADE, related_name='ontbrekend'
    )
    opdracht = models.ForeignKey(
        'planning.Opdracht', null=True, blank=True, on_delete=models.SET_NULL, related_name='ontbrekend'
    )
    bonregel = models.ForeignKey(BonRegel, null=True, blank=True, on_delete=models.SET_NULL, editable=False)
    aantal = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.OPEN)
    opmerking = models.TextField(blank=True)

    class Meta:
        ordering = ['-aangemaakt']
        verbose_name = 'ontbrekend materiaal'
        verbose_name_plural = 'ontbrekend materiaal'

    def __str__(self):
        return f'Ontbrekend: {self.aantal} × {self.toestel or self.artikel}'

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.toestel_id:
            nieuw = {'open': 'verloren', 'teruggevonden': 'beschikbaar',
                     'doorgerekend': 'afgeschreven', 'afgeschreven': 'afgeschreven'}[self.status]
            self.toestel.status = nieuw
            self.toestel.save(update_fields=['status'])
        elif self.status in ('afgeschreven', 'doorgerekend') and self._oude_status not in ('afgeschreven', 'doorgerekend'):
            a = self.artikel
            a.aantal = max(a.aantal - self.aantal, 0)
            a.save(update_fields=['aantal'])
        if self.bonregel_id and self.status == 'teruggevonden' and self._oude_status == 'open':
            r = self.bonregel
            r.aantal_ontbrekend = max(r.aantal_ontbrekend - self.aantal, 0)
            r.aantal_retour += self.aantal
            r.save()
        self._oude_status = self.status


class Onderhoud(_StatusSync):
    class Soort(models.TextChoices):
        KEURING = 'keuring', 'Keuring'
        PREVENTIEF = 'preventief', 'Preventief onderhoud'
        HERSTEL = 'herstel', 'Herstelling'
        REINIGING = 'reiniging', 'Reiniging'

    class Status(models.TextChoices):
        GEPLAND = 'gepland', 'Gepland'
        BEZIG = 'bezig', 'Bezig'
        UITGEVOERD = 'uitgevoerd', 'Uitgevoerd'

    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.CASCADE, related_name='onderhouden')
    toestel = models.ForeignKey(
        'inventaris.Toestel', null=True, blank=True, on_delete=models.CASCADE, related_name='onderhouden'
    )
    soort = models.CharField(max_length=12, choices=Soort.choices, default=Soort.PREVENTIEF)
    omschrijving = models.TextField(blank=True)
    gepland_op = models.DateField()
    uitgevoerd_op = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.GEPLAND)
    uitgevoerd_door = models.CharField(max_length=120, blank=True)
    kosten = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    schademelding = models.ForeignKey(Schademelding, null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name='onderhouden')

    class Meta:
        ordering = ['gepland_op']
        verbose_name = 'onderhoud'
        verbose_name_plural = 'onderhoud'

    def __str__(self):
        return f'{self.get_soort_display()}: {self.toestel or self.artikel}'

    def save(self, *args, **kwargs):
        from django.utils import timezone
        if self.status == 'uitgevoerd' and not self.uitgevoerd_op:
            self.uitgevoerd_op = timezone.localdate()
        super().save(*args, **kwargs)
        t = self.toestel
        if t:
            velden = []
            if self.status == 'bezig' and t.status == 'beschikbaar':
                t.status = 'onderhoud'
                velden.append('status')
            if self.status == 'uitgevoerd' and self._oude_status != 'uitgevoerd':
                if t.status in ('onderhoud', 'defect'):
                    t.status = 'beschikbaar'
                    velden.append('status')
                if self.soort == 'keuring':
                    t.laatste_keuring = self.uitgevoerd_op
                    velden.append('laatste_keuring')
                    if self.artikel.keuring_interval_maanden:
                        t.volgende_keuring = plus_maanden(self.uitgevoerd_op, self.artikel.keuring_interval_maanden)
                        velden.append('volgende_keuring')
            if velden:
                t.save(update_fields=velden)
        if self.status == 'uitgevoerd' and self.schademelding_id and self.schademelding.status != 'hersteld':
            self.schademelding.status = 'hersteld'
            self.schademelding.save()
        self._oude_status = self.status
