"""Vistas para el módulo de Gestión y Negociación de Seguros."""

from decimal import Decimal
from typing import Any, Dict
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from contabilidad.utils import respuesta_csv
from seguros.forms import HistorialRenovacionSeguroForm, PagoSeguroGastoForm, SeguroForm
from seguros.models import HistorialRenovacionSeguro, Seguro
from seguros.services import SeguroService


def _filtrar_seguros_queryset(request: HttpRequest) -> Any:
    qs = Seguro.objects.select_related("elemento", "usuario").all()
    ramo = request.GET.get("ramo", "").strip()
    activo = request.GET.get("activo", "").strip()
    q = request.GET.get("q", "").strip()
    if ramo:
        qs = qs.filter(ramo=ramo)
    if activo in ("1", "true", "True"):
        qs = qs.filter(activo=True)
    elif activo in ("0", "false", "False"):
        qs = qs.filter(activo=False)
    if q:
        qs = qs.filter(
            Q(compania__icontains=q)
            | Q(bien_asegurado__icontains=q)
            | Q(numero_poliza__icontains=q)
            | Q(gestor_nombre__icontains=q)
            | Q(notas_negociacion__icontains=q)
        )
    return qs.order_by("fecha_vencimiento")


class SeguroListView(LoginRequiredMixin, ListView):
    """Listado general de seguros con cálculo agregado, filtros e indicadores de vencimiento."""

    model = Seguro
    template_name = "seguros/seguro_list.html"
    context_object_name = "seguros"

    def get_queryset(self) -> Any:
        return _filtrar_seguros_queryset(self.request)

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        kpis = SeguroService.get_kpis_seguros(self.object_list)

        context.update({
            **kpis,
            "ramos": Seguro.Ramo.choices,
            "ramo_actual": self.request.GET.get("ramo", "").strip(),
            "activo_actual": self.request.GET.get("activo", "").strip(),
            "q_actual": self.request.GET.get("q", "").strip(),
            "querystring": self.request.GET.urlencode(),
        })
        return context


class SeguroExportarCsvView(LoginRequiredMixin, View):
    """Exporta a CSV el listado de seguros aplicando los filtros activos."""

    def get(self, request: HttpRequest) -> HttpResponse:
        seguros = _filtrar_seguros_queryset(request)
        encabezados = [
            "Ramo",
            "Bien Asegurado",
            "Compañía",
            "Nº Póliza",
            "Periodicidad",
            "Prima Actual (€)",
            "Coste Anualizado (€)",
            "Vencimiento",
            "Estado",
            "Mediador",
            "Teléfono Mediador",
        ]
        filas = [
            [
                s.get_ramo_display(),
                s.bien_asegurado,
                s.compania,
                s.numero_poliza,
                s.get_periodicidad_display(),
                f"{s.prima_actual:.2f}",
                f"{s.prima_anualizada:.2f}",
                s.fecha_vencimiento.strftime("%d/%m/%Y"),
                "Activa" if s.activo else "Inactiva",
                s.gestor_nombre,
                s.gestor_telefono,
            ]
            for s in seguros
        ]
        return respuesta_csv("seguros_familiares.csv", encabezados, filas)


class SeguroDocumentoView(LoginRequiredMixin, View):
    """Sirve el PDF de la póliza únicamente a usuarios autenticados."""

    def get(self, request: HttpRequest, pk: int) -> FileResponse:
        seguro = get_object_or_404(Seguro, pk=pk)
        fichero = seguro.documento_poliza
        if not fichero:
            raise Http404("Esta póliza no tiene documento adjunto.")
        try:
            handle = fichero.open("rb")
        except FileNotFoundError as exc:
            raise Http404("El documento no se encuentra en el servidor.") from exc
        response = FileResponse(
            handle,
            content_type="application/pdf",
            filename=fichero.name.rsplit("/", 1)[-1],
            as_attachment=request.GET.get("descargar") == "1",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class SeguroDetailView(LoginRequiredMixin, DetailView):
    """Vista detallada de una póliza con historial, pagos contables reales y panel de negociación."""

    model = Seguro
    template_name = "seguros/seguro_detail.html"
    context_object_name = "seguro"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        seguro = self.object

        hoy = timezone.localdate()
        fecha_def = seguro.fecha_vencimiento if seguro.fecha_vencimiento and seguro.fecha_vencimiento.year == hoy.year else hoy

        resumen_anual = SeguroService.get_resumen_gastos_anuales(seguro)
        historial_list = list(seguro.historial.all().order_by("-ejercicio_anio"))

        gastos_por_anio = {item["anio"]: float(item["total"]) for item in resumen_anual}
        hist_por_anio = {h.ejercicio_anio: float(h.prima_pagada) for h in historial_list}
        anios_chart = sorted(set(gastos_por_anio) | set(hist_por_anio))
        evolucion_primas_chart = {
            "labels": [str(a) for a in anios_chart],
            "gastos_reales": [gastos_por_anio.get(a) for a in anios_chart],
            "primas_historial": [hist_por_anio.get(a) for a in anios_chart],
        }

        context.update({
            "gastos_reales": seguro.get_gastos(),
            "resumen_anual_gastos": resumen_anual,
            "historial": historial_list,
            "evolucion_primas_chart": evolucion_primas_chart,
            "form_historial": HistorialRenovacionSeguroForm(),
            "form_pago": PagoSeguroGastoForm(initial={
                "fecha": fecha_def,
                "monto": seguro.prima_actual,
                "concepto": f"Recibo {seguro.compania} ({seguro.bien_asegurado})",
            }),
        })
        return context


class SeguroCreateView(LoginRequiredMixin, CreateView):
    """Alta de una nueva póliza de seguro."""

    model = Seguro
    form_class = SeguroForm
    template_name = "seguros/seguro_form.html"
    success_url = reverse_lazy("seguros:seguro_list")

    def form_valid(self, form: SeguroForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        response = super().form_valid(form)
        messages.success(self.request, f"Póliza '{self.object.compania} - {self.object.bien_asegurado}' registrada y vinculada a Finanzas con éxito.")
        return response


class SeguroUpdateView(LoginRequiredMixin, UpdateView):
    """Modificación de póliza existente."""

    model = Seguro
    form_class = SeguroForm
    template_name = "seguros/seguro_form.html"
    success_url = reverse_lazy("seguros:seguro_list")

    def form_valid(self, form: SeguroForm) -> HttpResponse:
        response = super().form_valid(form)
        messages.success(self.request, "Póliza actualizada.")
        return response


class SeguroDeleteView(LoginRequiredMixin, DeleteView):
    """Baja o eliminación de póliza."""

    model = Seguro
    success_url = reverse_lazy("seguros:seguro_list")

    def form_valid(self, form: Any) -> HttpResponse:
        elem = self.object.elemento
        with transaction.atomic():
            response = super().form_valid(form)
            # Si el elemento no tiene gastos asociados, eliminarlo para no dejarlo huérfano
            if elem and not elem.gastos.exists():
                elem.delete()
        messages.info(self.request, "Póliza eliminada.")
        return response


class SeguroRegistrarPagoView(LoginRequiredMixin, View):
    """Registra un pago/recibo de seguro creando un apunte de Gasto contable en Finanzas."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        from finanzas.models import Gasto

        seguro = get_object_or_404(Seguro, pk=pk)
        elem = seguro.sync_elemento()

        form = PagoSeguroGastoForm(request.POST)
        if form.is_valid():
            fecha = form.cleaned_data["fecha"]
            monto = form.cleaned_data["monto"]
            concepto = form.cleaned_data["concepto"] or f"Recibo {seguro.compania} ({seguro.bien_asegurado})"
            notas = form.cleaned_data["notas"]

            Gasto.objects.create(
                usuario=request.user,
                elemento=elem,
                concepto=concepto,
                monto=monto,
                fecha=fecha,
                es_fijo=True,
                notas=notas,
            )
            messages.success(
                request,
                f"Pago de {monto}€ registrado correctamente en el Libro Contable ({fecha.strftime('%d/%m/%Y')}).",
            )
        else:
            messages.error(request, "Error al registrar el pago del seguro. Revisa los datos introducidos.")

        return redirect("seguros:seguro_detail", pk=pk)


class HistorialRenovacionCreateView(LoginRequiredMixin, View):
    """Añadir registro histórico de prima a un seguro."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        seguro = get_object_or_404(Seguro, pk=pk)
        form = HistorialRenovacionSeguroForm(request.POST)
        if form.is_valid():
            historial = form.save(commit=False)
            historial.seguro = seguro
            if HistorialRenovacionSeguro.objects.filter(
                seguro=seguro, ejercicio_anio=historial.ejercicio_anio
            ).exists():
                messages.error(
                    request,
                    f"Ya existe un registro histórico para el ejercicio {historial.ejercicio_anio}.",
                )
            else:
                try:
                    historial.save()
                except IntegrityError:
                    messages.error(
                        request,
                        f"Ya existe un registro histórico para el ejercicio {historial.ejercicio_anio}.",
                    )
                else:
                    messages.success(request, "Histórico de renovación añadido.")
        else:
            messages.error(request, "Datos de histórico no válidos.")
        return redirect("seguros:seguro_detail", pk=pk)
