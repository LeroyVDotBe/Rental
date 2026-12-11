from django.urls import path

from . import views

app_name = 'instellingen'

urlpatterns = [
    path('', views.pagina, name='pagina'),
    path('export/<str:soort>.csv', views.export, name='export'),
    path('backup/', views.backup, name='backup'),
    path('opslag/opkuisen/', views.opslag_opkuisen, name='opslag_opkuisen'),
    path('organisatie/<int:pk>/actief/', views.organisatie_actief, name='organisatie_actief'),
]
