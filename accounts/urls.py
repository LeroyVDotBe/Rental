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
    path('organisaties/', views.organisaties, name='organisaties'),
    path('organisaties/nieuw/', views.organisatie_nieuw, name='organisatie_nieuw'),
    path('organisaties/<int:pk>/', views.organisatie_wijzig, name='organisatie_wijzig'),
]
