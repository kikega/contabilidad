"""Rutas de URLs para autenticación y perfil de usuarios."""

from django.urls import path
from usuarios.views import (
    CustomLoginView,
    CustomLogoutView,
    CustomPasswordChangeView,
    PerfilUpdateView,
)

app_name = "usuarios"

urlpatterns = [
    path("login/", CustomLoginView.as_view(), name="login"),
    path("logout/", CustomLogoutView.as_view(), name="logout"),
    path("perfil/", PerfilUpdateView.as_view(), name="perfil"),
    path("perfil/password/", CustomPasswordChangeView.as_view(), name="password_change"),
]
