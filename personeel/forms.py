from django import forms

from accounts.models import Gebruiker
from core.mixins import DatumInput, OrgModelForm

from .models import Afwezigheid, Functie, Medewerker


class FunctieForm(OrgModelForm):
    class Meta:
        model = Functie
        fields = ['naam', 'dagprijs', 'kostprijs']


class MedewerkerForm(OrgModelForm):
    class Meta:
        model = Medewerker
        fields = ['voornaam', 'achternaam', 'type', 'functies', 'email', 'telefoon', 'dagprijs', 'btw_nummer',
                  'rijbewijs', 'gebruiker', 'notities', 'actief']
        widgets = {'functies': forms.CheckboxSelectMultiple, 'notities': forms.Textarea(attrs={'rows': 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # enkel logins van deze organisatie mogen gekoppeld worden
        self.fields['gebruiker'].queryset = Gebruiker.objects.filter(
            lidmaatschappen__organisatie=self.organisatie).distinct()
        self.fields['gebruiker'].label = 'Login'


class AfwezigheidForm(OrgModelForm):
    class Meta:
        model = Afwezigheid
        fields = ['medewerker', 'start', 'einde', 'reden', 'opmerking']
        widgets = {'start': DatumInput(), 'einde': DatumInput()}

    def __init__(self, *args, eigen_medewerker=None, **kwargs):
        super().__init__(*args, **kwargs)
        if eigen_medewerker is not None:
            self.fields['medewerker'].queryset = Medewerker.objects.filter(pk=eigen_medewerker.pk)
            self.fields['medewerker'].initial = eigen_medewerker.pk

    def clean(self):
        d = super().clean()
        if d.get('start') and d.get('einde') and d['einde'] < d['start']:
            self.add_error('einde', 'De einddatum ligt voor de startdatum.')
        return d
