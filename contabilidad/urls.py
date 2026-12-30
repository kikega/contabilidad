"""Configuración global de enrutamiento de URLs para el proyecto contabilidad."""

from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("usuarios/", include("usuarios.urls")),
    path("seguros/", include("seguros.urls")),
    path("comunidad/", include("comunidad.urls")),
    path("", include("finanzas.urls")),
]

if settings.DEBUG:
    # Los archivos privados en MEDIA_ROOT se sirven exclusivamente mediante vistas protegidas con login.
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
