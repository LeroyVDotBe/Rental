from django import forms

from core.mixins import OrgFormMixin

from .models import Instellingen

GROEPEN = [
    ('Weergave', 'palette', ['app_naam', 'accentkleur']),
    ('Planning', 'calendar3', ['opbouw_uur', 'afbraak_uur', 'dubbele_boekingen']),
    ('Offertes', 'file-earmark-text', ['offerte_geldigheid_dagen']),
    ('Magazijn', 'house-gear', ['keuring_vervallen', 'bon_groeperen_vanaf', 'bon_voorwaarden']),
    ('Waarschuwingen op dashboard en magazijn', 'bell',
     ['keuring_waarschuwing_dagen', 'overboeking_horizon_dagen', 'crew_bevestiging_dagen', 'vertrek_dagen',
      'uitlever_dagen']),
    ('E-mailmeldingen', 'envelope', ['mail_crew', 'mail_offerte_klant', 'mail_dagoverzicht', 'dagoverzicht_aan']),
    ('Bestanden', 'paperclip', ['bestanden_quotum_mb', 'bestanden_bewaren_maanden']),
    ('Beveiliging', 'shield-lock', ['tweestap_verplicht']),
]


class InstellingenForm(OrgFormMixin, forms.ModelForm):
    class Meta:
        model = Instellingen
        fields = [v for _, _, velden in GROEPEN for v in velden]
        widgets = {
            'accentkleur': forms.TextInput(attrs={'type': 'color'}),
            'opbouw_uur': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'afbraak_uur': forms.TimeInput(attrs={'type': 'time'}, format='%H:%M'),
            'bon_voorwaarden': forms.Textarea(attrs={'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['accentkleur'].widget.attrs['class'] = 'form-control form-control-color'
        for naam in ('keuring_waarschuwing_dagen', 'overboeking_horizon_dagen', 'crew_bevestiging_dagen',
                     'vertrek_dagen', 'uitlever_dagen', 'offerte_geldigheid_dagen'):
            self.fields[naam].widget.attrs.update({'min': 1, 'max': 365})
        self.fields['bon_groeperen_vanaf'].widget.attrs.update({'min': 0, 'max': 9999})

    def clean(self):
        d = super().clean()
        for naam in ('keuring_waarschuwing_dagen', 'overboeking_horizon_dagen', 'crew_bevestiging_dagen',
                     'vertrek_dagen', 'uitlever_dagen', 'offerte_geldigheid_dagen'):
            if d.get(naam) is not None and not 1 <= d[naam] <= 365:
                self.add_error(naam, 'Kies een waarde tussen 1 en 365.')
        return d

    def clean_dagoverzicht_aan(self):
        from django.core.validators import validate_email
        adressen = [a.strip() for a in self.cleaned_data.get('dagoverzicht_aan', '').replace(';', ',').split(',')
                    if a.strip()]
        for a in adressen:
            try:
                validate_email(a)
            except forms.ValidationError:
                raise forms.ValidationError(f'"{a}" is geen geldig e-mailadres.')
        return ', '.join(adressen)

    def groepen(self):
        return [(titel, icoon, [self[v] for v in velden]) for titel, icoon, velden in GROEPEN]
