from django.urls import path

from . import views

app_name = 'magazijn'

urlpatterns = [
    path('', views.overzicht, name='overzicht'),
    path('bonnen/', views.BonLijst.as_view(), name='bonnen'),
    path('bonnen/nieuw/<int:opdracht_pk>/', views.bon_nieuw, name='bon_nieuw'),
    path('bonnen/<int:pk>/', views.bon_detail, name='bon_detail'),
    path('bonnen/<int:pk>/wijzig/', views.bon_wijzig, name='bon_wijzig'),
    path('bonnen/<int:pk>/verwijder/', views.bon_verwijder, name='bon_verwijder'),
    path('bonnen/<int:pk>/toevoegen/', views.regel_toevoegen, name='regel_toevoegen'),
    path('bonnen/<int:pk>/scan/', views.scan_toevoegen, name='scan_toevoegen'),
    path('bonnen/<int:pk>/kisten/', views.kisten_toevoegen, name='kisten_toevoegen'),
    path('bonnen/<int:pk>/kisten/<int:kist_pk>/verwijder/', views.kist_van_bon, name='kist_van_bon'),
    path('bonnen/<int:pk>/uitgeven/', views.bon_uitgeven, name='bon_uitgeven'),
    path('bonnen/<int:pk>/handtekening/', views.bon_handtekening, name='bon_handtekening'),
    path('bonnen/<int:pk>/retour/', views.bon_retour, name='bon_retour'),
    path('bonnen/<int:pk>/pdf/', views.bon_pdf, name='bon_pdf'),
    path('bonnen/<int:pk>/alles-geladen/', views.alles_geladen, name='alles_geladen'),
    path('regel/<int:pk>/', views.regel_aanpassen, name='regel_aanpassen'),
    path('regel/<int:pk>/geladen/', views.regel_geladen, name='regel_geladen'),
    path('retour/', views.retour_scan, name='retour_scan'),
    path('retour/opdracht/<int:pk>/alles/', views.opdracht_alles_retour, name='opdracht_alles_retour'),
    path('schade/', views.SchadeLijst.as_view(), name='schade'),
    path('schade/nieuw/', views.SchadeNieuw.as_view(), name='schade_nieuw'),
    path('schade/<int:pk>/', views.SchadeWijzig.as_view(), name='schade_wijzig'),
    path('ontbrekend/', views.OntbrekendLijst.as_view(), name='ontbrekend'),
    path('ontbrekend/nieuw/', views.OntbrekendNieuw.as_view(), name='ontbrekend_nieuw'),
    path('ontbrekend/<int:pk>/', views.OntbrekendWijzig.as_view(), name='ontbrekend_wijzig'),
    path('onderhoud/', views.OnderhoudLijst.as_view(), name='onderhoud'),
    path('onderhoud/nieuw/', views.OnderhoudNieuw.as_view(), name='onderhoud_nieuw'),
    path('onderhoud/<int:pk>/', views.OnderhoudWijzig.as_view(), name='onderhoud_wijzig'),
]
