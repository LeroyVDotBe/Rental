import os
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.storage import FileSystemStorage
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.urls import reverse
from django.utils import timezone

from accounts.models import OrganisatieModel

ACTIEVE_STATUSSEN = ['optie', 'bevestigd', 'lopend']


class Opdracht(OrganisatieModel):
    class Type(models.TextChoices):
        CREW = 'crew', 'Opdracht met crew'
        VERHUUR = 'verhuur', 'Losse verhuur'

    class Status(models.TextChoices):
        OPTIE = 'optie', 'Optie'
        BEVESTIGD = 'bevestigd', 'Bevestigd'
        LOPEND = 'lopend', 'Lopend'
        AFGEROND = 'afgerond', 'Afgerond'
        GEANNULEERD = 'geannuleerd', 'Geannuleerd'

    class Facturatie(models.TextChoices):
        TE_FACTUREREN = 'te_factureren', 'Te factureren'
        GEFACTUREERD = 'gefactureerd', 'Gefactureerd (Octopus)'
        NIET = 'niet_factureren', 'Niet factureren'

    nummer = models.CharField(max_length=30, blank=True)
    titel = models.CharField(max_length=150)
    klant = models.ForeignKey('klanten.Klant', on_delete=models.PROTECT, related_name='opdrachten')
    contactpersoon = models.ForeignKey(
        'klanten.Contactpersoon', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    type = models.CharField(max_length=10, choices=Type.choices, default=Type.CREW)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.OPTIE)
    locatie_naam = models.CharField('Locatie / zaal', max_length=150, blank=True)
    locatie_adres = models.CharField('Adres locatie', max_length=250, blank=True)
    opbouw_start = models.DateTimeField('Start opbouw / ophaling')
    event_start = models.DateTimeField('Start evenement', null=True, blank=True)
    event_einde = models.DateTimeField('Einde evenement', null=True, blank=True)
    afbraak_einde = models.DateTimeField('Einde afbraak / terugbrengen')
    projectleider = models.ForeignKey(
        'accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL, related_name='+'
    )
    opmerkingen = models.TextField('Opmerkingen (zichtbaar voor crew)', blank=True)
    interne_notities = models.TextField(blank=True)
    facturatie = models.CharField(max_length=16, choices=Facturatie.choices, default=Facturatie.TE_FACTUREREN)
    octopus_factuurnummer = models.CharField('Factuurnummer Octopus', max_length=40, blank=True)
    vraagprijs = models.DecimalField(
        'Vraagprijs (excl. btw)', max_digits=10, decimal_places=2, null=True, blank=True,
        help_text='Leeg = het totaal van de gekoppelde offerte.')

    class Meta:
        ordering = ['-opbouw_start']
        verbose_name = 'opdracht'
        verbose_name_plural = 'opdrachten'

    def __str__(self):
        return f'{self.nummer} {self.titel}'.strip()

    def get_absolute_url(self):
        return reverse('planning:opdracht_detail', args=[self.pk])

    def clean(self):
        if self.opbouw_start and self.afbraak_einde and self.afbraak_einde <= self.opbouw_start:
            raise ValidationError({'afbraak_einde': 'Het einde moet na de start liggen.'})
        if self.event_start and self.event_einde and self.event_einde < self.event_start:
            raise ValidationError({'event_einde': 'Het einde van het evenement ligt voor de start.'})
        if self.event_start and self.opbouw_start and self.event_start < self.opbouw_start:
            raise ValidationError({'event_start': 'Het evenement kan niet starten voor de opbouw.'})
        if self.event_einde and self.afbraak_einde and self.event_einde > self.afbraak_einde:
            raise ValidationError({'event_einde': 'Het evenement kan niet eindigen na de afbraak.'})

    @property
    def is_actief(self):
        return self.status in ACTIEVE_STATUSSEN

    @property
    def dagen(self):
        start = timezone.localtime(self.event_start or self.opbouw_start).date()
        einde = timezone.localtime(self.event_einde or self.afbraak_einde).date()
        return max((einde - start).days + 1, 1)

    def materiaal_buiten(self):
        from magazijn.models import BonRegel
        return [r for r in BonRegel.objects.filter(
            bon__opdracht=self, bon__status__in=['uitgegeven', 'deels_retour']
        ).select_related('artikel', 'toestel') if r.buiten > 0]

    def materiaal_status(self):
        """Per artikel: wat nodig is, wat uitgeleverd is, wat terug is en wat nog buiten staat."""
        from magazijn.models import BonRegel
        rijen = {}

        def rij(artikel):
            return rijen.setdefault(artikel.pk, {
                'artikel': artikel, 'reservering': None, 'gereserveerd': 0, 'extern': 0, 'concept': 0,
                'geladen': 0, 'uitgeleverd': 0, 'terug': 0, 'ontbrekend': 0, 'buiten': 0})

        for r in self.reserveringen.select_related('artikel', 'artikel__categorie'):
            x = rij(r.artikel)
            x['reservering'] = r
            x['gereserveerd'] += r.aantal
            x['extern'] += r.aantal_extern
        for b in BonRegel.objects.filter(bon__opdracht=self).select_related('bon', 'artikel', 'artikel__categorie'):
            x = rij(b.artikel)
            if b.bon.status == 'concept':
                x['concept'] += b.aantal
                x['geladen'] += b.aantal_geladen
            else:
                x['uitgeleverd'] += b.aantal
                x['terug'] += b.aantal_retour
                x['ontbrekend'] += b.aantal_ontbrekend
                x['buiten'] += b.buiten
        for x in rijen.values():
            x['nog_te_leveren'] = max(x['gereserveerd'] - x['uitgeleverd'], 0)
            x['niet_op_bon'] = max(x['nog_te_leveren'] - x['concept'], 0)
        return sorted(rijen.values(), key=lambda x: (x['artikel'].categorie.volgorde, x['artikel'].naam))

    def crew_kost(self):
        return sum((t.kost for t in self.toewijzingen.all()), Decimal('0'))


class Reservering(models.Model):
    class InhuurStatus(models.TextChoices):
        TE_REGELEN = 'te_regelen', 'Nog te regelen'
        AANGEVRAAGD = 'aangevraagd', 'Aangevraagd'
        BEVESTIGD = 'bevestigd', 'Bevestigd door leverancier'
        ONTVANGEN = 'ontvangen', 'Ontvangen'
        TERUGGEBRACHT = 'teruggebracht', 'Teruggebracht naar leverancier'

    opdracht = models.ForeignKey(Opdracht, on_delete=models.CASCADE, related_name='reserveringen')
    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.PROTECT, related_name='reserveringen')
    aantal = models.PositiveIntegerField('Totaal nodig', default=1)
    aantal_extern = models.PositiveIntegerField(
        'Waarvan extern in te huren', default=0,
        help_text='Dit deel komt van een externe verhuurder en telt niet mee in de eigen beschikbaarheid.')
    inhuur_status = models.CharField(max_length=14, choices=InhuurStatus.choices, default=InhuurStatus.TE_REGELEN)
    inhuur_leverancier = models.CharField('Leverancier', max_length=120, blank=True)
    inhuur_kost = models.DecimalField('Inhuurkost (totaal, excl. btw)', max_digits=10, decimal_places=2,
                                      null=True, blank=True)
    inhuur_referentie = models.CharField('Referentie / bestelnummer', max_length=80, blank=True)
    opmerking = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['artikel__categorie__volgorde', 'artikel__naam']
        verbose_name = 'reservering'
        verbose_name_plural = 'reserveringen'

    def __str__(self):
        return f'{self.aantal} × {self.artikel}'

    @property
    def aantal_eigen(self):
        return max(self.aantal - self.aantal_extern, 0)

    @property
    def inhuur_open(self):
        return self.aantal_extern > 0 and self.inhuur_status in ('te_regelen', 'aangevraagd')


class CrewToewijzing(models.Model):
    opdracht = models.ForeignKey(Opdracht, on_delete=models.CASCADE, related_name='toewijzingen')
    medewerker = models.ForeignKey(
        'personeel.Medewerker', null=True, blank=True, on_delete=models.PROTECT, related_name='toewijzingen',
        help_text='Leeg laten voor een open positie die nog ingevuld moet worden.',
    )
    functie = models.ForeignKey('personeel.Functie', null=True, blank=True, on_delete=models.SET_NULL)
    start = models.DateTimeField()
    einde = models.DateTimeField()
    dagprijs = models.DecimalField(
        'Dagprijs (kost)', max_digits=10, decimal_places=2, null=True, blank=True,
        help_text='Leeg = dagprijs uit de fiche van de medewerker (of de kostprijs van de functie).',
    )
    bevestigd = models.BooleanField('Bevestigd door medewerker', default=False)
    opmerking = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['start']
        verbose_name = 'crewtoewijzing'
        verbose_name_plural = 'crewtoewijzingen'

    def __str__(self):
        wie = self.medewerker or 'Open positie'
        return f'{wie} – {self.functie or ""}'.strip(' –')

    def clean(self):
        if self.start and self.einde and self.einde <= self.start:
            raise ValidationError({'einde': 'Het einde moet na de start liggen.'})

    @property
    def dagen(self):
        d = (timezone.localtime(self.einde).date() - timezone.localtime(self.start).date()).days + 1
        return max(d, 1)

    @property
    def standaard_dagprijs(self):
        """Dagprijs uit de fiche van de medewerker, anders de kostprijs van de functie."""
        if self.medewerker and self.medewerker.dagprijs:
            return self.medewerker.dagprijs
        if self.functie and self.functie.kostprijs:
            return self.functie.kostprijs
        return Decimal('0')

    @property
    def kost(self):
        prijs = self.dagprijs if self.dagprijs is not None else self.standaard_dagprijs
        return prijs * self.dagen


class Sjabloon(OrganisatieModel):
    """Vaste set materiaal en crew (bv. "Klein feest met DJ-set") om in één klik op een opdracht te zetten."""

    naam = models.CharField(max_length=100)
    omschrijving = models.CharField(max_length=250, blank=True)
    actief = models.BooleanField(default=True)

    class Meta:
        ordering = ['naam']
        verbose_name = 'projectsjabloon'
        verbose_name_plural = 'projectsjablonen'
        unique_together = ('organisatie', 'naam')

    def __str__(self):
        return self.naam

    def get_absolute_url(self):
        return reverse('planning:sjabloon_detail', args=[self.pk])

    @property
    def samenvatting(self):
        delen = [f'{m.aantal} × {m.artikel}' for m in self.materiaal.all()]
        delen += [f'{c.aantal} × {c.functie}' for c in self.crew.all()]
        return ', '.join(delen) or 'leeg'


class SjabloonMateriaal(models.Model):
    sjabloon = models.ForeignKey(Sjabloon, on_delete=models.CASCADE, related_name='materiaal')
    artikel = models.ForeignKey('inventaris.Artikel', on_delete=models.CASCADE, related_name='+')
    aantal = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['artikel__categorie__volgorde', 'artikel__naam']
        constraints = [models.UniqueConstraint(fields=['sjabloon', 'artikel'], name='sjabloon_artikel_eenmaal')]


class SjabloonCrew(models.Model):
    sjabloon = models.ForeignKey(Sjabloon, on_delete=models.CASCADE, related_name='crew')
    functie = models.ForeignKey('personeel.Functie', on_delete=models.CASCADE, related_name='+')
    aantal = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ['functie__naam']
        constraints = [models.UniqueConstraint(fields=['sjabloon', 'functie'], name='sjabloon_functie_eenmaal')]


class ExtraKost(models.Model):
    """Kosten die niet uit materiaal of crew volgen: transport, hotel, catering, parking, ..."""

    opdracht = models.ForeignKey(Opdracht, on_delete=models.CASCADE, related_name='extra_kosten')
    omschrijving = models.CharField(max_length=150)
    bedrag = models.DecimalField('Bedrag (excl. btw)', max_digits=10, decimal_places=2)

    class Meta:
        ordering = ['id']
        verbose_name = 'extra kost'
        verbose_name_plural = 'extra kosten'

    def __str__(self):
        return self.omschrijving


class PriveOpslag(FileSystemStorage):
    """Projectbestanden staan buiten MEDIA_ROOT: ze zijn enkel via een view met rechtencontrole op te halen.

    De map wordt pas bij gebruik uit de instellingen gelezen (niet bij het laden van het model)."""

    @property
    def base_location(self):
        return settings.DATA_DIR / 'bestanden'

    @property
    def location(self):
        return os.path.abspath(self.base_location)

    @property
    def base_url(self):
        return None


def prive_opslag():
    return PriveOpslag()


def bestand_pad(instance, filename):
    naam = os.path.basename(filename)[-120:] or 'bestand'
    return f'org{instance.opdracht.organisatie_id}/opdracht{instance.opdracht_id}/{secrets.token_hex(8)}_{naam}'


class Bestand(models.Model):
    class Soort(models.TextChoices):
        INFO = 'info', 'Infodocument'
        DRAAIBOEK = 'draaiboek', 'Draaiboek / timing'
        PLAN = 'plan', 'Plan / tekening'
        RIDER = 'rider', 'Rider'
        PARKEERKAART = 'parkeerkaart', 'Parkeerkaart / toegang'
        SHOW_LICHT = 'show_licht', 'Showfile licht'
        SHOW_GELUID = 'show_geluid', 'Showfile geluid'
        SHOW_VIDEO = 'show_video', 'Showfile video'
        CONTRACT = 'contract', 'Contract'
        FOTO = 'foto', 'Foto'
        OVERIGE = 'overige', 'Overige'

    opdracht = models.ForeignKey(Opdracht, on_delete=models.CASCADE, related_name='bestanden')
    soort = models.CharField(max_length=14, choices=Soort.choices, default=Soort.INFO)
    omschrijving = models.CharField(max_length=150, blank=True)
    bestand = models.FileField(upload_to=bestand_pad, storage=prive_opslag, max_length=255)
    naam = models.CharField('Bestandsnaam', max_length=150, editable=False)
    grootte = models.PositiveBigIntegerField(default=0, editable=False)
    voor_crew = models.BooleanField('Zichtbaar voor crew', default=True,
                                    help_text='Ook freelancers die op deze opdracht staan, kunnen het openen.')
    geupload_door = models.ForeignKey('accounts.Gebruiker', null=True, blank=True, on_delete=models.SET_NULL,
                                      related_name='+')
    geupload_op = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['soort', '-geupload_op']
        verbose_name = 'bestand'
        verbose_name_plural = 'bestanden'

    def __str__(self):
        return self.omschrijving or self.naam

    @property
    def extensie(self):
        return os.path.splitext(self.naam)[1].lower().lstrip('.')

    @property
    def icoon(self):
        e = self.extensie
        if e == 'pdf':
            return 'file-earmark-pdf'
        if e in ('png', 'jpg', 'jpeg', 'gif', 'webp', 'heic'):
            return 'file-earmark-image'
        if e in ('doc', 'docx', 'odt', 'txt', 'rtf'):
            return 'file-earmark-text'
        if e in ('xls', 'xlsx', 'ods', 'csv'):
            return 'file-earmark-spreadsheet'
        if e in ('zip', 'rar', '7z', 'gz'):
            return 'file-earmark-zip'
        return 'file-earmark'


@receiver(post_delete, sender=Bestand)
def _bestand_van_schijf(sender, instance, **kwargs):
    # ook bij het verwijderen van een hele opdracht (cascade) verdwijnt het bestand van de schijf
    if instance.bestand:
        instance.bestand.delete(save=False)
