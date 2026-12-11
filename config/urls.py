from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path, re_path
from django.views.static import serve

from accounts.views import admin_login
from core import views as core_views
from inventaris import views as inventaris_views
from offertes import online as offerte_online
from planning import agenda

admin.site.site_header = 'S&L Rental Manager – beheer'
admin.site.site_title = 'S&L Rental Manager'
admin.site.login = admin_login  # geen aparte admin-aanmelding naast de tweestapsverificatie

urlpatterns = [
    path('instellingen/', include('instellingen.urls')),
    path('', core_views.start, name='dashboard'),
    path('zoeken/', core_views.zoeken, name='zoeken'),
    path('scan/', inventaris_views.scan, name='scan_zoek'),
    path('scan/<str:code>/', inventaris_views.scan, name='scan'),
    path('', include('accounts.urls')),
    path('inventaris/', include('inventaris.urls')),
    path('klanten/', include('klanten.urls')),
    path('personeel/', include('personeel.urls')),
    path('planning/', include('planning.urls')),
    path('offertes/', include('offertes.urls')),
    path('magazijn/', include('magazijn.urls')),
    path('django-admin/', admin.site.urls),
    path('gezond/', core_views.gezond, name='gezond'),
    path('agenda/<str:token>.ics', agenda.agenda_feed, name='agenda_feed'),
    path('offerte/<str:token>/', offerte_online.offerte_online, name='offerte_online'),
    path('offerte/<str:token>/pdf/', offerte_online.offerte_online_pdf, name='offerte_online_pdf'),
]
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
elif settings.SERVEER_MEDIA:
    urlpatterns += [re_path(r'^media/(?P<path>.*)$', serve, {'document_root': settings.MEDIA_ROOT})]

handler403 = 'core.views_fouten.geen_toegang'
