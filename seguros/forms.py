"""Formularios para la gestión y negociación de pólizas de seguro."""

from decimal import Decimal
from typing import Any
from django import forms
from django.utils.translation import gettext_lazy as _

from comunidad.forms import FILE_CLASSES
from finanzas.forms import CHECKBOX_CLASSES, INPUT_CLASSES, SELECT_CLASSES, DATEPICKER_CLASSES, DATE_INPUT_FORMATS
from seguros.models import HistorialRenovacionSeguro, Seguro


class SeguroForm(forms.ModelForm):
    """Formulario para creación y edición de pólizas familiares."""

    class Meta:
        model = Seguro
        fields = [
            "ramo",
            "compania",
            "numero_poliza",
            "bien_asegurado",
            "gestor_nombre",
            "gestor_telefono",
            "gestor_email",
            "fecha_inicio",
            "fecha_vencimiento",
            "periodicidad",
            "prima_actual",
            "prima_anterior",
            "activo",
            "documento_poliza",
            "notas_negociacion",
        ]
        widgets = {
            "ramo": forms.Select(attrs={"class": SELECT_CLASSES}),
            "compania": forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Ej: Mapfre, Allianz, Axa..."}),
            "numero_poliza": forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Nº de Póliza"}),
            "bien_asegurado": forms.TextInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "Ej: Vivienda Principal, Coche Familiar..."}
            ),
            "gestor_nombre": forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Nombre del gestor/mediador"}),
            "gestor_telefono": forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Teléfono de contacto"}),
            "gestor_email": forms.EmailInput(attrs={"class": INPUT_CLASSES, "placeholder": "correo@agencia.com"}),
            "fecha_inicio": forms.DateInput(
                format="%d/%m/%Y",
                attrs={"class": DATEPICKER_CLASSES, "placeholder": "dd/mm/aaaa", "autocomplete": "off"},
            ),
            "fecha_vencimiento": forms.DateInput(
                format="%d/%m/%Y",
                attrs={"class": DATEPICKER_CLASSES, "placeholder": "dd/mm/aaaa", "autocomplete": "off"},
            ),
            "periodicidad": forms.Select(attrs={"class": SELECT_CLASSES}),
            "prima_actual": forms.NumberInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "0.00", "step": "0.01", "min": "0.01"}
            ),
            "prima_anterior": forms.NumberInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "0.00", "step": "0.01", "min": "0.00"}
            ),
            "activo": forms.CheckboxInput(attrs={"class": CHECKBOX_CLASSES}),
            "documento_poliza": forms.ClearableFileInput(
                attrs={"class": FILE_CLASSES, "accept": "application/pdf,.pdf"}
            ),
            "notas_negociacion": forms.Textarea(
                attrs={
                    "class": INPUT_CLASSES,
                    "rows": 4,
                    "placeholder": "Condiciones acordadas, coberturas, histórico de ofertas y estrategia...",
                }
            ),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if "fecha_inicio" in self.fields:
            self.fields["fecha_inicio"].input_formats = DATE_INPUT_FORMATS
        if "fecha_vencimiento" in self.fields:
            self.fields["fecha_vencimiento"].input_formats = DATE_INPUT_FORMATS


class HistorialRenovacionSeguroForm(forms.ModelForm):
    """Formulario para registrar renovaciones anuales pasadas."""

    class Meta:
        model = HistorialRenovacionSeguro
        fields = ["ejercicio_anio", "prima_pagada", "fecha_renovacion", "notas"]
        widgets = {
            "ejercicio_anio": forms.NumberInput(attrs={"class": INPUT_CLASSES, "placeholder": "Año (ej: 2025)"}),
            "prima_pagada": forms.NumberInput(attrs={"class": INPUT_CLASSES, "placeholder": "0.00", "step": "0.01"}),
            "fecha_renovacion": forms.DateInput(
                format="%d/%m/%Y",
                attrs={"class": DATEPICKER_CLASSES, "placeholder": "dd/mm/aaaa", "autocomplete": "off"},
            ),
            "notas": forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Observaciones de la renovación"}),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        if "fecha_renovacion" in self.fields:
            self.fields["fecha_renovacion"].input_formats = DATE_INPUT_FORMATS


class PagoSeguroGastoForm(forms.Form):
    """Formulario para registrar un pago/recibo de seguro directamente como apunte de Gasto contable."""

    fecha = forms.DateField(
        label=_("Fecha de cobro / pago"),
        input_formats=DATE_INPUT_FORMATS,
        widget=forms.DateInput(
            format="%d/%m/%Y",
            attrs={"class": DATEPICKER_CLASSES, "placeholder": "dd/mm/aaaa", "autocomplete": "off"},
        ),
    )
    monto = forms.DecimalField(
        label=_("Importe (€)"),
        max_digits=10,
        decimal_places=2,
        min_value=Decimal("0.01"),
        widget=forms.NumberInput(attrs={"class": INPUT_CLASSES, "placeholder": "0.00", "step": "0.01", "min": "0.01"}),
    )
    concepto = forms.CharField(
        label=_("Concepto del recibo"),
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Ej: Recibo Anual Mapfre / Cuota Semestral"}),
    )
    notas = forms.CharField(
        label=_("Notas adicionales"),
        required=False,
        widget=forms.TextInput(attrs={"class": INPUT_CLASSES, "placeholder": "Observaciones (opcional)"}),
    )

