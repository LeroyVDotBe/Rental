from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils.text import slugify


class Rol(models.TextChoices):
    EIGENAAR = 'eigenaar', 'Eigenaar'
    BEHEERDER = 'beheerder', 'Beheerder'
    MEDEWERKER = 'medewerker', 'Medewerker'
    MAGAZIJN = 'magazijn', 'Magazijnmedewerker'
    FREELANCER = 'freelancer', 'Freelancer'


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
        super().save(*args, **kwargs)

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
        if organisatie is None:
            return None
        lid = self.lidmaatschappen.filter(organisatie=organisatie, actief=True).first()
        if lid:
            return lid.rol
        if self.is_superuser:
            return Rol.EIGENAAR
        return None


class Lidmaatschap(models.Model):
    gebruiker = models.ForeignKey(Gebruiker, on_delete=models.CASCADE, related_name='lidmaatschappen')
    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='lidmaatschappen')
    rol = models.CharField(max_length=20, choices=Rol.choices, default=Rol.MEDEWERKER)
    actief = models.BooleanField(default=True)

    class Meta:
        unique_together = ('gebruiker', 'organisatie')
        verbose_name = 'lidmaatschap'
        verbose_name_plural = 'lidmaatschappen'

    def __str__(self):
        return f'{self.gebruiker} – {self.organisatie} ({self.get_rol_display()})'


class OrganisatieModel(models.Model):
    """Abstracte basis: elk record hoort bij precies één organisatie."""

    organisatie = models.ForeignKey(Organisatie, on_delete=models.CASCADE, related_name='+', editable=False)
    aangemaakt = models.DateTimeField(auto_now_add=True)
    gewijzigd = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
