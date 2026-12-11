from django.db import models
from django.urls import reverse
from django.utils import timezone

from accounts.models import OrganisatieModel


class Functie(OrganisatieModel):
    naam = models.CharField(max_length=80)
    dagprijs = models.DecimalField('Dagprijs klant (excl. btw)', max_digits=10, decimal_places=2, default=0)
    kostprijs = models.DecimalField('Kostprijs per dag', max_digits=10, decimal_places=2, default=0)

    class Meta:
        ordering = ['naam']
        verbose_name = 'functie'
        verbose_name_plural = 'functies'
        unique_together = ('organisatie', 'naam')

    def __str__(self):
        return self.naam


class Medewerker(OrganisatieModel):
    class Type(models.TextChoices):
        VAST = 'vast', 'Medewerker'
        FREELANCER = 'freelancer', 'Freelancer'

    voornaam = models.CharField(max_length=60)
    achternaam = models.CharField(max_length=80)
    type = models.CharField(max_length=12, choices=Type.choices, default=Type.VAST)
    functies = models.ManyToManyField(Functie, blank=True, related_name='medewerkers')
    email = models.EmailField('E-mail', blank=True)
    telefoon = models.CharField(max_length=40, blank=True)
    dagprijs = models.DecimalField(
        'Dagprijs (kost)', max_digits=10, decimal_places=2, default=0,
        help_text='Wat de medewerker/freelancer per dag kost.',
    )
    btw_nummer = models.CharField('Btw-nummer (freelancer)', max_length=30, blank=True)
    rijbewijs = models.CharField(max_length=30, blank=True, help_text='Bv. B, BE, C')
    gebruiker = models.OneToOneField(
        'accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL, related_name='medewerker_profiel',
        help_text='Koppel een login zodat de medewerker zijn eigen planning ziet.',
    )
    notities = models.TextField(blank=True)
    actief = models.BooleanField(default=True)
    agenda_token = models.CharField(max_length=64, unique=True, null=True, blank=True, editable=False)

    class Meta:
        ordering = ['voornaam', 'achternaam']
        verbose_name = 'medewerker'
        verbose_name_plural = 'medewerkers'

    def __str__(self):
        return f'{self.voornaam} {self.achternaam}'

    def get_absolute_url(self):
        return reverse('personeel:detail', args=[self.pk])

    def conflicten(self, start, einde, exclude_toewijzing=None):
        """Geeft een lijst van tekstuele conflicten terug voor de periode."""
        res = []
        afw = self.afwezigheden.filter(start__lte=timezone.localtime(einde).date(),
                                       einde__gte=timezone.localtime(start).date())
        for a in afw:
            res.append(f'{self} is afwezig ({a.get_reden_display().lower()}) van {a.start:%d/%m} tot {a.einde:%d/%m}.')
        tw = self.toewijzingen.filter(start__lt=einde, einde__gt=start).exclude(
            opdracht__status__in=['geannuleerd']
        )
        if exclude_toewijzing:
            tw = tw.exclude(pk=exclude_toewijzing.pk)
        for t in tw.select_related('opdracht'):
            res.append(f'{self} is al ingepland op {t.opdracht} ({timezone.localtime(t.start):%d/%m %H:%M} – '
                       f'{timezone.localtime(t.einde):%d/%m %H:%M}).')
        return res


class Afwezigheid(OrganisatieModel):
    class Reden(models.TextChoices):
        VERLOF = 'verlof', 'Verlof'
        ZIEK = 'ziek', 'Ziek'
        ONBESCHIKBAAR = 'onbeschikbaar', 'Niet beschikbaar'
        ANDERE = 'andere', 'Andere'

    medewerker = models.ForeignKey(Medewerker, on_delete=models.CASCADE, related_name='afwezigheden')
    start = models.DateField('Van')
    einde = models.DateField('Tot en met')
    reden = models.CharField(max_length=15, choices=Reden.choices, default=Reden.ONBESCHIKBAAR)
    opmerking = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['start']
        verbose_name = 'afwezigheid'
        verbose_name_plural = 'afwezigheden'

    def __str__(self):
        return f'{self.medewerker}: {self.get_reden_display()} {self.start:%d/%m/%Y}–{self.einde:%d/%m/%Y}'
