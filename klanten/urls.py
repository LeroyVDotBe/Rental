from django.urls import path

from . import views

app_name = 'klanten'

urlpatterns = [
    path('', views.KlantLijst.as_view(), name='lijst'),
    path('nieuw/', views.KlantNieuw.as_view(), name='nieuw'),
    path('<int:pk>/', views.klant_detail, name='detail'),
    path('<int:pk>/wijzig/', views.KlantWijzig.as_view(), name='wijzig'),
    path('<int:pk>/verwijder/', views.KlantVerwijder.as_view(), name='verwijder'),
    path('<int:klant_pk>/contact/nieuw/', views.contact_form, name='contact_nieuw'),
    path('<int:klant_pk>/contact/<int:pk>/', views.contact_form, name='contact_wijzig'),
    path('<int:klant_pk>/contact/<int:pk>/verwijder/', views.contact_verwijder, name='contact_verwijder'),
    path('<int:klant_pk>/info.json', views.contactpersonen_json, name='info_json'),
]
