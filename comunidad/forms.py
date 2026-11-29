"""Formularios para la gestión de recibos y actas de la comunidad de propietarios."""

from typing import Any

from django import forms
from django.utils import timezone

from comunidad.models import ActaComunidad, ReciboComunidad
from finanzas.forms import DATE_INPUT_FORMATS, DATEPICKER_CLASSES, INPUT_CLASSES, SELECT_CLASSES

FILE_CLASSES = (
    "block w-full text-xs text-slate-600 dark:text-slate-300 "
    "file:mr-3 file:py-2 file:px-4 file:rounded-lg file:border-0 file:text-xs file:font-semibold "
    "file:bg-cyan-50 file:text-cyan-700 dark:file:bg-cyan-950/60 dark:file:text-cyan-300 "
    "hover:file:bg-cyan-100 file:cursor-pointer cursor-pointer"
)


def _date_widget() -> forms.DateInput:
    return forms.DateInput(
        format="%d/%m/%Y",
        attrs={"class": DATEPICKER_CLASSES, "placeholder": "dd/mm/aaaa", "autocomplete": "off"},
    )


def _pdf_widget() -> forms.ClearableFileInput:
    return forms.ClearableFileInput(attrs={"class": FILE_CLASSES, "accept": "application/pdf,.pdf"})


class ReciboComunidadForm(forms.ModelForm):
    """Alta y edición de recibos de comunidad (cuotas trimestrales y derramas)."""

    class Meta:
        model = ReciboComunidad
        fields = [
            "tipo",
            "concepto",
            "ejercicio",
            "trimestre",
            "importe",
            "fecha_emision",
            "fecha_pago",
            "justificante",
            "observaciones",
        ]
        widgets = {
            "tipo": forms.Select(attrs={"class": SELECT_CLASSES}),
            "concepto": forms.TextInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "Ej: Cuota ordinaria, Derrama fachada (plazo 1/4)..."}
            ),
            "ejercicio": forms.NumberInput(attrs={"class": INPUT_CLASSES, "min": "1990", "max": "2100"}),
            "trimestre": forms.Select(attrs={"class": SELECT_CLASSES}),
            "importe": forms.NumberInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "0.00", "step": "0.01"}
            ),
            "fecha_emision": _date_widget(),
            "fecha_pago": _date_widget(),
            "justificante": _pdf_widget(),
            "observaciones": forms.Textarea(
                attrs={"class": INPUT_CLASSES, "rows": 3, "placeholder": "Observaciones (opcional)"}
            ),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for campo in ("fecha_emision", "fecha_pago"):
            self.fields[campo].input_formats = DATE_INPUT_FORMATS
        if not self.instance.pk and not self.initial.get("ejercicio"):
            self.initial["ejercicio"] = timezone.localdate().year

    def clean(self) -> dict:
        cleaned = super().clean()
        tipo = cleaned.get("tipo")
        trimestre = cleaned.get("trimestre")
        if tipo == ReciboComunidad.Tipo.CUOTA and not trimestre:
            self.add_error("trimestre", "Indica el trimestre al que corresponde la cuota.")
        if tipo != ReciboComunidad.Tipo.CUOTA:
            # Las derramas y regularizaciones no van ligadas a un trimestre obligatorio
            cleaned["trimestre"] = None
        return cleaned


class ActaComunidadForm(forms.ModelForm):
    """Alta y edición de juntas de la comunidad y su acta en PDF."""

    class Meta:
        model = ActaComunidad
        fields = ["fecha_reunion", "tipo", "titulo", "documento", "observaciones"]
        widgets = {
            "fecha_reunion": _date_widget(),
            "tipo": forms.Select(attrs={"class": SELECT_CLASSES}),
            "titulo": forms.TextInput(
                attrs={"class": INPUT_CLASSES, "placeholder": "Ej: Aprobación de cuentas y presupuesto anual"}
            ),
            "documento": _pdf_widget(),
            "observaciones": forms.Textarea(
                attrs={
                    "class": INPUT_CLASSES,
                    "rows": 4,
                    "placeholder": "Acuerdos relevantes, votaciones, temas pendientes...",
                }
            ),
        }

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.fields["fecha_reunion"].input_formats = DATE_INPUT_FORMATS
