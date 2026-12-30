"""Vistas del módulo de Comunidad de Propietarios (recibos y actas)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, Optional

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.db.models import Q, QuerySet
from django.http import FileResponse, Http404, HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, ListView, UpdateView

from comunidad.forms import ActaComunidadForm, ReciboComunidadForm
from comunidad.models import ActaComunidad, ReciboComunidad
from comunidad.services import ComunidadService
from comunidad.validators import validar_pdf
from contabilidad.utils import next_url_valida, respuesta_csv
from finanzas.forms import DATE_INPUT_FORMATS


def _parse_int(valor: Any) -> int | None:
    try:
        return int(valor)
    except (TypeError, ValueError):
        return None


def _parse_fecha(valor: str) -> Optional[date]:
    limpio = (valor or "").strip()
    if not limpio:
        return None
    for fmt in DATE_INPUT_FORMATS:
        try:
            return datetime.strptime(limpio, fmt).date()
        except ValueError:
            continue
    return None


class _ComunidadNextUrlMixin:
    """Conserva filtros activos de la lista al volver tras crear, editar o borrar."""

    default_success_url: Any = reverse_lazy("comunidad:recibo_list")

    def get_next_url(self) -> Optional[str]:
        raw = self.request.GET.get("next") or self.request.POST.get("next")
        return next_url_valida(self.request, raw)

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["next_url"] = self.get_next_url()
        return context

    def get_success_url(self) -> str:
        return self.get_next_url() or str(self.default_success_url)


def _filtrar_recibos_queryset(request: HttpRequest) -> QuerySet[ReciboComunidad]:
    qs = ReciboComunidad.objects.select_related("gasto_vinculado").all()
    params = request.GET
    ejercicio = params.get("ejercicio", "")
    if ejercicio != "todos":
        qs = qs.filter(ejercicio=_parse_int(ejercicio) or ComunidadService.get_ejercicios_disponibles()[0])
    if params.get("tipo") in ReciboComunidad.Tipo.values:
        qs = qs.filter(tipo=params["tipo"])
    estado = params.get("estado")
    if estado == "pagado":
        qs = qs.filter(fecha_pago__isnull=False)
    elif estado == "pendiente":
        qs = qs.filter(fecha_pago__isnull=True)
    q = params.get("q", "").strip()
    if q:
        qs = qs.filter(Q(concepto__icontains=q) | Q(observaciones__icontains=q))
    return qs


# ---------------------------------------------------------------------------
# Recibos
# ---------------------------------------------------------------------------


class ReciboListView(LoginRequiredMixin, ListView):
    """Listado de recibos filtrable por ejercicio, tipo, estado de pago y búsqueda."""

    model = ReciboComunidad
    template_name = "comunidad/recibo_list.html"
    context_object_name = "recibos"
    paginate_by = 25

    def get_queryset(self) -> QuerySet[ReciboComunidad]:
        return _filtrar_recibos_queryset(self.request)

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        ejercicio = self.request.GET.get("ejercicio", "")
        if ejercicio != "todos":
            ejercicio = str(_parse_int(ejercicio) or ComunidadService.get_ejercicios_disponibles()[0])

        qs_params = self.request.GET.copy()
        qs_params.pop("page", None)

        context.update(
            {
                **ComunidadService.get_kpis_recibos(self.object_list),
                **ComunidadService.get_kpis_actas(),
                "ejercicios": ComunidadService.get_ejercicios_disponibles(),
                "ejercicio_actual": ejercicio,
                "tipo_actual": self.request.GET.get("tipo", ""),
                "estado_actual": self.request.GET.get("estado", ""),
                "q_actual": self.request.GET.get("q", "").strip(),
                "querystring_sin_page": qs_params.urlencode(),
                "current_url": self.request.get_full_path(),
                "hoy_str": timezone.localdate().strftime("%d/%m/%Y"),
                "tipos": ReciboComunidad.Tipo.choices,
                "seccion": "recibos",
            }
        )
        return context


class ReciboCreateView(LoginRequiredMixin, _ComunidadNextUrlMixin, CreateView):
    model = ReciboComunidad
    form_class = ReciboComunidadForm
    template_name = "comunidad/recibo_form.html"
    default_success_url = reverse_lazy("comunidad:recibo_list")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        if self.request.GET.get("tipo") in ReciboComunidad.Tipo.values:
            initial["tipo"] = self.request.GET["tipo"]
        return initial

    def form_valid(self, form: ReciboComunidadForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Recibo registrado correctamente.")
        return super().form_valid(form)


class ReciboUpdateView(LoginRequiredMixin, _ComunidadNextUrlMixin, UpdateView):
    model = ReciboComunidad
    form_class = ReciboComunidadForm
    template_name = "comunidad/recibo_form.html"
    default_success_url = reverse_lazy("comunidad:recibo_list")

    def form_valid(self, form: ReciboComunidadForm) -> HttpResponse:
        messages.success(self.request, "Recibo actualizado.")
        return super().form_valid(form)


class ReciboDeleteView(LoginRequiredMixin, _ComunidadNextUrlMixin, DeleteView):
    model = ReciboComunidad
    template_name = "comunidad/confirm_delete.html"
    default_success_url = reverse_lazy("comunidad:recibo_list")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Recibo eliminado.")
        return super().form_valid(form)


class ReciboMarcarPagadoView(LoginRequiredMixin, View):
    """Acción rápida para marcar un recibo pendiente como pagado (con PDF opcional)."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        recibo = get_object_or_404(ReciboComunidad, pk=pk)
        next_url = next_url_valida(request, request.POST.get("next")) or str(
            reverse_lazy("comunidad:recibo_list")
        )

        fecha_raw = request.POST.get("fecha_pago", "").strip()
        if fecha_raw:
            fecha_pago = _parse_fecha(fecha_raw)
            if fecha_pago is None:
                messages.error(request, "Formato de fecha no válido. Usa dd/mm/aaaa.")
                return redirect(next_url)
        else:
            fecha_pago = timezone.localdate()

        fichero = request.FILES.get("justificante")
        if fichero is not None:
            try:
                FileExtensionValidator(["pdf"])(fichero)
                validar_pdf(fichero)
            except ValidationError as exc:
                messages.error(request, " ".join(exc.messages))
                return redirect(next_url)
            recibo.justificante = fichero

        recibo.fecha_pago = fecha_pago
        recibo.save()
        messages.success(
            request,
            f"Recibo '{recibo.concepto}' marcado como pagado ({fecha_pago:%d/%m/%Y}).",
        )
        return redirect(next_url)


class ReciboContabilizarFinanzasView(LoginRequiredMixin, View):
    """Crea un apunte de Gasto en Finanzas a partir de un recibo pagado de la comunidad."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        from finanzas.models import Categoria, Elemento, Gasto

        recibo = get_object_or_404(ReciboComunidad.objects.select_related("gasto_vinculado"), pk=pk)
        next_url = next_url_valida(request, request.POST.get("next")) or str(
            reverse_lazy("comunidad:recibo_list")
        )

        if recibo.gasto_vinculado_id:
            messages.info(request, "Este recibo ya estaba contabilizado en Finanzas.")
            return redirect(next_url)
        if not recibo.pagado:
            messages.error(request, "Marca primero el recibo como pagado antes de contabilizarlo en Finanzas.")
            return redirect(next_url)
        if recibo.importe <= Decimal("0.00"):
            messages.warning(request, "Solo se contabilizan automáticamente recibos con importe positivo.")
            return redirect(next_url)

        with transaction.atomic():
            elem = (
                Elemento.objects.filter(
                    nombre__icontains="comunidad",
                    categoria__tipo=Categoria.Tipo.GASTO,
                )
                .select_related("categoria")
                .first()
            )
            if not elem:
                cat_casa, _ = Categoria.objects.get_or_create(
                    nombre="Gastos Casa",
                    tipo=Categoria.Tipo.GASTO,
                    defaults={"icono": "home", "color": "#015F78"},
                )
                elem, _ = Elemento.objects.get_or_create(
                    categoria=cat_casa,
                    nombre="Comunidad Propietarios",
                    defaults={"es_fijo": True, "icono": "building-2"},
                )

            gasto = Gasto.objects.create(
                usuario=request.user,
                elemento=elem,
                concepto=f"Comunidad ({recibo.periodo_display}): {recibo.concepto}"[:255],
                monto=recibo.importe,
                fecha=recibo.fecha_pago,
                medio_pago=elem.medio_pago or Gasto.MedioPago.DOMICILIADO,
                es_fijo=(recibo.tipo == ReciboComunidad.Tipo.CUOTA),
                notas=recibo.observaciones,
            )
            recibo.gasto_vinculado = gasto
            recibo.save(update_fields=["gasto_vinculado", "actualizado_en"])

        messages.success(
            request,
            f"Recibo contabilizado en Finanzas ({recibo.importe:.2f} € en '{elem.nombre}').",
        )
        return redirect(next_url)


class ReciboExportarCsvView(LoginRequiredMixin, View):
    """Exporta a CSV el listado de recibos de comunidad aplicando los filtros activos."""

    def get(self, request: HttpRequest) -> HttpResponse:
        recibos = _filtrar_recibos_queryset(request)
        encabezados = [
            "Ejercicio",
            "Periodo",
            "Tipo",
            "Concepto",
            "Importe (€)",
            "Fecha Emisión",
            "Fecha Pago",
            "Estado",
            "Contabilizado Finanzas",
            "Observaciones",
        ]
        filas = [
            [
                r.ejercicio,
                r.periodo_display,
                r.get_tipo_display(),
                r.concepto,
                f"{r.importe:.2f}",
                r.fecha_emision.strftime("%d/%m/%Y") if r.fecha_emision else "",
                r.fecha_pago.strftime("%d/%m/%Y") if r.fecha_pago else "",
                "Pagado" if r.pagado else "Pendiente",
                "Sí" if r.gasto_vinculado_id else "No",
                r.observaciones,
            ]
            for r in recibos
        ]
        return respuesta_csv("recibos_comunidad.csv", encabezados, filas)


# ---------------------------------------------------------------------------
# Actas
# ---------------------------------------------------------------------------


class ActaListView(LoginRequiredMixin, ListView):
    """Listado de juntas y actas, filtrable por año y búsqueda de texto."""

    model = ActaComunidad
    template_name = "comunidad/acta_list.html"
    context_object_name = "actas"
    paginate_by = 20

    def get_queryset(self) -> QuerySet[ActaComunidad]:
        qs = ActaComunidad.objects.all()
        anio = _parse_int(self.request.GET.get("ejercicio"))
        if anio:
            qs = qs.filter(fecha_reunion__year=anio)
        q = self.request.GET.get("q", "").strip()
        if q:
            qs = qs.filter(Q(titulo__icontains=q) | Q(observaciones__icontains=q))
        return qs

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        qs_params = self.request.GET.copy()
        qs_params.pop("page", None)
        context.update(
            {
                **ComunidadService.get_kpis_actas(),
                "ejercicios": ComunidadService.get_ejercicios_disponibles(),
                "ejercicio_actual": self.request.GET.get("ejercicio", ""),
                "q_actual": self.request.GET.get("q", "").strip(),
                "querystring_sin_page": qs_params.urlencode(),
                "current_url": self.request.get_full_path(),
                "seccion": "actas",
            }
        )
        return context


class ActaCreateView(LoginRequiredMixin, _ComunidadNextUrlMixin, CreateView):
    model = ActaComunidad
    form_class = ActaComunidadForm
    template_name = "comunidad/acta_form.html"
    default_success_url = reverse_lazy("comunidad:acta_list")

    def form_valid(self, form: ActaComunidadForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Junta registrada correctamente.")
        return super().form_valid(form)


class ActaUpdateView(LoginRequiredMixin, _ComunidadNextUrlMixin, UpdateView):
    model = ActaComunidad
    form_class = ActaComunidadForm
    template_name = "comunidad/acta_form.html"
    default_success_url = reverse_lazy("comunidad:acta_list")

    def form_valid(self, form: ActaComunidadForm) -> HttpResponse:
        messages.success(self.request, "Junta actualizada.")
        return super().form_valid(form)


class ActaDeleteView(LoginRequiredMixin, _ComunidadNextUrlMixin, DeleteView):
    model = ActaComunidad
    template_name = "comunidad/confirm_delete.html"
    default_success_url = reverse_lazy("comunidad:acta_list")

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
        response = FileResponse(
            handle,
            content_type="application/pdf",
            filename=fichero.name.rsplit("/", 1)[-1],
            as_attachment=request.GET.get("descargar") == "1",
        )
        response["Cache-Control"] = "private, no-store"
        response["X-Content-Type-Options"] = "nosniff"
        return response


class ReciboJustificanteView(_PdfProtegidoView):
    model = ReciboComunidad
    campo = "justificante"


class ActaDocumentoView(_PdfProtegidoView):
    model = ActaComunidad
    campo = "documento"
