"""Formularios de autenticación y gestión de usuarios."""

from typing import Any
from django import forms
from django.contrib.auth.forms import AuthenticationForm, PasswordChangeForm
from django.utils.translation import gettext_lazy as _

from usuarios.models import Usuario

AUTH_INPUT_CLASSES = (
    "w-full px-4 py-2.5 rounded-lg border border-slate-300 dark:border-slate-700 "
    "bg-white dark:bg-slate-800 text-slate-900 dark:text-slate-100 "
    "focus:ring-2 focus:ring-cyan-500 focus:outline-none transition-all placeholder:text-slate-400"
)


class LoginForm(AuthenticationForm):
    """Formulario de inicio de sesión con correo electrónico y contraseña."""

    username = forms.EmailField(
        label=_("Correo Electrónico"),
        widget=forms.EmailInput(
            attrs={
                "class": AUTH_INPUT_CLASSES,
                "placeholder": "ejemplo@familia.com",
                "autocomplete": "email",
                "autofocus": True,
            }
        ),
    )
    password = forms.CharField(
        label=_("Contraseña"),
        strip=False,
        widget=forms.PasswordInput(
            attrs={
                "class": AUTH_INPUT_CLASSES,
                "placeholder": "••••••••",
                "autocomplete": "current-password",
            }
        ),
    )

    error_messages = {
        "invalid_login": _(
            "Por favor, introduce un correo electrónico y una contraseña correctos."
        ),
        "inactive": _("Esta cuenta está inactiva. Contacta con el administrador."),
    }


class PerfilForm(forms.ModelForm):
    """Formulario para que cada miembro edite su nombre y apellidos."""

    class Meta:
        model = Usuario
        fields = ["first_name", "last_name"]
        widgets = {
            "first_name": forms.TextInput(
                attrs={"class": AUTH_INPUT_CLASSES, "placeholder": "Tu nombre", "autocomplete": "given-name"}
            ),
            "last_name": forms.TextInput(
                attrs={"class": AUTH_INPUT_CLASSES, "placeholder": "Tus apellidos", "autocomplete": "family-name"}
            ),
        }


class CustomPasswordChangeForm(PasswordChangeForm):
    """Formulario estilizado para cambio de contraseña del usuario autenticado."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["old_password"].widget.attrs.update({
            "class": AUTH_INPUT_CLASSES,
            "placeholder": "Contraseña actual",
            "autocomplete": "current-password",
        })
        self.fields["new_password1"].widget.attrs.update({
            "class": AUTH_INPUT_CLASSES,
            "placeholder": "Nueva contraseña",
            "autocomplete": "new-password",
        })
        self.fields["new_password2"].widget.attrs.update({
            "class": AUTH_INPUT_CLASSES,
            "placeholder": "Repite la nueva contraseña",
            "autocomplete": "new-password",
        })
