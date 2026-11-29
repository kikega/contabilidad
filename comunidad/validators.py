"""Validadores para el módulo de Comunidad de Propietarios."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

TAMANO_MAXIMO_PDF = 10 * 1024 * 1024  # 10 MB


def validar_importe_no_cero(valor: Decimal) -> None:
    """Permite importes positivos y regularizaciones negativas, pero no 0,00 €."""
    if valor == Decimal("0.00"):
        raise ValidationError(_("El importe no puede ser cero."))


def validar_pdf(fichero) -> None:
    """Comprueba que el fichero sea un PDF real (cabecera %PDF) y no supere el tamaño máximo."""
    if fichero.size and fichero.size > TAMANO_MAXIMO_PDF:
        raise ValidationError(_("El fichero supera el tamaño máximo permitido (10 MB)."))

    # Solo se inspeccionan ficheros recién subidos; los ya almacenados se dan por válidos.
    if not hasattr(fichero, "content_type") and getattr(fichero, "_committed", True):
        return

    posicion = fichero.tell() if hasattr(fichero, "tell") else 0
    fichero.seek(0)
    cabecera = fichero.read(5)
    fichero.seek(posicion)
    if cabecera != b"%PDF-":
        raise ValidationError(_("El fichero no es un PDF válido."))
