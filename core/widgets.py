from django import forms


class ZoekSelect(forms.Select):
    """Select met extra zoektekst per optie (data-zoek voor Tom Select, zie static/js/app.js)."""

    def __init__(self, *args, zoekdata=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.zoekdata = zoekdata or {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        optie = super().create_option(name, value, label, selected, index, subindex, attrs)
        zoek = self.zoekdata.get(str(getattr(value, 'value', value)))
        if zoek:
            optie['attrs']['data-zoek'] = zoek
        return optie


def artikel_keuzelijst(veld, leeg='---------'):
    """Toont de artikels van een ModelChoiceField gegroepeerd per categorie en doorzoekbaar op code/merk/model.

    De validatie blijft via de queryset van het veld lopen; enkel de weergave verandert.
    """
    artikels = veld.queryset.select_related('categorie').order_by('categorie__volgorde', 'categorie__naam', 'naam')
    groepen, zoekdata = {}, {}
    for a in artikels:
        groepen.setdefault(a.categorie.naam, []).append((a.pk, a.naam))
        zoekdata[str(a.pk)] = ' '.join(x for x in (a.code, a.merk, a.model, a.categorie.naam) if x)
    veld.widget = ZoekSelect(attrs=dict(veld.widget.attrs), zoekdata=zoekdata)
    veld.choices = [('', leeg)] + list(groepen.items())
