from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.mixins import module_vereist

from .forms import (LidmaatschapForm, LoginForm, NieuweGebruikerForm, OrganisatieForm, ProfielForm,
                    WachtwoordForm)
from .models import Gebruiker, Lidmaatschap, Organisatie, Rol


class Inloggen(LoginView):
    template_name = 'accounts/login.html'
    authentication_form = LoginForm
    redirect_authenticated_user = True


@login_required
@require_POST
def wissel_organisatie(request, pk):
    org = get_object_or_404(request.user.organisaties(), pk=pk)
    request.session['organisatie_id'] = org.pk
    request.user.laatste_organisatie = org
    request.user.save(update_fields=['laatste_organisatie'])
    messages.info(request, f'Je werkt nu in {org}.')
    return redirect('dashboard')


@login_required
def profiel(request):
    form = ProfielForm(request.POST or None, instance=request.user, prefix='p')
    pw = WachtwoordForm(request.user, request.POST or None, prefix='w')
    if request.method == 'POST':
        if 'profiel' in request.POST and form.is_valid():
            form.save()
            messages.success(request, 'Profiel opgeslagen.')
            return redirect('profiel')
        if 'wachtwoord' in request.POST and pw.is_valid():
            pw.save()
            update_session_auth_hash(request, pw.user)
            messages.success(request, 'Wachtwoord gewijzigd.')
            return redirect('profiel')
    return render(request, 'accounts/profiel.html', {'form': form, 'pw': pw})


# ---------------------------------------------------------------- gebruikers

@module_vereist('gebruikers')
def gebruikers(request):
    leden = Lidmaatschap.objects.filter(organisatie=request.organisatie).select_related('gebruiker')
    return render(request, 'accounts/gebruikers.html', {'leden': leden, 'rollen': Rol})


@module_vereist('gebruikers', schrijven=True)
def gebruiker_nieuw(request):
    form = NieuweGebruikerForm(request.POST or None, rol_van_aanmaker=request.rol)
    if request.method == 'POST' and form.is_valid():
        d = form.cleaned_data
        gebruiker = Gebruiker.objects.filter(username=d['username']).first()
        if gebruiker is None:
            gebruiker = Gebruiker(username=d['username'], first_name=d['first_name'],
                                  last_name=d['last_name'], email=d['email'])
            gebruiker.set_password(d['wachtwoord'])
            gebruiker.save()
        lid, nieuw = Lidmaatschap.objects.get_or_create(
            gebruiker=gebruiker, organisatie=request.organisatie, defaults={'rol': d['rol']}
        )
        if not nieuw:
            messages.warning(request, f'{gebruiker} was al lid van {request.organisatie}.')
        else:
            messages.success(request, f'{gebruiker} toegevoegd als {lid.get_rol_display()}.')
        return redirect('gebruikers')
    return render(request, 'core/form.html', {'form': form, 'titel': 'Gebruiker toevoegen',
                                              'annuleer_url': '/gebruikers/'})


@module_vereist('gebruikers', schrijven=True)
def gebruiker_wijzig(request, pk):
    lid = get_object_or_404(Lidmaatschap, pk=pk, organisatie=request.organisatie)
    if lid.rol == Rol.EIGENAAR and request.rol != Rol.EIGENAAR:
        messages.error(request, 'Enkel een eigenaar kan een eigenaar aanpassen.')
        return redirect('gebruikers')
    form = LidmaatschapForm(request.POST or None, instance=lid, rol_van_aanmaker=request.rol)
    if request.method == 'POST' and form.is_valid():
        if lid.gebruiker == request.user and (form.cleaned_data['rol'] != request.rol or not form.cleaned_data['actief']):
            messages.error(request, 'Je kan je eigen rol niet verlagen of jezelf deactiveren.')
        else:
            form.save()
            messages.success(request, 'Gebruiker opgeslagen.')
            return redirect('gebruikers')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Rol van {lid.gebruiker}',
                                              'annuleer_url': '/gebruikers/'})


# ---------------------------------------------------------------- organisaties

@module_vereist('organisaties')
def organisaties(request):
    orgs = request.user.organisaties() if not request.user.is_superuser else Organisatie.objects.all()
    return render(request, 'accounts/organisaties.html', {'organisaties': orgs})


@module_vereist('organisaties', schrijven=True)
def organisatie_nieuw(request):
    form = OrganisatieForm(request.POST or None, request.FILES or None)
    if request.method == 'POST' and form.is_valid():
        org = form.save()
        Lidmaatschap.objects.get_or_create(gebruiker=request.user, organisatie=org, defaults={'rol': Rol.EIGENAAR})
        messages.success(request, f'Organisatie {org} aangemaakt. Je bent er eigenaar van.')
        return redirect('organisaties')
    return render(request, 'core/form.html', {'form': form, 'titel': 'Nieuwe organisatie',
                                              'annuleer_url': '/organisaties/', 'multipart': True})


@module_vereist('organisaties', schrijven=True)
def organisatie_wijzig(request, pk):
    org = get_object_or_404(Organisatie, pk=pk)
    if request.user.rol_in(org) != Rol.EIGENAAR:
        messages.error(request, 'Je bent geen eigenaar van deze organisatie.')
        return redirect('organisaties')
    form = OrganisatieForm(request.POST or None, request.FILES or None, instance=org)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Organisatie opgeslagen.')
        return redirect('organisaties')
    return render(request, 'core/form.html', {'form': form, 'titel': f'Organisatie {org}',
                                              'annuleer_url': '/organisaties/', 'multipart': True})
