"""Modelos de datos para la gestión de recibos y actas de la comunidad de propietarios.

Este módulo es independiente del libro contable de Finanzas: su objetivo es llevar
el control documental de los recibos emitidos por la comunidad (cuotas y derramas)
y de las juntas celebradas, con sus justificantes y actas en PDF.
"""

from decimal import Decimal
from pathlib import Path
from typing import Optional

from django.conf import settings
from django.core.validators import FileExtensionValidator
from django.db import models
from django.utils import timezone
from django.utils.text import get_valid_filename
from django.utils.translation import gettext_lazy as _

from comunidad.validators import validar_importe_no_cero, validar_pdf


def ruta_justificante(instance: "ReciboComunidad", filename: str) -> str:
    """Ruta de almacenamiento de justificantes: comunidad/recibos/<año>/<nombre>.pdf"""
    anio = instance.ejercicio or timezone.localdate().year
    nombre = get_valid_filename(Path(filename).name) or "justificante.pdf"
    return f"comunidad/recibos/{anio}/{nombre}"


def ruta_acta(instance: "ActaComunidad", filename: str) -> str:
    """Ruta de almacenamiento de actas: comunidad/actas/<año>/<nombre>.pdf"""
    anio = instance.fecha_reunion.year if instance.fecha_reunion else timezone.localdate().year
    nombre = get_valid_filename(Path(filename).name) or "acta.pdf"
    return f"comunidad/actas/{anio}/{nombre}"


class ReciboComunidad(models.Model):
    """Recibo emitido por la comunidad de propietarios (cuota periódica o derrama)."""

    class Tipo(models.TextChoices):
        CUOTA = "CUOTA", _("Cuota trimestral")
        DERRAMA = "DERRAMA", _("Derrama")
        OTROS = "OTROS", _("Regularización / Otros")

    class Trimestre(models.IntegerChoices):
        T1 = 1, _("1er trimestre (ene-mar)")
        T2 = 2, _("2º trimestre (abr-jun)")
        T3 = 3, _("3er trimestre (jul-sep)")
        T4 = 4, _("4º trimestre (oct-dic)")

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recibos_comunidad",
        verbose_name=_("registrado por"),
    )
    tipo = models.CharField(
        _("tipo de recibo"),
        max_length=10,
        choices=Tipo.choices,
        default=Tipo.CUOTA,
        db_index=True,
    )
    concepto = models.CharField(
        _("concepto"),
        max_length=255,
        help_text=_("Ej: Cuota ordinaria 1T, Derrama reparación fachada, Derrama ascensor (plazo 2/6)..."),
    )
    ejercicio = models.PositiveIntegerField(
        _("ejercicio (año)"),
        db_index=True,
        help_text=_("Año al que corresponde el recibo."),
    )
    trimestre = models.PositiveSmallIntegerField(
        _("trimestre"),
        choices=Trimestre.choices,
        null=True,
        blank=True,
        help_text=_("Solo para cuotas trimestrales."),
    )
    importe = models.DecimalField(
        _("importe (€)"),
        max_digits=10,
        decimal_places=2,
        validators=[validar_importe_no_cero],
    )
    fecha_emision = models.DateField(
        _("fecha de emisión / cargo previsto"),
        null=True,
        blank=True,
    )
    fecha_pago = models.DateField(
        _("fecha de pago"),
        null=True,
        blank=True,
        db_index=True,
        help_text=_("Déjalo vacío si el recibo está pendiente de pago."),
    )
    justificante = models.FileField(
        _("justificante de pago (PDF)"),
        upload_to=ruta_justificante,
        blank=True,
        validators=[FileExtensionValidator(["pdf"]), validar_pdf],
    )
    gasto_vinculado = models.OneToOneField(
        "finanzas.Gasto",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="recibo_comunidad",
        verbose_name=_("gasto contabilizado en Finanzas"),
    )
    observaciones = models.TextField(_("observaciones"), blank=True)
    creado_en = models.DateTimeField(_("creado en"), auto_now_add=True)
    actualizado_en = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("recibo de comunidad")
        verbose_name_plural = _("recibos de comunidad")
        ordering = ["-ejercicio", "-trimestre", "-fecha_emision", "-id"]
        indexes = [
            models.Index(fields=["ejercicio", "tipo"]),
        ]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()} - {self.concepto} ({self.importe}€)"

    @property
    def pagado(self) -> bool:
        """Un recibo se considera pagado cuando tiene fecha de pago registrada."""
        return self.fecha_pago is not None

    @property
    def periodo_display(self) -> str:
        """Texto corto del periodo: '1T 2026' para cuotas o '2026' para derramas."""
        if self.trimestre:
            return f"{self.trimestre}T {self.ejercicio}"
        return str(self.ejercicio)

    @property
    def nombre_justificante(self) -> Optional[str]:
        return Path(self.justificante.name).name if self.justificante else None


class ActaComunidad(models.Model):
    """Junta o reunión de la comunidad de propietarios con su acta asociada."""

    class Tipo(models.TextChoices):
        ORDINARIA = "ORDINARIA", _("Junta ordinaria")
        EXTRAORDINARIA = "EXTRAORDINARIA", _("Junta extraordinaria")

    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="actas_comunidad",
        verbose_name=_("registrado por"),
    )
    fecha_reunion = models.DateField(_("fecha de la reunión"), db_index=True)
    tipo = models.CharField(
        _("tipo de junta"),
        max_length=15,
        choices=Tipo.choices,
        default=Tipo.ORDINARIA,
    )
    titulo = models.CharField(
        _("título / orden del día"),
        max_length=255,
        help_text=_("Ej: Aprobación de cuentas y presupuesto 2027, Reparación de cubierta..."),
    )
    documento = models.FileField(
        _("acta (PDF)"),
        upload_to=ruta_acta,
        blank=True,
        validators=[FileExtensionValidator(["pdf"]), validar_pdf],
    )
    observaciones = models.TextField(
        _("observaciones"),
        blank=True,
        help_text=_("Acuerdos relevantes, votaciones, temas pendientes..."),
    )
    creado_en = models.DateTimeField(_("creado en"), auto_now_add=True)
    actualizado_en = models.DateTimeField(_("actualizado en"), auto_now=True)

    class Meta:
        verbose_name = _("acta de comunidad")
        verbose_name_plural = _("actas de comunidad")
        ordering = ["-fecha_reunion", "-id"]

    def __str__(self) -> str:
        return f"{self.get_tipo_display()} {self.fecha_reunion:%d/%m/%Y} - {self.titulo}"

    @property
    def es_futura(self) -> bool:
        """Indica si la reunión está programada para hoy o una fecha posterior."""
        return self.fecha_reunion >= timezone.localdate()

    @property
    def nombre_documento(self) -> Optional[str]:
        return Path(self.documento.name).name if self.documento else None
