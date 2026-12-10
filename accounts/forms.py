from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm, UserCreationForm
from django.contrib.auth.password_validation import validate_password

from core.mixins import OrgFormMixin

from .models import Gebruiker, Lidmaatschap, Organisatie, Rol, Uitnodiging
from .rollen import GEEN, LEZEN, MODULES, SCHRIJVEN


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


def _toewijsbaar(organisatie, rol_van_aanmaker):
    """Rollen die deze gebruiker mag toekennen: nooit meer rechten dan hij zelf heeft."""
    rollen = Rol.objects.filter(organisatie=organisatie)
    return Rol.objects.filter(pk__in=[r.pk for r in rollen if r.valt_binnen(rol_van_aanmaker)])


class NieuweGebruikerForm(OrgFormMixin, forms.Form):
    username = forms.CharField(label='Gebruikersnaam', max_length=150)
    first_name = forms.CharField(label='Voornaam', max_length=150, required=False)
    last_name = forms.CharField(label='Achternaam', max_length=150, required=False)
    email = forms.EmailField(label='E-mail', required=False)
    wachtwoord = forms.CharField(label='Wachtwoord', widget=forms.PasswordInput, min_length=10,
                                 help_text='Minstens 10 tekens. Laat de gebruiker het nadien zelf wijzigen.')
    rol = forms.ModelChoiceField(queryset=Rol.objects.none(), label='Rol')

    def __init__(self, *args, rol_van_aanmaker=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['rol'].queryset = _toewijsbaar(self.organisatie, rol_van_aanmaker)

    def clean_username(self):
        naam = self.cleaned_data['username'].strip()
        if Gebruiker.objects.filter(username__iexact=naam).exists():
            raise forms.ValidationError('Deze gebruikersnaam bestaat al. Wil je een bestaande gebruiker '
                                        'toegang geven? Stuur dan een uitnodiging.')
        return naam

    def clean_wachtwoord(self):
        pw = self.cleaned_data['wachtwoord']
        validate_password(pw)
        return pw


class LidmaatschapForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Lidmaatschap
        fields = ['rol', 'actief']
        labels = {'actief': 'Toegang actief'}

    def __init__(self, *args, rol_van_aanmaker=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['rol'].queryset = _toewijsbaar(self.organisatie, rol_van_aanmaker)


class RolForm(OrgFormMixin, forms.ModelForm):
    """Naam en beschrijving plus per module een niveau (veld ``m_<module>``)."""

    class Meta:
        model = Rol
        fields = ['naam', 'beschrijving', 'alleen_eigen_opdrachten']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.vergrendeld = self.instance.pk and self.instance.is_eigenaar
        for code, (naam, uitleg, (lees, schrijf)) in MODULES.items():
            veld = forms.TypedChoiceField(
                label=naam, help_text=uitleg, coerce=int, widget=forms.RadioSelect,
                choices=[(GEEN, 'Geen'), (LEZEN, lees), (SCHRIJVEN, schrijf)],
                initial=self.instance.niveau(code) if self.instance.pk else GEEN)
            if code == 'dashboard':
                veld.choices = [(GEEN, 'Geen'), (LEZEN, lees)]
            if self.vergrendeld:
                veld.disabled = True
            self.fields[f'm_{code}'] = veld
        if self.vergrendeld:
            self.fields['alleen_eigen_opdrachten'].disabled = True

    def module_velden(self):
        return [self[f'm_{code}'] for code in MODULES]

    def clean_naam(self):
        naam = self.cleaned_data['naam'].strip()
        qs = Rol.objects.filter(organisatie=self.organisatie, naam__iexact=naam).exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError('Er bestaat al een rol met deze naam.')
        return naam

    def save(self, commit=True):
        rol = super().save(commit=False)
        if not self.vergrendeld:
            rol.rechten = {code: self.cleaned_data[f'm_{code}'] for code in MODULES}
        if commit:
            rol.save()
        return rol


class UitnodigingForm(OrgFormMixin, forms.ModelForm):
    geldig_dagen = forms.IntegerField(label='Link geldig (dagen)', initial=7, min_value=1, max_value=60)

    class Meta:
        model = Uitnodiging
        fields = ['naam', 'email', 'rol']

    def __init__(self, *args, rol_van_aanmaker=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['rol'].queryset = _toewijsbaar(self.organisatie, rol_van_aanmaker)
        self.fields['naam'].help_text = 'Voor wie is de uitnodiging? Enkel ter info.'
        self.fields['email'].help_text = 'Optioneel. Is e-mail ingesteld, dan wordt de link ook gemaild.'


class AanmeldForm(OrgFormMixin, UserCreationForm):
    """Nieuw account aanmaken via een uitnodiging."""

    class Meta:
        model = Gebruiker
        fields = ['username', 'first_name', 'last_name', 'email']
        labels = {'username': 'Gebruikersnaam', 'first_name': 'Voornaam', 'last_name': 'Achternaam',
                  'email': 'E-mail'}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['first_name'].required = True
        for naam in ('password1', 'password2'):
            self.fields[naam].widget.attrs['class'] = 'form-control'
        self.fields['password1'].label = 'Wachtwoord'
        self.fields['password2'].label = 'Wachtwoord bevestigen'
        self.fields['password2'].help_text = ''


class OrganisatieForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Organisatie
        fields = ['naam', 'ondernemingsnummer', 'straat', 'postcode', 'gemeente', 'land', 'email', 'telefoon',
                  'website', 'iban', 'logo', 'prefix_offerte', 'prefix_opdracht', 'prefix_bon',
                  'offerte_voorwaarden', 'actief']
        widgets = {'offerte_voorwaarden': forms.Textarea(attrs={'rows': 4})}
