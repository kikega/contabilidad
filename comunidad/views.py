"""Vistas del módulo de Comunidad de Propietarios (recibos y actas)."""

from typing import Any, Dict

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import QuerySet
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse_lazy
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from comunidad.forms import ActaComunidadForm, ReciboComunidadForm
from comunidad.models import ActaComunidad, ReciboComunidad
from comunidad.services import ComunidadService


def _parse_int(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Recibos
# ---------------------------------------------------------------------------


class ReciboListView(LoginRequiredMixin, ListView):
    """Listado de recibos filtrable por ejercicio, tipo y estado de pago."""

    model = ReciboComunidad
    template_name = "comunidad/recibo_list.html"
    context_object_name = "recibos"

    def get_queryset(self) -> QuerySet[ReciboComunidad]:
        qs = ReciboComunidad.objects.all()
        params = self.request.GET
        ejercicio = params.get("ejercicio", "")
        if ejercicio != "todos":
            qs = qs.filter(ejercicio=_parse_int(ejercicio) or self._ejercicio_por_defecto())
        if params.get("tipo") in ReciboComunidad.Tipo.values:
            qs = qs.filter(tipo=params["tipo"])
        estado = params.get("estado")
        if estado == "pagado":
            qs = qs.filter(fecha_pago__isnull=False)
        elif estado == "pendiente":
            qs = qs.filter(fecha_pago__isnull=True)
        return qs

    @staticmethod
    def _ejercicio_por_defecto() -> int:
        return ComunidadService.get_ejercicios_disponibles()[0]

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        ejercicio = self.request.GET.get("ejercicio", "")
        if ejercicio != "todos":
            ejercicio = str(_parse_int(ejercicio) or self._ejercicio_por_defecto())
        context.update(
            {
                **ComunidadService.get_kpis_recibos(self.object_list),
                **ComunidadService.get_kpis_actas(),
                "ejercicios": ComunidadService.get_ejercicios_disponibles(),
                "ejercicio_actual": ejercicio,
                "tipo_actual": self.request.GET.get("tipo", ""),
                "estado_actual": self.request.GET.get("estado", ""),
                "tipos": ReciboComunidad.Tipo.choices,
                "seccion": "recibos",
            }
        )
        return context


class ReciboCreateView(LoginRequiredMixin, CreateView):
    model = ReciboComunidad
    form_class = ReciboComunidadForm
    template_name = "comunidad/recibo_form.html"
    success_url = reverse_lazy("comunidad:recibo_list")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        if self.request.GET.get("tipo") in ReciboComunidad.Tipo.values:
            initial["tipo"] = self.request.GET["tipo"]
        return initial

    def form_valid(self, form: ReciboComunidadForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Recibo registrado correctamente.")
        return super().form_valid(form)


class ReciboUpdateView(LoginRequiredMixin, UpdateView):
    model = ReciboComunidad
    form_class = ReciboComunidadForm
    template_name = "comunidad/recibo_form.html"
    success_url = reverse_lazy("comunidad:recibo_list")

    def form_valid(self, form: ReciboComunidadForm) -> HttpResponse:
        messages.success(self.request, "Recibo actualizado.")
        return super().form_valid(form)


class ReciboDeleteView(LoginRequiredMixin, DeleteView):
    model = ReciboComunidad
    template_name = "comunidad/confirm_delete.html"
    success_url = reverse_lazy("comunidad:recibo_list")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Recibo eliminado.")
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# Actas
# ---------------------------------------------------------------------------


class ActaListView(LoginRequiredMixin, ListView):
    """Listado de juntas y actas, filtrable por año."""

    model = ActaComunidad
    template_name = "comunidad/acta_list.html"
    context_object_name = "actas"

    def get_queryset(self) -> QuerySet[ActaComunidad]:
        qs = ActaComunidad.objects.all()
        anio = _parse_int(self.request.GET.get("ejercicio"))
        if anio:
            qs = qs.filter(fecha_reunion__year=anio)
        return qs

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context.update(
            {
                **ComunidadService.get_kpis_actas(),
                "ejercicios": ComunidadService.get_ejercicios_disponibles(),
                "ejercicio_actual": self.request.GET.get("ejercicio", ""),
                "seccion": "actas",
            }
        )
        return context


class ActaCreateView(LoginRequiredMixin, CreateView):
    model = ActaComunidad
    form_class = ActaComunidadForm
    template_name = "comunidad/acta_form.html"
    success_url = reverse_lazy("comunidad:acta_list")

    def form_valid(self, form: ActaComunidadForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Junta registrada correctamente.")
        return super().form_valid(form)


class ActaUpdateView(LoginRequiredMixin, UpdateView):
    model = ActaComunidad
    form_class = ActaComunidadForm
    template_name = "comunidad/acta_form.html"
    success_url = reverse_lazy("comunidad:acta_list")

    def form_valid(self, form: ActaComunidadForm) -> HttpResponse:
        messages.success(self.request, "Junta actualizada.")
        return super().form_valid(form)


class ActaDeleteView(LoginRequiredMixin, DeleteView):
    model = ActaComunidad
    template_name = "comunidad/confirm_delete.html"
    success_url = reverse_lazy("comunidad:acta_list")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Junta eliminada.")
        return super().form_valid(form)


# ---------------------------------------------------------------------------
# Descarga protegida de PDFs
# ---------------------------------------------------------------------------


class _PdfProtegidoView(LoginRequiredMixin, View):
    """Sirve el PDF solo a usuarios autenticados (se muestra en el navegador, no se fuerza descarga)."""

    model: type
    campo: str

    def get(self, request: HttpRequest, pk: int) -> FileResponse:
        obj = get_object_or_404(self.model, pk=pk)
        fichero = getattr(obj, self.campo)
        if not fichero:
            raise Http404("El registro no tiene documento adjunto.")
        try:
            handle = fichero.open("rb")
        except FileNotFoundError as exc:
            raise Http404("El documento no se encuentra en el servidor.") from exc
        return FileResponse(
            handle,
            content_type="application/pdf",
            filename=fichero.name.rsplit("/", 1)[-1],
            as_attachment=request.GET.get("descargar") == "1",
        )


class ReciboJustificanteView(_PdfProtegidoView):
    model = ReciboComunidad
    campo = "justificante"


class ActaDocumentoView(_PdfProtegidoView):
    model = ActaComunidad
    campo = "documento"
