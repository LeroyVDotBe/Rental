import json

from django import forms
from django.conf import settings
from django.utils import timezone

from accounts.models import Gebruiker
from core.widgets import artikel_keuzelijst
from core.mixins import DatumTijdInput, OrgModelForm
from instellingen.models import Instellingen
from inventaris.models import Artikel
from klanten.models import Contactpersoon
from personeel.models import Functie, Medewerker

from .beschikbaarheid import beschikbaar
from .models import Bestand, CrewToewijzing, ExtraKost, Opdracht, Reservering


def beperk_contactpersonen(form, organisatie, klant_id=None):
    qs = Contactpersoon.objects.filter(klant__organisatie=organisatie)
    if klant_id:
        qs = qs.filter(klant_id=klant_id)
    form.fields['contactpersoon'].queryset = qs.select_related('klant')


class OpdrachtForm(OrgModelForm):
    class Meta:
        model = Opdracht
        fields = ['titel', 'klant', 'contactpersoon', 'type', 'status', 'locatie_naam', 'locatie_adres',
                  'opbouw_start', 'event_start', 'event_einde', 'afbraak_einde', 'projectleider',
                  'opmerkingen', 'interne_notities', 'facturatie', 'octopus_factuurnummer']
        widgets = {
            'opbouw_start': DatumTijdInput(), 'event_start': DatumTijdInput(),
            'event_einde': DatumTijdInput(), 'afbraak_einde': DatumTijdInput(),
            'opmerkingen': forms.Textarea(attrs={'rows': 3}), 'interne_notities': forms.Textarea(attrs={'rows': 3}),
        }
        help_texts = {
            'event_start': 'Optioneel. Bij losse verhuur meestal leeg.',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['klant'].queryset = self.fields['klant'].queryset.filter(actief=True)
        klant_id = self.data.get('klant') or self.initial.get('klant') or self.instance.klant_id
        beperk_contactpersonen(self, self.organisatie, klant_id)
        self.fields['projectleider'].queryset = Gebruiker.objects.filter(
            lidmaatschappen__organisatie=self.organisatie, lidmaatschappen__actief=True).distinct()
        if not self.instance.pk:
            from .models import Sjabloon
            sjablonen = Sjabloon.objects.filter(organisatie=self.organisatie, actief=True)
            if sjablonen.exists():
                self.fields['sjabloon'] = forms.ModelChoiceField(
                    queryset=sjablonen, required=False, label='Projectsjabloon',
                    help_text='Zet meteen het materiaal en de open crewposities van dit sjabloon op de opdracht.')
                self.fields['sjabloon'].widget.attrs['class'] = 'form-select'


class ReserveringForm(OrgModelForm):
    tekort_extern = forms.BooleanField(
        label='Tekort extern inhuren', required=False,
        help_text='Wat niet uit eigen voorraad kan, komt op de lijst om extern in te huren.')

    class Meta:
        model = Reservering
        fields = ['artikel', 'aantal', 'aantal_extern', 'opmerking']

    def __init__(self, *args, opdracht=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.opdracht = opdracht
        self.waarschuwing = None
        self.fields['artikel'].queryset = Artikel.objects.filter(
            organisatie=self.organisatie, actief=True).select_related('categorie')
        artikel_keuzelijst(self.fields['artikel'])
        self.fields['aantal'].widget.attrs['min'] = 1
        self.fields['aantal_extern'].required = False
        self.fields['aantal_extern'].widget.attrs['min'] = 0

    def clean(self):
        d = super().clean()
        artikel, aantal = d.get('artikel'), d.get('aantal')
        extern = d.get('aantal_extern') or 0
        if not artikel or not aantal:
            return d
        if artikel.is_verbruik:
            extern = 0
        if extern > aantal:
            self.add_error('aantal_extern', 'Er kan niet meer extern ingehuurd worden dan er in totaal nodig is.')
            return d
        d['aantal_extern'] = extern
        if not self.opdracht.is_actief:
            return d
        # bij een nieuwe reservering wordt een bestaande voor hetzelfde artikel samengevoegd
        ander = self.opdracht.reserveringen.filter(artikel=artikel).exclude(pk=self.instance.pk)
        vrij = beschikbaar(artikel, self.opdracht.opbouw_start, self.opdracht.afbraak_einde,
                           exclude_opdracht=self.opdracht)
        if artikel.is_verbruik:
            totaal = aantal + sum(r.aantal for r in ander)
            if totaal > vrij:
                fout = f'Onvoldoende voorraad van {artikel}: {vrij} {artikel.eenheid} in voorraad, {totaal} gevraagd.'
                if Instellingen.voor(self.organisatie).blokkeer_tekort:
                    raise forms.ValidationError(fout)
                self.waarschuwing = fout
            return d
        eigen = aantal - extern + sum(r.aantal_eigen for r in ander)
        if eigen > vrij:
            tekort = eigen - max(vrij, 0)
            if d.get('tekort_extern'):
                d['aantal_extern'] = extern + tekort
            elif not Instellingen.voor(self.organisatie).blokkeer_tekort:
                self.waarschuwing = (f'Let op, overboeking: van {artikel} zijn er maar {max(vrij, 0)} uit eigen '
                                     f'voorraad beschikbaar (nodig: {eigen}).')
            else:
                raise forms.ValidationError(
                    f'Van {artikel} zijn er in deze periode maar {max(vrij, 0)} uit eigen voorraad beschikbaar '
                    f'(nodig: {eigen}). Vink "Tekort extern inhuren" aan om de overige {tekort} extern in te huren.')
        return d


class InhuurForm(forms.ModelForm):
    class Meta:
        model = Reservering
        fields = ['inhuur_status', 'inhuur_leverancier', 'inhuur_referentie', 'inhuur_kost']


class CrewForm(OrgModelForm):
    negeer_conflict = forms.BooleanField(
        label='Toch inplannen ondanks conflict', required=False,
        help_text='Enkel aanvinken als je zeker bent (bv. korte overlap).')

    class Meta:
        model = CrewToewijzing
        fields = ['medewerker', 'functie', 'start', 'einde', 'dagprijs', 'bevestigd', 'opmerking']
        widgets = {'start': DatumTijdInput(), 'einde': DatumTijdInput()}

    def __init__(self, *args, opdracht=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.opdracht = opdracht
        self.fields['medewerker'].queryset = Medewerker.objects.filter(organisatie=self.organisatie, actief=True)
        self.fields['medewerker'].required = False
        if not self.instance.pk and opdracht:
            self.initial.setdefault('start', timezone.localtime(opdracht.opbouw_start))
            self.initial.setdefault('einde', timezone.localtime(opdracht.afbraak_einde))
        # standaardprijzen voor de placeholder van het dagprijsveld (zie app.js)
        standaard = {
            'm': {str(m.pk): str(m.dagprijs) for m in self.fields['medewerker'].queryset if m.dagprijs},
            'f': {str(f.pk): str(f.kostprijs) for f in self.fields['functie'].queryset if f.kostprijs},
        }
        self.fields['dagprijs'].widget.attrs['data-standaard'] = json.dumps(standaard)

    def clean(self):
        d = super().clean()
        m, s, e = d.get('medewerker'), d.get('start'), d.get('einde')
        if s and e and e <= s:
            self.add_error('einde', 'Het einde moet na de start liggen.')
            return d
        if m and s and e and not d.get('negeer_conflict'):
            conflicten = m.conflicten(s, e, exclude_toewijzing=self.instance if self.instance.pk else None)
            if conflicten:
                raise forms.ValidationError(conflicten)
        f = d.get('functie')
        if m and f and m.functies.exists() and not m.functies.filter(pk=f.pk).exists():
            self.add_error('functie', f'{m} heeft de functie "{f}" niet in zijn profiel.')
        return d


class SjabloonForm(OrgModelForm):
    class Meta:
        from .models import Sjabloon
        model = Sjabloon
        fields = ['naam', 'omschrijving', 'actief']

    def clean_naam(self):
        from .models import Sjabloon
        naam = self.cleaned_data['naam'].strip()
        if Sjabloon.objects.filter(organisatie=self.organisatie, naam__iexact=naam).exclude(
                pk=self.instance.pk).exists():
            raise forms.ValidationError('Er bestaat al een sjabloon met deze naam.')
        return naam


class SjabloonMateriaalForm(forms.Form):
    artikel = forms.ModelChoiceField(queryset=Artikel.objects.none(), label='Artikel')
    aantal = forms.IntegerField(min_value=1, max_value=9999, initial=1, label='Aantal')

    def __init__(self, *args, organisatie=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['artikel'].queryset = Artikel.objects.filter(organisatie=organisatie, actief=True)
        artikel_keuzelijst(self.fields['artikel'])
        self.fields['artikel'].widget.attrs['class'] = 'form-select'
        self.fields['aantal'].widget.attrs['class'] = 'form-control'


class SjabloonCrewForm(forms.Form):
    functie = forms.ModelChoiceField(queryset=Functie.objects.none(), label='Functie')
    aantal = forms.IntegerField(min_value=1, max_value=99, initial=1, label='Aantal')

    def __init__(self, *args, organisatie=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['functie'].queryset = Functie.objects.filter(organisatie=organisatie)
        self.fields['functie'].widget.attrs['class'] = 'form-select'
        self.fields['aantal'].widget.attrs['class'] = 'form-control'


class BestandForm(forms.ModelForm):
    class Meta:
        model = Bestand
        fields = ['bestand', 'soort', 'omschrijving', 'voor_crew']
        widgets = {'omschrijving': forms.TextInput(attrs={'placeholder': 'Bv. Parkeerkaart laadkade'})}

    def clean_bestand(self):
        f = self.cleaned_data['bestand']
        maximum = settings.MAX_BESTAND_MB * 1024 * 1024
        if f and f.size > maximum:
            raise forms.ValidationError(f'Het bestand is te groot (maximum {settings.MAX_BESTAND_MB} MB).')
        return f


class ExtraKostForm(forms.ModelForm):
    class Meta:
        model = ExtraKost
        fields = ['omschrijving', 'bedrag']
        widgets = {'omschrijving': forms.TextInput(attrs={'placeholder': 'Bv. hotel crew, transport, parking'})}
