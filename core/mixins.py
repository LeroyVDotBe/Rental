from functools import wraps
from urllib.parse import urlencode, urlsplit

from django import forms
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from accounts.rollen import mag


def heeft_organisatieveld(model):
    return any(f.name == 'organisatie' for f in model._meta.get_fields())


# ---------------------------------------------------------------- formulieren

class OrgFormMixin:
    """Beperkt alle keuzelijsten tot de actieve organisatie en zet Bootstrap-stijlen."""

    def __init__(self, *args, organisatie=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.organisatie = organisatie
        for veld in self.fields.values():
            qs = getattr(veld, 'queryset', None)
            if qs is not None and heeft_organisatieveld(qs.model):
                veld.queryset = qs.filter(organisatie=organisatie)
            widget = veld.widget
            if isinstance(widget, (forms.CheckboxInput,)):
                widget.attrs.setdefault('class', 'form-check-input')
            elif isinstance(widget, (forms.Select, forms.SelectMultiple)):
                widget.attrs.setdefault('class', 'form-select')
            elif isinstance(widget, forms.CheckboxSelectMultiple):
                pass
            else:
                widget.attrs.setdefault('class', 'form-control')


class OrgModelForm(OrgFormMixin, forms.ModelForm):
    pass


class DatumInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, attrs=None):
        super().__init__(attrs, format='%Y-%m-%d')


class DatumTijdInput(forms.DateTimeInput):
    input_type = 'datetime-local'

    def __init__(self, attrs=None):
        super().__init__(attrs, format='%Y-%m-%dT%H:%M')


# ---------------------------------------------------------------- rechten

def controleer_toegang(request, module, schrijven=False):
    if not request.user.is_authenticated:
        return 'login'
    if request.organisatie is None:
        return 'geen_org'
    if not mag(request.rol, module, schrijven):
        raise PermissionDenied('Je hebt geen toegang tot deze module.')
    return None


def module_vereist(module, schrijven=False):
    """Decorator voor functie-views."""

    def deco(view):
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            res = controleer_toegang(request, module, schrijven)
            if res == 'login':
                return redirect_to_login(request.get_full_path())
            if res == 'geen_org':
                return render(request, 'core/geen_organisatie.html')
            return view(request, *args, **kwargs)

        return wrapper

    return deco


class ModuleMixin(LoginRequiredMixin):
    module = None
    schrijven = False

    def dispatch(self, request, *args, **kwargs):
        res = controleer_toegang(request, self.module, self.schrijven)
        if res == 'login':
            return self.handle_no_permission()
        if res == 'geen_org':
            return render(request, 'core/geen_organisatie.html')
        return super().dispatch(request, *args, **kwargs)


class OrgQuerysetMixin:
    def get_queryset(self):
        return super().get_queryset().filter(organisatie=self.request.organisatie)


# ---------------------------------------------------------------- generieke views

class OrgListView(ModuleMixin, OrgQuerysetMixin, ListView):
    search_fields = ()
    paginate_by = 50

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get('q', '').strip()
        if q and self.search_fields:
            filt = Q()
            for f in self.search_fields:
                filt |= Q(**{f'{f}__icontains': q})
            qs = qs.filter(filt)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['q'] = self.request.GET.get('q', '')
        return ctx


class OrgDetailView(ModuleMixin, OrgQuerysetMixin, DetailView):
    pass


class _OrgFormView(ModuleMixin):
    schrijven = True
    template_name = 'core/form.html'
    titel = ''
    annuleer_url = None

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['organisatie'] = self.request.organisatie
        return kwargs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['titel'] = self.get_titel()
        ctx['annuleer_url'] = self.get_annuleer_url()
        return ctx

    def get_titel(self):
        return self.titel

    # Velden met bedragen: weggelaten voor rollen zonder schrijfrecht op 'prijzen' (de waarde blijft dan behouden).
    prijsvelden = ()

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        if self.prijsvelden and not mag(self.request.rol, 'prijzen', True):
            for naam in self.prijsvelden:
                form.fields.pop(naam, None)
        return form

    def get_annuleer_url(self):
        if self.annuleer_url:
            return self.annuleer_url
        terug = self.request.GET.get('terug', '')
        if terug.startswith('/') and not terug.startswith('//'):
            return terug
        referer = self.request.META.get('HTTP_REFERER', '')
        if referer and urlsplit(referer).path != self.request.path:
            return referer
        return reverse_lazy('dashboard')


class OrgCreateView(_OrgFormView, CreateView):
    # Knop "Opslaan & nog een": na opslaan meteen een leeg formulier. De velden in nog_een_overnemen
    # worden ingevuld met de waarde van het vorige item (bv. dezelfde categorie bij veel artikels na elkaar).
    nog_een_knop = True
    nog_een_overnemen = ()

    def get_initial(self):
        init = super().get_initial()
        for veld in self.nog_een_overnemen:
            if self.request.GET.get(veld):
                init[veld] = self.request.GET[veld]
        return init

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['nog_een'] = self.nog_een_knop
        return ctx

    def form_valid(self, form):
        form.instance.organisatie = self.request.organisatie
        resp = super().form_valid(form)
        if self.nog_een_knop and 'nog_een' in self.request.POST:
            messages.success(self.request, f'"{self.object}" werd aangemaakt. Vul het volgende in.')
            params = {}
            for veld in self.nog_een_overnemen:
                waarde = form.cleaned_data.get(veld)
                if waarde not in (None, ''):
                    params[veld] = getattr(waarde, 'pk', waarde)
            terug = str(self.get_annuleer_url())
            if terug.startswith('/'):
                params['terug'] = terug
            elif urlsplit(terug).path:
                params['terug'] = urlsplit(terug).path
            return redirect(f'{self.request.path}?{urlencode(params)}')
        messages.success(self.request, f'"{self.object}" werd aangemaakt.')
        return resp


class OrgUpdateView(_OrgFormView, OrgQuerysetMixin, UpdateView):
    def form_valid(self, form):
        resp = super().form_valid(form)
        messages.success(self.request, f'"{self.object}" werd opgeslagen.')
        return resp


class OrgDeleteView(ModuleMixin, OrgQuerysetMixin, DeleteView):
    schrijven = True
    template_name = 'core/confirm_delete.html'

    def form_valid(self, form):
        from django.db.models import ProtectedError
        naam = str(self.get_object())
        try:
            resp = super().form_valid(form)
        except ProtectedError:
            messages.error(self.request, f'"{naam}" kan niet verwijderd worden omdat het nog gebruikt wordt.')
            from django.shortcuts import redirect
            return redirect(self.request.META.get('HTTP_REFERER') or 'dashboard')
        messages.success(self.request, f'"{naam}" werd verwijderd.')
        return resp
