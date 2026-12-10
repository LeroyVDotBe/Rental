from django.urls import path

from . import views

app_name = 'offertes'

urlpatterns = [
    path('', views.OfferteLijst.as_view(), name='lijst'),
    path('nieuw/', views.offerte_form, name='nieuw'),
    path('<int:pk>/', views.offerte_detail, name='detail'),
    path('<int:pk>/wijzig/', views.offerte_form, name='wijzig'),
    path('<int:pk>/pdf/', views.offerte_pdf, name='pdf'),
    path('<int:pk>/status/', views.offerte_status, name='status'),
    path('<int:pk>/dupliceer/', views.offerte_dupliceer, name='dupliceer'),
    path('<int:pk>/omzetten/', views.offerte_omzetten, name='omzetten'),
    path('<int:pk>/verwijder/', views.OfferteVerwijder.as_view(), name='verwijder'),
]
