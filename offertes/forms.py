from django import forms
from django.forms import inlineformset_factory

from core.widgets import artikel_keuzelijst
from core.mixins import DatumInput, DatumTijdInput, OrgModelForm
from planning.forms import beperk_contactpersonen

from .models import Offerte, OfferteRegel


class OfferteForm(OrgModelForm):
    class Meta:
        model = Offerte
        fields = ['titel', 'klant', 'contactpersoon', 'datum', 'geldig_tot', 'type', 'locatie_naam', 'locatie_adres',
                  'opbouw_start', 'event_start', 'event_einde', 'afbraak_einde', 'korting_pct', 'inleiding',
                  'opmerkingen', 'octopus_nummer']
        widgets = {
            'datum': DatumInput(), 'geldig_tot': DatumInput(),
            'opbouw_start': DatumTijdInput(), 'event_start': DatumTijdInput(),
            'event_einde': DatumTijdInput(), 'afbraak_einde': DatumTijdInput(),
            'inleiding': forms.Textarea(attrs={'rows': 2}), 'opmerkingen': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['klant'].queryset = self.fields['klant'].queryset.filter(actief=True)
        klant_id = self.data.get('klant') or self.initial.get('klant') or self.instance.klant_id
        beperk_contactpersonen(self, self.organisatie, klant_id)

    def clean(self):
        d = super().clean()
        s, e = d.get('opbouw_start'), d.get('afbraak_einde')
        if s and e and e <= s:
            self.add_error('afbraak_einde', 'Het einde moet na de start liggen.')
        return d


class RegelForm(OrgModelForm):
    class Meta:
        model = OfferteRegel
        fields = ['soort', 'artikel', 'functie', 'omschrijving', 'aantal', 'dagen', 'eenheidsprijs', 'korting_pct',
                  'btw_pct', 'volgorde']
        widgets = {'volgorde': forms.HiddenInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['artikel'].queryset = self.fields['artikel'].queryset.filter(actief=True)
        for naam in ('aantal', 'dagen', 'eenheidsprijs', 'korting_pct'):
            self.fields[naam].widget.attrs.update({'step': '0.01', 'class': 'form-control form-control-sm text-end'})
        for naam in ('soort', 'artikel', 'functie', 'btw_pct'):
            self.fields[naam].widget.attrs['class'] = 'form-select form-select-sm'
        self.fields['omschrijving'].widget.attrs['class'] = 'form-control form-control-sm'
        artikel_keuzelijst(self.fields['artikel'])


RegelFormSet = inlineformset_factory(Offerte, OfferteRegel, form=RegelForm, extra=0, can_delete=True)
