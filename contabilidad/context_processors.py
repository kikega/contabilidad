"""Context processors globales del proyecto contabilidad."""

from typing import Any, Dict

from django.http import HttpRequest

from contabilidad.alertas import AlertasService


def alertas_globales(request: HttpRequest) -> Dict[str, Any]:
    """Expone el resumen de alertas en todas las vistas autenticadas."""
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated:
        return {"alertas_globales": AlertasService.obtener_alertas()}
    return {"alertas_globales": {"items": [], "total": 0, "urgentes": 0}}
