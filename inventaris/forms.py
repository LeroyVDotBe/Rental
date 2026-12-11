from django import forms

from core.mixins import DatumInput, OrgFormMixin, OrgModelForm

from core.widgets import artikel_keuzelijst

from .models import Artikel, Categorie, Kist, Locatie, Toestel

PRIJSVELDEN = ('huurprijs_dag', 'verkoopprijs', 'aankoopprijs')
SOORT_VELDEN = {
    'aantal': 'aantal',
    'voorraad': 'verbruik',
    'min_voorraad': 'verbruik',
    'verkoopprijs': 'verbruik',
    'huurprijs_dag': 'serie aantal',
    'keuring_interval_maanden': 'serie aantal',
    'vermogen_w': 'serie aantal',
}


class ArtikelForm(OrgModelForm):
    class Meta:
        model = Artikel
        fields = ['naam', 'categorie', 'soort', 'merk', 'model', 'code', 'locatie', 'aantal', 'voorraad', 'eenheid',
                  'min_voorraad', 'huurprijs_dag', 'verkoopprijs', 'aankoopprijs', 'gewicht_kg', 'vermogen_w',
                  'keuring_interval_maanden', 'octopus_code', 'omschrijving', 'actief']
        widgets = {'omschrijving': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, prijzen=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not prijzen:
            for v in PRIJSVELDEN:
                self.fields.pop(v)
        # velden die enkel bij een bepaalde soort horen: app.js verbergt de andere
        for veld, soorten in SOORT_VELDEN.items():
            if veld in self.fields:
                self.fields[veld].widget.attrs['data-soort'] = soorten
        if 'aankoopprijs' in self.fields:
            self.fields['aankoopprijs'].required = False
            self.fields['aankoopprijs'].help_text = 'Optioneel. Gebruikt voor de waarde van de inventaris.'
        self.fields['aantal'].help_text = 'Hoeveel stuks je zelf in bezit hebt.'
        self.fields['voorraad'].help_text = 'Huidige voorraad in de gekozen eenheid.'
        self.fields['soort'].help_text = ('Bij individuele toestellen voeg je na het opslaan de toestellen met hun '
                                          'serienummer toe; het aantal wordt dan automatisch geteld.')
        if self.instance.pk:
            # soort wijzigen na gebruik zou de voorraadlogica breken
            if self.instance.toestellen.exists() or self.instance.bonregels.exists():
                self.fields['soort'].disabled = True
                self.fields['soort'].help_text = 'Kan niet meer gewijzigd worden: er zijn toestellen of bonnen.'
            if self.instance.is_verbruik:
                self.fields['voorraad'].disabled = True
                self.fields['voorraad'].help_text = 'Wijzig de voorraad via "Voorraad aanpassen".'

    def clean_aankoopprijs(self):
        # leeg laten mag: wordt dan als 0 bewaard
        return self.cleaned_data.get('aankoopprijs') or 0

    def clean_code(self):
        code = self.cleaned_data.get('code', '').strip()
        if code:
            qs = Artikel.objects.filter(organisatie=self.organisatie, code__iexact=code).exclude(pk=self.instance.pk)
            if qs.exists() or Toestel.objects.filter(organisatie=self.organisatie, code__iexact=code).exists():
                raise forms.ValidationError('Deze scancode is al in gebruik.')
        return code


class ToestelForm(OrgModelForm):
    class Meta:
        model = Toestel
        fields = ['serienummer', 'code', 'rfid_tag', 'status', 'locatie', 'aankoopdatum', 'aankoopprijs',
                  'laatste_keuring', 'volgende_keuring', 'notities']
        widgets = {
            'aankoopdatum': DatumInput(), 'laatste_keuring': DatumInput(), 'volgende_keuring': DatumInput(),
            'notities': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, prijzen=True, **kwargs):
        super().__init__(*args, **kwargs)
        if not prijzen:
            self.fields.pop('aankoopprijs')

    def _uniek(self, veld, label):
        waarde = self.cleaned_data.get(veld, '').strip()
        if waarde and Toestel.objects.filter(organisatie=self.organisatie, **{f'{veld}__iexact': waarde}).exclude(
                pk=self.instance.pk).exists():
            raise forms.ValidationError(f'Deze {label} is al in gebruik.')
        return waarde

    def clean_code(self):
        return self._uniek('code', 'scancode')

    def clean_rfid_tag(self):
        return self._uniek('rfid_tag', 'RFID/NFC-tag')


class ToestellenBulkForm(OrgFormMixin, forms.Form):
    serienummers = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 8}),
        help_text='Eén serienummer per lijn (of scan ze na elkaar). Lege lijnen worden genegeerd.',
        required=False,
    )
    aantal_zonder_sn = forms.IntegerField(
        label='Of: aantal toestellen zonder serienummer', min_value=0, max_value=500, required=False
    )
    locatie = forms.ModelChoiceField(queryset=Locatie.objects.all(), required=False)
    aankoopdatum = forms.DateField(required=False, widget=DatumInput())


class VoorraadForm(OrgFormMixin, forms.Form):
    hoeveelheid = forms.DecimalField(label='Hoeveelheid', help_text='Positief om bij te boeken, negatief om af te boeken.')
    reden = forms.CharField(max_length=200, initial='Levering leverancier')


class CategorieForm(OrgModelForm):
    class Meta:
        model = Categorie
        fields = ['naam', 'icoon', 'volgorde']


class LocatieForm(OrgModelForm):
    class Meta:
        model = Locatie
        fields = ['naam', 'omschrijving']


class KistForm(OrgModelForm):
    class Meta:
        model = Kist
        fields = ['naam', 'code', 'rfid_tag', 'omschrijving', 'locatie', 'gewicht_kg', 'actief']

    def clean_rfid_tag(self):
        tag = (self.cleaned_data.get('rfid_tag') or '').strip()
        if tag and (Kist.objects.filter(organisatie=self.organisatie, rfid_tag__iexact=tag).exclude(
                pk=self.instance.pk).exists()
                or Toestel.objects.filter(organisatie=self.organisatie, rfid_tag__iexact=tag).exists()):
            raise forms.ValidationError('Deze tag wordt al gebruikt door een andere kist of een toestel.')
        return tag

    def clean_code(self):
        code = (self.cleaned_data.get('code') or '').strip()
        if code and Kist.objects.filter(organisatie=self.organisatie, code__iexact=code).exclude(
                pk=self.instance.pk).exists():
            raise forms.ValidationError('Deze code wordt al gebruikt door een andere kist.')
        if code and (Artikel.objects.filter(organisatie=self.organisatie, code__iexact=code).exists()
                     or Toestel.objects.filter(organisatie=self.organisatie, code__iexact=code).exists()):
            raise forms.ValidationError('Deze code wordt al gebruikt door een artikel of toestel.')
        return code

    def clean_naam(self):
        naam = self.cleaned_data['naam'].strip()
        if Kist.objects.filter(organisatie=self.organisatie, naam__iexact=naam).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError('Er bestaat al een kist met deze naam.')
        return naam


class KistInhoudForm(forms.Form):
    artikel = forms.ModelChoiceField(queryset=Artikel.objects.none(), label='Artikel')
    aantal = forms.IntegerField(min_value=1, max_value=9999, initial=1, label='Aantal',
                                help_text='Hoeveel er in de kist zit. Serienummers worden pas bij het laden gescand.')

    def __init__(self, *args, organisatie=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['artikel'].queryset = Artikel.objects.filter(organisatie=organisatie, actief=True)
        artikel_keuzelijst(self.fields['artikel'])
        self.fields['artikel'].widget.attrs['class'] = 'form-select'
        self.fields['aantal'].widget.attrs['class'] = 'form-control'
