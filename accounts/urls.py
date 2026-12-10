from django.contrib.auth.views import LogoutView
from django.urls import path

from . import views

urlpatterns = [
    path('inloggen/', views.Inloggen.as_view(), name='login'),
    path('uitloggen/', LogoutView.as_view(), name='logout'),
    path('profiel/', views.profiel, name='profiel'),
    path('organisatie/<int:pk>/kies/', views.wissel_organisatie, name='wissel_organisatie'),
    path('gebruikers/', views.gebruikers, name='gebruikers'),
    path('gebruikers/nieuw/', views.gebruiker_nieuw, name='gebruiker_nieuw'),
    path('gebruikers/<int:pk>/', views.gebruiker_wijzig, name='gebruiker_wijzig'),
    path('gebruikers/<int:pk>/verwijderen/', views.gebruiker_verwijder, name='gebruiker_verwijder'),
    path('gebruikers/alle/', views.alle_gebruikers, name='alle_gebruikers'),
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
