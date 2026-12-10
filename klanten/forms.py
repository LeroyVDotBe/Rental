from django import forms

from core.mixins import OrgModelForm

from .models import Contactpersoon, Klant


class KlantForm(OrgModelForm):
    class Meta:
        model = Klant
        fields = ['type', 'naam', 'btw_nummer', 'btw_regime', 'email', 'email_facturatie', 'telefoon', 'gsm',
                  'website', 'straat', 'postcode', 'gemeente', 'land', 'standaard_korting', 'octopus_klantcode',
                  'notities', 'actief']
        widgets = {'notities': forms.Textarea(attrs={'rows': 3})}

    def clean(self):
        d = super().clean()
        if d.get('type') == Klant.Type.PARTICULIER and d.get('btw_regime') in ('medecontractant', 'intracom'):
            self.add_error('btw_regime', 'Een particulier kan geen verlegde btw hebben.')
        return d


class ContactpersoonForm(OrgModelForm):
    class Meta:
        model = Contactpersoon
        fields = ['naam', 'functie', 'email', 'telefoon', 'hoofdcontact']
