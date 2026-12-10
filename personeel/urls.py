from django.urls import path

from . import views

app_name = 'personeel'

urlpatterns = [
    path('', views.MedewerkerLijst.as_view(), name='lijst'),
    path('nieuw/', views.MedewerkerNieuw.as_view(), name='nieuw'),
    path('<int:pk>/', views.medewerker_detail, name='detail'),
    path('<int:pk>/wijzig/', views.MedewerkerWijzig.as_view(), name='wijzig'),
    path('<int:pk>/verwijder/', views.MedewerkerVerwijder.as_view(), name='verwijder'),
    path('functies/', views.FunctieLijst.as_view(), name='functies'),
    path('functies/nieuw/', views.FunctieNieuw.as_view(), name='functie_nieuw'),
    path('functies/<int:pk>/', views.FunctieWijzig.as_view(), name='functie_wijzig'),
    path('functies/<int:pk>/verwijder/', views.FunctieVerwijder.as_view(), name='functie_verwijder'),
    path('beschikbaarheid/', views.beschikbaarheid, name='beschikbaarheid'),
    path('afwezigheid/nieuw/', views.afwezigheid_nieuw, name='afwezigheid_nieuw'),
    path('afwezigheid/<int:pk>/verwijder/', views.afwezigheid_verwijder, name='afwezigheid_verwijder'),
]
