from django.urls import path

from . import views

app_name = 'inventaris'

urlpatterns = [
    path('', views.ArtikelLijst.as_view(), name='artikelen'),
    path('nieuw/', views.ArtikelNieuw.as_view(), name='artikel_nieuw'),
    path('<int:pk>/', views.artikel_detail, name='artikel_detail'),
    path('<int:pk>/wijzig/', views.ArtikelWijzig.as_view(), name='artikel_wijzig'),
    path('<int:pk>/verwijder/', views.ArtikelVerwijder.as_view(), name='artikel_verwijder'),
    path('<int:pk>/voorraad/', views.voorraad_aanpassen, name='voorraad'),
    path('<int:artikel_pk>/toestel/nieuw/', views.toestel_nieuw, name='toestel_nieuw'),
    path('<int:artikel_pk>/toestellen/bulk/', views.toestellen_bulk, name='toestellen_bulk'),
    path('<int:artikel_pk>/labels/', views.labels, name='labels_artikel'),
    path('labels/', views.labels, name='labels'),
    path('toestel/<int:pk>/', views.toestel_detail, name='toestel_detail'),
    path('toestel/<int:pk>/wijzig/', views.ToestelWijzig.as_view(), name='toestel_wijzig'),
    path('toestel/<int:pk>/verwijder/', views.ToestelVerwijder.as_view(), name='toestel_verwijder'),
    path('qr/<str:code>.svg', views.qr, name='qr'),
    path('keuringen/', views.keuringen, name='keuringen'),
    path('zoek.json', views.artikel_zoek_json, name='zoek_json'),
    path('categorieen/', views.CategorieLijst.as_view(), name='categorieen'),
    path('categorieen/nieuw/', views.CategorieNieuw.as_view(), name='categorie_nieuw'),
    path('categorieen/<int:pk>/', views.CategorieWijzig.as_view(), name='categorie_wijzig'),
    path('categorieen/<int:pk>/verwijder/', views.CategorieVerwijder.as_view(), name='categorie_verwijder'),
    path('locaties/', views.LocatieLijst.as_view(), name='locaties'),
    path('locaties/nieuw/', views.LocatieNieuw.as_view(), name='locatie_nieuw'),
    path('locaties/<int:pk>/', views.LocatieWijzig.as_view(), name='locatie_wijzig'),
    path('locaties/<int:pk>/verwijder/', views.LocatieVerwijder.as_view(), name='locatie_verwijder'),
]
