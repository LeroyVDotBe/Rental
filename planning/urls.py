from django.urls import path

from . import agenda, project, views

app_name = 'planning'

urlpatterns = [
    path('', views.kalender, name='kalender'),
    path('kalender.json', views.kalender_json, name='kalender_json'),
    path('beschikbaar.json', views.beschikbaar_json, name='beschikbaar_json'),
    path('mijn/', views.mijn_planning, name='mijn'),
    path('agenda-link/', agenda.agenda_link, name='agenda_link'),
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
    path('opdrachten/<int:pk>/sjabloon/', views.sjabloon_toepassen, name='sjabloon_toepassen'),
    path('opdrachten/<int:pk>/als-sjabloon/', views.sjabloon_van_opdracht, name='sjabloon_van_opdracht'),
    path('opdrachten/<int:pk>/bestanden/', project.bestand_nieuw, name='bestand_nieuw'),
    path('bestanden/<int:pk>/', project.bestand_open, name='bestand_open'),
    path('bestanden/<int:pk>/wijzig/', project.bestand_wijzig, name='bestand_wijzig'),
    path('bestanden/<int:pk>/verwijder/', project.bestand_verwijder, name='bestand_verwijder'),
    path('opdrachten/<int:pk>/vraagprijs/', project.vraagprijs, name='vraagprijs'),
    path('opdrachten/<int:pk>/kosten/', project.extra_kost_nieuw, name='extra_kost_nieuw'),
    path('kosten/<int:pk>/verwijder/', project.extra_kost_verwijder, name='extra_kost_verwijder'),
    path('sjablonen/', views.SjabloonLijst.as_view(), name='sjablonen'),
    path('sjablonen/nieuw/', views.SjabloonNieuw.as_view(), name='sjabloon_nieuw'),
    path('sjablonen/<int:pk>/', views.sjabloon_detail, name='sjabloon_detail'),
    path('sjablonen/<int:pk>/wijzig/', views.SjabloonWijzig.as_view(), name='sjabloon_wijzig'),
    path('sjablonen/<int:pk>/verwijder/', views.SjabloonVerwijder.as_view(), name='sjabloon_verwijder'),
]
