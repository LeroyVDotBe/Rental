from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path('inloggen/', views.Inloggen.as_view(), name='login'),
    path('uitloggen/', LogoutView.as_view(), name='logout'),
    path('inloggen/verificatie/', views.inloggen_tweestap, name='login_tweestap'),
    path('profiel/', views.profiel, name='profiel'),
    path('profiel/beveiliging/', views.beveiliging_view, name='beveiliging'),
    path('profiel/beveiliging/tweestap/', views.tweestap_instellen, name='tweestap_instellen'),
    path('profiel/beveiliging/tweestap/uit/', views.tweestap_uit, name='tweestap_uit'),
    path('profiel/beveiliging/herstelcodes/', views.herstelcodes_nieuw, name='herstelcodes_nieuw'),
    path('profiel/beveiliging/sessies/<int:pk>/afmelden/', views.sessie_intrekken, name='sessie_intrekken'),
    path('profiel/beveiliging/sessies/afmelden/', views.sessies_intrekken, name='sessies_intrekken'),
    path('organisatie/<int:pk>/kies/', views.wissel_organisatie, name='wissel_organisatie'),
    path('gebruikers/', views.gebruikers, name='gebruikers'),
    path('gebruikers/nieuw/', views.gebruiker_nieuw, name='gebruiker_nieuw'),
    path('gebruikers/<int:pk>/', views.gebruiker_wijzig, name='gebruiker_wijzig'),
    path('gebruikers/<int:pk>/verwijderen/', views.gebruiker_verwijder, name='gebruiker_verwijder'),
    path('gebruikers/<int:pk>/afmelden/', views.gebruiker_afmelden, name='gebruiker_afmelden'),
    path('gebruikers/alle/', views.alle_gebruikers, name='alle_gebruikers'),
    path('gebruikers/alle/<int:pk>/tweestap-wissen/', views.account_beveiliging_reset,
         name='account_beveiliging_reset'),
    path('gebruikers/rollen/nieuw/', views.rol_bewerk, name='rol_nieuw'),
    path('gebruikers/rollen/<int:pk>/', views.rol_bewerk, name='rol_wijzig'),
    path('gebruikers/rollen/<int:pk>/verwijderen/', views.rol_verwijder, name='rol_verwijder'),
    path('gebruikers/uitnodigen/', views.uitnodiging_nieuw, name='uitnodiging_nieuw'),
    path('gebruikers/uitnodigingen/<int:pk>/link/', views.uitnodiging_link, name='uitnodiging_link'),
    path('gebruikers/uitnodigingen/<int:pk>/intrekken/', views.uitnodiging_intrekken, name='uitnodiging_intrekken'),
    path('uitnodiging/<str:token>/', views.uitnodiging, name='uitnodiging'),
    path('organisaties/', views.organisaties, name='organisaties'),
    path('organisaties/nieuw/', views.organisatie_nieuw, name='organisatie_nieuw'),
    path('organisaties/<int:pk>/', views.organisatie_wijzig, name='organisatie_wijzig'),
]
