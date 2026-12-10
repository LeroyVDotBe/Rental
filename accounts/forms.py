from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm

from core.mixins import OrgFormMixin

from .models import Gebruiker, Lidmaatschap, Organisatie, Rol


class LoginForm(AuthenticationForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].label = 'Gebruikersnaam'
        self.fields['password'].label = 'Wachtwoord'
        for f in self.fields.values():
            f.widget.attrs['class'] = 'form-control form-control-lg'


class WachtwoordForm(OrgFormMixin, PasswordChangeForm):
    pass


class ProfielForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Gebruiker
        fields = ['first_name', 'last_name', 'email', 'telefoon']
        labels = {'first_name': 'Voornaam', 'last_name': 'Achternaam', 'email': 'E-mail'}


class NieuweGebruikerForm(OrgFormMixin, forms.Form):
    username = forms.CharField(label='Gebruikersnaam', max_length=150)
    first_name = forms.CharField(label='Voornaam', max_length=150, required=False)
    last_name = forms.CharField(label='Achternaam', max_length=150, required=False)
    email = forms.EmailField(label='E-mail', required=False)
    wachtwoord = forms.CharField(label='Wachtwoord', widget=forms.PasswordInput, min_length=8,
                                 help_text='Minstens 8 tekens. Bestaat de gebruiker al, dan wordt dit genegeerd.')
    rol = forms.ChoiceField(choices=Rol.choices)

    def __init__(self, *args, rol_van_aanmaker=None, **kwargs):
        super().__init__(*args, **kwargs)
        if rol_van_aanmaker != Rol.EIGENAAR:
            self.fields['rol'].choices = [c for c in Rol.choices if c[0] != Rol.EIGENAAR]


class LidmaatschapForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Lidmaatschap
        fields = ['rol', 'actief']

    def __init__(self, *args, rol_van_aanmaker=None, **kwargs):
        super().__init__(*args, **kwargs)
        if rol_van_aanmaker != Rol.EIGENAAR:
            self.fields['rol'].choices = [c for c in Rol.choices if c[0] != Rol.EIGENAAR]


class OrganisatieForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Organisatie
        fields = ['naam', 'ondernemingsnummer', 'straat', 'postcode', 'gemeente', 'land', 'email', 'telefoon',
                  'website', 'iban', 'logo', 'prefix_offerte', 'prefix_opdracht', 'prefix_bon',
                  'offerte_voorwaarden', 'actief']
        widgets = {'offerte_voorwaarden': forms.Textarea(attrs={'rows': 4})}
