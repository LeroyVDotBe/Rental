import secrets
from datetime import timedelta

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from .rollen import GEEN, MODULES, SCHRIJVEN, STANDAARD_ROLLEN


class Organisatie(models.Model):
    naam = models.CharField(max_length=150, unique=True)
    slug = models.SlugField(max_length=150, unique=True, blank=True)
    ondernemingsnummer = models.CharField('Ondernemingsnummer / btw', max_length=30, blank=True)
    straat = models.CharField('Straat en nummer', max_length=200, blank=True)
    postcode = models.CharField(max_length=10, blank=True)
    gemeente = models.CharField(max_length=100, blank=True)
    land = models.CharField(max_length=60, default='België')
    email = models.EmailField('E-mail', blank=True)
    telefoon = models.CharField(max_length=40, blank=True)
    website = models.CharField(max_length=150, blank=True)
    iban = models.CharField('IBAN', max_length=40, blank=True)
    logo = models.ImageField(upload_to='logos/', blank=True, null=True)
    prefix_offerte = models.CharField('Prefix offertes', max_length=10, default='OF')
    prefix_opdracht = models.CharField('Prefix opdrachten', max_length=10, default='OP')
    prefix_bon = models.CharField('Prefix uitleverbonnen', max_length=10, default='UB')
    offerte_voorwaarden = models.TextField('Voorwaarden onderaan offerte', blank=True)
    actief = models.BooleanField(default=True)
    aangemaakt = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['naam']
        verbose_name = 'organisatie'
        verbose_name_plural = 'organisaties'

    def __str__(self):
        return self.naam

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.naam)
        nieuw = self._state.adding
        super().save(*args, **kwargs)
        if nieuw:
            Rol.maak_standaard(self)

    @property
    def adres_regels(self):
        return [r for r in [self.straat, f'{self.postcode} {self.gemeente}'.strip(), self.land] if r]


class Gebruiker(AbstractUser):
    telefoon = models.CharField(max_length=40, blank=True)
    laatste_organisatie = models.ForeignKey(
        Organisatie, null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )

    class Meta:
        verbose_name = 'gebruiker'
        verbose_name_plural = 'gebruikers'

    def __str__(self):
        return self.get_full_name() or self.username

    def organisaties(self):
        if self.is_superuser:
            return Organisatie.objects.filter(actief=True)
        return Organisatie.objects.filter(
            lidmaatschappen__gebruiker=self, lidmaatschappen__actief=True, actief=True
        ).distinct()

    def rol_in(self, organisatie):
        """De Rol van deze gebruiker in de organisatie, of None zonder (actief) lidmaatschap.

        Een superadmin is in elke organisatie eigenaar, ook zonder lidmaatschap.
        """
        if organisatie is None:
            return None
        lid = self.lidmaatschappen.filter(organisatie=organisatie, actief=True).select_related('rol').first()
        if lid:
            return lid.rol
        if self.is_superuser:
            return Rol.eigenaar_van(organisatie)
        return None


class Rol(models.Model):
    """Een rol binnen één organisatie, met per module een rechtenniveau (zie accounts/rollen.py)."""

    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='rollen')
    naam = models.CharField(max_length=60)
    code = models.SlugField(max_length=60, blank=True,
                            help_text='Interne code van een standaardrol (eigenaar, freelancer, ...).')
    beschrijving = models.CharField(max_length=250, blank=True)
    is_eigenaar = models.BooleanField('Eigenaar (mag alles)', default=False)
    alleen_eigen_opdrachten = models.BooleanField(
        'Enkel eigen opdrachten', default=False,
        help_text='Ziet enkel de opdrachten waarop de gebruiker zelf als crew ingepland staat '
                  '(handig voor freelancers).')
    rechten = models.JSONField(default=dict, blank=True)
    volgorde = models.PositiveIntegerField(default=100)

    class Meta:
        ordering = ['volgorde', 'naam']
        unique_together = ('organisatie', 'naam')
        verbose_name = 'rol'
        verbose_name_plural = 'rollen'

    def __str__(self):
        return self.naam

    @classmethod
    def maak_standaard(cls, organisatie):
        for i, d in enumerate(STANDAARD_ROLLEN):
            cls.objects.get_or_create(organisatie=organisatie, code=d['code'], defaults={
                'naam': d['naam'], 'beschrijving': d['beschrijving'], 'is_eigenaar': d['is_eigenaar'],
                'alleen_eigen_opdrachten': d['alleen_eigen_opdrachten'], 'rechten': dict(d['rechten']),
                'volgorde': i * 10})

    @classmethod
    def standaard(cls, organisatie, code):
        rol = cls.objects.filter(organisatie=organisatie, code=code).first()
        if rol is None:
            cls.maak_standaard(organisatie)
            rol = cls.objects.filter(organisatie=organisatie, code=code).first()
        return rol

    @classmethod
    def eigenaar_van(cls, organisatie):
        return cls.objects.filter(organisatie=organisatie, is_eigenaar=True).order_by('volgorde').first() \
            or cls.standaard(organisatie, 'eigenaar')

    def niveau(self, module):
        if self.is_eigenaar:
            return SCHRIJVEN
        return int((self.rechten or {}).get(module, GEEN))

    def valt_binnen(self, andere):
        """Geeft deze rol niets meer dan ``andere``? (Om te vermijden dat iemand meer rechten weggeeft dan hij heeft.)"""
        if andere is None:
            return False
        if andere.is_eigenaar:
            return True
        if self.is_eigenaar:
            return False
        if andere.alleen_eigen_opdrachten and not self.alleen_eigen_opdrachten:
            return False
        return all(self.niveau(m) <= andere.niveau(m) for m in MODULES)

    @property
    def overzicht(self):
        """[(module-naam, niveau)] voor de modules waartoe de rol toegang heeft."""
        return [(info[0], self.niveau(m)) for m, info in MODULES.items() if self.niveau(m)]


class Lidmaatschap(models.Model):
    gebruiker = models.ForeignKey(Gebruiker, on_delete=models.CASCADE, related_name='lidmaatschappen')
    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='lidmaatschappen')
    rol = models.ForeignKey(Rol, on_delete=models.PROTECT, related_name='leden')
    actief = models.BooleanField(default=True)
    aangemaakt = models.DateTimeField(auto_now_add=True, null=True)

    class Meta:
        unique_together = ('gebruiker', 'organisatie')
        verbose_name = 'lidmaatschap'
        verbose_name_plural = 'lidmaatschappen'

    def __str__(self):
        return f'{self.gebruiker} – {self.organisatie} ({self.rol})'

    def save(self, *args, **kwargs):
        if self.rol_id and self.rol.organisatie_id != self.organisatie_id:
            raise ValueError('De rol hoort niet bij deze organisatie.')
        super().save(*args, **kwargs)


def _token():
    return secrets.token_urlsafe(32)


def _verloopt():
    return timezone.now() + timedelta(days=7)


class Uitnodiging(models.Model):
    """Eenmalige link waarmee iemand lid wordt van een organisatie, met een vooraf gekozen rol."""

    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='uitnodigingen')
    rol = models.ForeignKey(Rol, on_delete=models.CASCADE, related_name='uitnodigingen')
    email = models.EmailField('E-mail', blank=True, help_text='Optioneel: om te onthouden voor wie de link is.')
    naam = models.CharField('Naam', max_length=150, blank=True)
    token = models.CharField(max_length=64, unique=True, default=_token, editable=False)
    aangemaakt_door = models.ForeignKey(Gebruiker, null=True, on_delete=models.SET_NULL, related_name='+')
    aangemaakt = models.DateTimeField(auto_now_add=True)
    verloopt_op = models.DateTimeField(default=_verloopt)
    gebruikt_door = models.ForeignKey(Gebruiker, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    gebruikt_op = models.DateTimeField(null=True, blank=True)
    ingetrokken = models.BooleanField(default=False)

    class Meta:
        ordering = ['-aangemaakt']
        verbose_name = 'uitnodiging'
        verbose_name_plural = 'uitnodigingen'

    def __str__(self):
        return f'Uitnodiging {self.organisatie} – {self.naam or self.email or self.rol}'

    @property
    def status(self):
        if self.gebruikt_op:
            return 'gebruikt'
        if self.ingetrokken:
            return 'ingetrokken'
        if self.verloopt_op <= timezone.now():
            return 'verlopen'
        return 'open'

    @property
    def geldig(self):
        return self.status == 'open' and self.organisatie.actief


class OrganisatieModel(models.Model):
    """Abstracte basis: elk record hoort bij precies één organisatie."""

    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='+', editable=False)
    aangemaakt = models.DateTimeField(auto_now_add=True)
    gewijzigd = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
