from django import forms

from core.widgets import artikel_keuzelijst
from core.mixins import DatumInput, DatumTijdInput, OrgModelForm
from inventaris.models import Artikel, Toestel

from .models import Onderhoud, Ontbrekend, Schademelding, Uitleverbon


class BonForm(OrgModelForm):
    vul_aan = forms.BooleanField(
        label='Vul automatisch aan met het nog niet uitgegeven gereserveerde materiaal', required=False, initial=True,
        help_text='Voor artikelen op aantal en verbruiksmateriaal. Toestellen met serienummer scan je daarna, of je '
                  'voegt de kisten toe die de app op de bon voorstelt.')

    class Meta:
        model = Uitleverbon
        fields = ['omschrijving', 'datum_uit', 'verwacht_retour', 'locatie', 'ontvanger_naam', 'opmerkingen']
        widgets = {'datum_uit': DatumTijdInput(), 'verwacht_retour': DatumTijdInput(),
                   'opmerkingen': forms.Textarea(attrs={'rows': 2})}

    def __init__(self, *args, nieuw=False, **kwargs):
        super().__init__(*args, **kwargs)
        if not nieuw:
            self.fields.pop('vul_aan')

    def clean(self):
        d = super().clean()
        if d.get('datum_uit') and d.get('verwacht_retour') and d['verwacht_retour'] < d['datum_uit']:
            self.add_error('verwacht_retour', 'De retourdatum ligt voor de uitgiftedatum.')
        return d


class RegelToevoegenForm(forms.Form):
    artikel = forms.ModelChoiceField(queryset=Artikel.objects.none(), widget=forms.Select(attrs={'class': 'form-select'}))
    toestel = forms.ModelChoiceField(queryset=Toestel.objects.none(), required=False,
                                     widget=forms.Select(attrs={'class': 'form-select'}))
    aantal = forms.DecimalField(min_value=0.01, initial=1, widget=forms.NumberInput(attrs={'class': 'form-control'}))
    extern = forms.BooleanField(label='Extern ingehuurd', required=False,
                                widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))

    def __init__(self, *args, organisatie=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['artikel'].queryset = Artikel.objects.filter(organisatie=organisatie, actief=True)
        artikel_keuzelijst(self.fields['artikel'])
        self.fields['toestel'].queryset = Toestel.objects.filter(organisatie=organisatie, status='beschikbaar')


class SchadeForm(OrgModelForm):
    class Meta:
        model = Schademelding
        fields = ['artikel', 'toestel', 'opdracht', 'aantal', 'omschrijving', 'status', 'herstelkosten', 'doorrekenen']
        widgets = {'omschrijving': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        artikel_keuzelijst(self.fields['artikel'])

    def clean(self):
        d = super().clean()
        if d.get('toestel') and d.get('artikel') and d['toestel'].artikel_id != d['artikel'].pk:
            self.add_error('toestel', 'Dit toestel hoort niet bij het gekozen artikel.')
        if d.get('toestel'):
            d['aantal'] = 1
        return d


class OntbrekendForm(OrgModelForm):
    class Meta:
        model = Ontbrekend
        fields = ['artikel', 'toestel', 'opdracht', 'aantal', 'status', 'opmerking']
        widgets = {'opmerking': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        artikel_keuzelijst(self.fields['artikel'])

    def clean(self):
        d = super().clean()
        if d.get('toestel') and d.get('artikel') and d['toestel'].artikel_id != d['artikel'].pk:
            self.add_error('toestel', 'Dit toestel hoort niet bij het gekozen artikel.')
        return d


class OnderhoudForm(OrgModelForm):
    class Meta:
        model = Onderhoud
        fields = ['artikel', 'toestel', 'soort', 'omschrijving', 'gepland_op', 'status', 'uitgevoerd_op',
                  'uitgevoerd_door', 'kosten', 'schademelding']
        widgets = {'gepland_op': DatumInput(), 'uitgevoerd_op': DatumInput(),
                   'omschrijving': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        artikel_keuzelijst(self.fields['artikel'])
        self.fields['schademelding'].queryset = self.fields['schademelding'].queryset.filter(
            status__in=['open', 'in_herstel'])

    def clean(self):
        d = super().clean()
        if d.get('toestel') and d.get('artikel') and d['toestel'].artikel_id != d['artikel'].pk:
            self.add_error('toestel', 'Dit toestel hoort niet bij het gekozen artikel.')
        return d
