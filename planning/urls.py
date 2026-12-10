from django.urls import path

from . import views

app_name = 'planning'

urlpatterns = [
    path('', views.kalender, name='kalender'),
    path('kalender.json', views.kalender_json, name='kalender_json'),
    path('beschikbaar.json', views.beschikbaar_json, name='beschikbaar_json'),
    path('mijn/', views.mijn_planning, name='mijn'),
    path('inhuur/', views.inhuur_lijst, name='inhuur'),
    path('inhuur/<int:pk>/', views.inhuur_wijzig, name='inhuur_wijzig'),
    path('opdrachten/', views.OpdrachtLijst.as_view(), name='lijst'),
    path('opdrachten/nieuw/', views.OpdrachtNieuw.as_view(), name='opdracht_nieuw'),
    path('opdrachten/<int:pk>/', views.opdracht_detail, name='opdracht_detail'),
    path('opdrachten/<int:pk>/wijzig/', views.OpdrachtWijzig.as_view(), name='opdracht_wijzig'),
    path('opdrachten/<int:pk>/verwijder/', views.OpdrachtVerwijder.as_view(), name='opdracht_verwijder'),
    path('opdrachten/<int:pk>/status/', views.opdracht_status, name='opdracht_status'),
    path('opdrachten/<int:pk>/kopieer/', views.opdracht_kopieer, name='opdracht_kopieer'),
    path('opdrachten/<int:pk>/reservering/', views.reservering_nieuw, name='reservering_nieuw'),
    path('reservering/<int:pk>/', views.reservering_wijzig, name='reservering_wijzig'),
    path('reservering/<int:pk>/verwijder/', views.reservering_verwijder, name='reservering_verwijder'),
    path('opdrachten/<int:opdracht_pk>/crew/nieuw/', views.crew_form, name='crew_nieuw'),
    path('opdrachten/<int:opdracht_pk>/crew/<int:pk>/', views.crew_form, name='crew_wijzig'),
    path('crew/<int:pk>/verwijder/', views.crew_verwijder, name='crew_verwijder'),
    path('crew/<int:pk>/bevestig/', views.crew_bevestig, name='crew_bevestig'),
]
