"""Vistas y endpoints HTMX para el módulo de Finanzas y Dashboard Principal."""

import json
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Optional
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Q
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.views import View
from django.views.generic import CreateView, DeleteView, TemplateView, UpdateView

from contabilidad.utils import next_url_valida as _next_url_valida
from contabilidad.utils import respuesta_csv
from finanzas.forms import (
    CategoriaForm,
    CuentaAhorroForm,
    ElementoForm,
    GastoForm,
    IngresoForm,
    PresupuestoCategoriaForm,
    TransferenciaAhorroForm,
)
from finanzas.models import (
    Categoria,
    CuentaAhorro,
    Elemento,
    Gasto,
    Ingreso,
    PresupuestoCategoria,
    RegistroSaldoMensual,
    TransferenciaAhorro,
)
from finanzas.services import FinanzasService


def _parsear_fecha_param(fecha_param: Optional[str]) -> Any:
    """Parsea el parámetro de fecha desde GET admitiendo formatos ISO (YYYY-MM-DD) y español (DD/MM/YYYY)."""
    if not fecha_param:
        return None
    try:
        return date.fromisoformat(fecha_param)
    except (ValueError, TypeError):
        pass
    try:
        from datetime import datetime as dt
        return dt.strptime(fecha_param, "%d/%m/%Y").date()
    except (ValueError, TypeError):
        return fecha_param


def _int_param(
    valor: Optional[str],
    default: Optional[int] = None,
    minimo: Optional[int] = None,
    maximo: Optional[int] = None,
) -> Optional[int]:
    """Convierte un parámetro a entero con valores por defecto y acotación segura."""
    try:
        num = int(valor) if valor not in (None, "") else default
    except (ValueError, TypeError):
        num = default
    if num is None:
        return None
    if minimo is not None and num < minimo:
        num = minimo
    if maximo is not None and num > maximo:
        num = maximo
    return num


def _resolver_anio(request: HttpRequest, anios_disponibles: list[int]) -> int:
    """Resuelve el año activo desde GET ?anio= o selecciona el año en curso / último disponible."""
    hoy = timezone.localdate()
    anio_param = request.GET.get("anio")
    if anio_param and anio_param.isdigit():
        anio = int(anio_param)
    elif hoy.year in anios_disponibles:
        anio = hoy.year
    else:
        anio = anios_disponibles[-1] if anios_disponibles else hoy.year

    if anio not in anios_disponibles:
        anios_disponibles.append(anio)
        anios_disponibles.sort()
    return anio


class NextUrlMixin:
    """Gestiona el parámetro interno 'next' en vistas CRUD evitando open redirects."""

    default_success_url: Any = reverse_lazy("finanzas:cuentas")

    def get_next_url(self) -> Optional[str]:
        next_url = self.request.GET.get("next") or self.request.POST.get("next")
        return _next_url_valida(self.request, next_url)

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["next_url"] = self.get_next_url()
        return context

    def get_success_url(self) -> str:
        return self.get_next_url() or str(self.default_success_url)


class DashboardView(LoginRequiredMixin, TemplateView):
    """Vista principal del Panel de Control Financiero Familiar."""

    template_name = "finanzas/dashboard.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(self.request, anios_disponibles)
        mes = _int_param(self.request.GET.get("mes"), None, 1, 12)

        fecha_inicio, fecha_fin, anio_actual, mes_actual = FinanzasService.get_periodo_fechas(anio, mes)

        saldos_por_mes = FinanzasService._calcular_saldos_consolidados_por_mes()
        kpis = FinanzasService.calcular_kpis(fecha_inicio, fecha_fin, saldos_por_mes=saldos_por_mes)
        graficos_data = FinanzasService.get_datos_graficos_anuales(anio_actual, mes=mes_actual)
        comparativa_anual = FinanzasService.get_comparativa_anual(saldos_por_mes=saldos_por_mes)
        presupuestos = FinanzasService.get_seguimiento_presupuestos(anio_actual, mes_actual)

        meses_lista = list(enumerate(FinanzasService.MESES_NOMBRES, 1))
        mes_actual_nombre = FinanzasService.MESES_NOMBRES[mes_actual - 1] if mes_actual else None

        context.update({
            "kpis": kpis,
            "graficos_data": graficos_data,
            "comparativa_anual": comparativa_anual,
            "presupuestos": presupuestos,
            "anio_actual": anio_actual,
            "mes_actual": mes_actual,
            "mes_actual_nombre": mes_actual_nombre,
            "anios_disponibles": anios_disponibles,
            "meses_lista": meses_lista,
        })
        return context


class CuentasView(LoginRequiredMixin, TemplateView):
    """Vista general para consultar y auditar el libro contable con matriz anual de 12 meses por categoría."""

    template_name = "finanzas/cuentas.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(self.request, anios_disponibles)
        resumen_anual = FinanzasService.get_resumen_cuentas_anual(anio=anio)

        context.update({
            "resumen_anual": resumen_anual,
            "anio_actual": anio,
            "anios_disponibles": anios_disponibles,
        })
        return context


class CuentasMesHtmxView(LoginRequiredMixin, View):
    """Fragmento HTMX que devuelve la matriz anual completa de categorías y apuntes para un año específico."""

    def get(self, request: HttpRequest) -> HttpResponse:
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(request, anios_disponibles)
        resumen_anual = FinanzasService.get_resumen_cuentas_anual(anio=anio)

        return render(
            request,
            "finanzas/partials/cuentas_anual.html",
            {
                "resumen_anual": resumen_anual,
                "anio_actual": anio,
                "anios_disponibles": anios_disponibles,
            },
        )


class ElementoMesDetalleHtmxView(LoginRequiredMixin, View):
    """Devuelve el modal interactivo con los apuntes detallados de un elemento en un mes y año concretos."""

    def get(self, request: HttpRequest) -> HttpResponse:
        hoy = timezone.localdate()
        elemento_id = request.GET.get("elemento_id")
        anio = _int_param(request.GET.get("anio"), hoy.year) or hoy.year
        mes = _int_param(request.GET.get("mes"), hoy.month, 1, 12) or hoy.month
        tipo = request.GET.get("tipo", "gasto").lower()

        elemento = get_object_or_404(Elemento.objects.select_related("categoria"), id=elemento_id)
        nombre_mes = FinanzasService.MESES_NOMBRES[mes - 1]

        inicio_mes = date(anio, mes, 1)
        fin_mes = date(anio + 1, 1, 1) if mes == 12 else date(anio, mes + 1, 1)

        if tipo == "ingreso":
            items = Ingreso.objects.filter(
                elemento=elemento,
                fecha__gte=inicio_mes,
                fecha__lt=fin_mes,
            ).select_related("usuario").order_by("fecha")
            total_mes = sum((item.monto for item in items), Decimal("0.00"))
        else:
            items = Gasto.objects.filter(
                elemento=elemento,
                fecha__gte=inicio_mes,
                fecha__lt=fin_mes,
            ).select_related("usuario").order_by("fecha")
            total_mes = sum((item.monto for item in items), Decimal("0.00"))

        fecha_sugerida = f"01/{mes:02d}/{anio:04d}"

        return render(
            request,
            "finanzas/partials/elemento_mes_detalle_modal.html",
            {
                "elemento": elemento,
                "items": items,
                "total_mes": total_mes,
                "anio": anio,
                "mes": mes,
                "nombre_mes": nombre_mes,
                "tipo": tipo,
                "fecha_sugerida": fecha_sugerida,
            },
        )


def _extraer_filtros_movimientos(request: HttpRequest, default_anio_actual: bool = True) -> Dict[str, Any]:
    """Extrae y normaliza los parámetros GET de búsqueda global de movimientos."""
    hoy = timezone.localdate()
    anio_raw = request.GET.get("anio")
    if anio_raw == "todos":
        anio = None
    elif anio_raw is None or anio_raw == "":
        anio = hoy.year if default_anio_actual else None
    else:
        anio = _int_param(anio_raw, hoy.year if default_anio_actual else None)

    mes = _int_param(request.GET.get("mes"), None, 1, 12)
    tipo = request.GET.get("tipo", "TODOS").upper()
    if tipo not in ("TODOS", "INGRESO", "GASTO", "TRANSFERENCIA"):
        tipo = "TODOS"
    categoria_id = _int_param(request.GET.get("categoria"))
    elemento_id = _int_param(request.GET.get("elemento"))
    medio_pago = request.GET.get("medio_pago", "").strip()
    if medio_pago not in Gasto.MedioPago.values:
        medio_pago = ""
    busqueda = request.GET.get("q", "").strip()

    return {
        "anio": anio,
        "anio_param": anio_raw if anio_raw is not None else (str(anio) if anio else "todos"),
        "mes": mes,
        "tipo": tipo,
        "categoria_id": categoria_id,
        "elemento_id": elemento_id,
        "medio_pago": medio_pago,
        "busqueda": busqueda,
    }


class MovimientosView(LoginRequiredMixin, TemplateView):
    """Buscador y extracto global unificado de ingresos, gastos y transferencias."""

    template_name = "finanzas/movimientos.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        anios_disponibles = FinanzasService.get_anios_disponibles()
        filtros = _extraer_filtros_movimientos(self.request, default_anio_actual=True)
        resultado = FinanzasService.buscar_movimientos(
            anio=filtros["anio"],
            mes=filtros["mes"],
            tipo=filtros["tipo"],
            categoria_id=filtros["categoria_id"],
            elemento_id=filtros["elemento_id"],
            medio_pago=filtros["medio_pago"],
            busqueda=filtros["busqueda"],
        )
        paginator = Paginator(resultado["movimientos"], 20)
        page_obj = paginator.get_page(self.request.GET.get("page", 1))

        qs_params = self.request.GET.copy()
        qs_params.pop("page", None)

        context.update({
            "page_obj": page_obj,
            "resumen_movimientos": resultado,
            "filtros": filtros,
            "querystring_sin_page": qs_params.urlencode(),
            "current_url": self.request.get_full_path(),
            "anios_disponibles": anios_disponibles,
            "meses_lista": list(enumerate(FinanzasService.MESES_NOMBRES, 1)),
            "categorias": Categoria.objects.all().order_by("tipo", "nombre"),
            "elementos": Elemento.objects.select_related("categoria").order_by("categoria__nombre", "nombre"),
            "medios_pago": Gasto.MedioPago.choices,
        })
        return context


class TransaccionesTablaHtmxView(LoginRequiredMixin, View):
    """Renderizado parcial vía HTMX para la tabla interactiva de movimientos."""

    def get(self, request: HttpRequest) -> HttpResponse:
        filtros = _extraer_filtros_movimientos(request, default_anio_actual=True)
        resultado = FinanzasService.buscar_movimientos(
            anio=filtros["anio"],
            mes=filtros["mes"],
            tipo=filtros["tipo"],
            categoria_id=filtros["categoria_id"],
            elemento_id=filtros["elemento_id"],
            medio_pago=filtros["medio_pago"],
            busqueda=filtros["busqueda"],
        )

        paginator = Paginator(resultado["movimientos"], 20)
        page_obj = paginator.get_page(request.GET.get("page", 1))

        qs_params = request.GET.copy()
        qs_params.pop("page", None)
        next_movs = reverse("finanzas:movimientos")
        if qs_params:
            next_movs = f"{next_movs}?{qs_params.urlencode()}"

        return render(
            request,
            "finanzas/partials/tabla_transacciones.html",
            {
                "page_obj": page_obj,
                "resumen_movimientos": resultado,
                "querystring_sin_page": qs_params.urlencode(),
                "current_url": next_movs,
                "tipo": filtros["tipo"],
                "anio": filtros["anio_param"],
                "mes": filtros["mes"] or "",
            },
        )


class MovimientosExportarCsvView(LoginRequiredMixin, View):
    """Exporta a CSV el extracto de movimientos aplicando los filtros activos."""

    def get(self, request: HttpRequest) -> HttpResponse:
        filtros = _extraer_filtros_movimientos(request, default_anio_actual=True)
        resultado = FinanzasService.buscar_movimientos(
            anio=filtros["anio"],
            mes=filtros["mes"],
            tipo=filtros["tipo"],
            categoria_id=filtros["categoria_id"],
            elemento_id=filtros["elemento_id"],
            medio_pago=filtros["medio_pago"],
            busqueda=filtros["busqueda"],
        )
        encabezados = [
            "Fecha",
            "Tipo",
            "Categoría / Cuenta",
            "Elemento / Entidad",
            "Concepto",
            "Medio de Pago",
            "Importe (€)",
            "Titular",
            "Notas",
        ]
        filas = []
        for m in resultado["movimientos"]:
            signo = "" if m["es_positivo"] else "-"
            filas.append([
                m["fecha"].strftime("%d/%m/%Y"),
                m["tipo"],
                m["categoria"],
                m["elemento"],
                m["concepto"],
                m["medio_pago_display"],
                f"{signo}{m['monto']:.2f}",
                m["usuario"],
                m.get("notas", ""),
            ])
        sufijo = filtros["anio"] or "todos"
        return respuesta_csv(f"movimientos_{sufijo}.csv", encabezados, filas)


class CuentasExportarCsvView(LoginRequiredMixin, View):
    """Exporta a CSV la matriz anual de ingresos y gastos de Cuentas."""

    def get(self, request: HttpRequest) -> HttpResponse:
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(request, anios_disponibles)
        resumen = FinanzasService.get_resumen_cuentas_anual(anio=anio)

        encabezados = ["Tipo", "Categoría", "Elemento", *FinanzasService.MESES_ABREV, f"Total {anio}"]
        filas = []
        for seccion_nombre, desglose in (
            ("INGRESO", resumen["desglose_ingresos"]),
            ("GASTO", resumen["desglose_gastos"]),
        ):
            for cat_data in desglose:
                for elem_data in cat_data["elementos"]:
                    filas.append([
                        seccion_nombre,
                        cat_data["categoria"].nombre,
                        elem_data["elemento"].nombre,
                        *[f"{m['total']:.2f}" for m in elem_data["meses"]],
                        f"{elem_data['total_anual']:.2f}",
                    ])

        filas.append([
            "RESUMEN", "TOTAL INGRESOS", "",
            *[f"{v:.2f}" for v in resumen["totales_ingresos_mes"]],
            f"{resumen['total_anual_ingresos']:.2f}",
        ])
        filas.append([
            "RESUMEN", "TOTAL GASTOS", "",
            *[f"{v:.2f}" for v in resumen["totales_gastos_mes"]],
            f"{resumen['total_anual_gastos']:.2f}",
        ])
        filas.append([
            "RESUMEN", "BALANCE NETO", "",
            *[f"{m['balance']:.2f}" for m in resumen["resumen_global_meses"]],
            f"{resumen['balance_anual']:.2f}",
        ])
        return respuesta_csv(f"cuentas_anual_{anio}.csv", encabezados, filas)


class PrecargarFijosView(LoginRequiredMixin, View):
    """Asistente para generar en lote los ingresos y gastos fijos del mes."""

    template_name = "finanzas/precargar_fijos.html"

    def _periodo(self, request: HttpRequest) -> tuple[int, int]:
        hoy = timezone.localdate()
        anio = _int_param(request.GET.get("anio") or request.POST.get("anio"), hoy.year, 2000, 2100) or hoy.year
        mes = _int_param(request.GET.get("mes") or request.POST.get("mes"), hoy.month, 1, 12) or hoy.month
        return anio, mes

    def get(self, request: HttpRequest) -> HttpResponse:
        anio, mes = self._periodo(request)
        anios_disponibles = FinanzasService.get_anios_disponibles()
        if anio not in anios_disponibles:
            anios_disponibles.append(anio)
            anios_disponibles.sort()

        datos = FinanzasService.get_candidatos_precarga_fijos(anio, mes)
        return render(
            request,
            self.template_name,
            {
                "anio": anio,
                "mes": mes,
                "nombre_mes": FinanzasService.MESES_NOMBRES[mes - 1],
                "anios_disponibles": anios_disponibles,
                "meses_lista": list(enumerate(FinanzasService.MESES_NOMBRES, 1)),
                "pendientes": datos["pendientes"],
                "ya_registrados": datos["ya_registrados"],
                "medios_pago": Gasto.MedioPago.choices,
            },
        )

    def post(self, request: HttpRequest) -> HttpResponse:
        anio, mes = self._periodo(request)
        inicio, fin, _, _ = FinanzasService.get_periodo_fechas(anio, mes)
        seleccionados_ids = [
            int(v) for v in request.POST.getlist("elemento_ids") if str(v).isdigit()
        ]
        if not seleccionados_ids:
            messages.warning(request, "No seleccionaste ningún concepto para precargar.")
            return redirect(f"{reverse('finanzas:precargar_fijos')}?anio={anio}&mes={mes}")

        elementos = (
            Elemento.objects.filter(id__in=seleccionados_ids, es_fijo=True, finalizado=False)
            .select_related("categoria")
        )
        creados = 0
        omitidos = 0
        with transaction.atomic():
            for elem in elementos:
                es_ingreso = elem.categoria.tipo == Categoria.Tipo.INGRESO
                if es_ingreso:
                    if Ingreso.objects.filter(elemento=elem, fecha__gte=inicio, fecha__lt=fin).exists():
                        omitidos += 1
                        continue
                else:
                    if Gasto.objects.filter(elemento=elem, fecha__gte=inicio, fecha__lt=fin).exists():
                        omitidos += 1
                        continue

                monto_raw = request.POST.get(f"monto_{elem.id}", "").replace(",", ".").strip()
                try:
                    monto = Decimal(monto_raw)
                except (ValueError, TypeError, InvalidOperation):
                    omitidos += 1
                    continue
                if monto <= Decimal("0.00"):
                    omitidos += 1
                    continue

                fecha_raw = request.POST.get(f"fecha_{elem.id}", "").strip()
                fecha_parsed = _parsear_fecha_param(fecha_raw)
                if not isinstance(fecha_parsed, date):
                    fecha_parsed = date(anio, mes, 1)

                concepto = request.POST.get(f"concepto_{elem.id}", "").strip()
                if es_ingreso:
                    Ingreso.objects.create(
                        usuario=request.user,
                        elemento=elem,
                        monto=monto,
                        fecha=fecha_parsed,
                        descripcion=concepto or f"{elem.nombre} ({mes:02d}/{anio})",
                    )
                else:
                    medio = request.POST.get(f"medio_pago_{elem.id}", "").strip()
                    if elem.categoria.es_categoria_tarjeta:
                        medio = Gasto.MedioPago.LIQUIDACION_TARJETA
                    elif medio not in Gasto.MedioPago.values:
                        medio = elem.medio_pago or Gasto.MedioPago.DOMICILIADO
                    Gasto.objects.create(
                        usuario=request.user,
                        elemento=elem,
                        concepto=concepto or f"Cuota {elem.nombre} ({mes:02d}/{anio})",
                        monto=monto,
                        fecha=fecha_parsed,
                        medio_pago=medio,
                        es_fijo=True,
                    )
                creados += 1

        nombre_mes = FinanzasService.MESES_NOMBRES[mes - 1]
        if creados:
            msg = f"Se han registrado {creados} apunte{'s' if creados != 1 else ''} fijo{'s' if creados != 1 else ''} en {nombre_mes} {anio}."
            if omitidos:
                msg += f" ({omitidos} omitido{'s' if omitidos != 1 else ''} por importe inválido o ya existente)."
            messages.success(request, msg)
        else:
            messages.warning(request, "No se registró ningún apunte (revisa los importes o si ya existían en ese mes).")
        return redirect(f"{reverse('finanzas:cuentas')}?anio={anio}")


# ==============================================================================
# PRESUPUESTOS POR CATEGORÍA
# ==============================================================================


class PresupuestoListView(LoginRequiredMixin, View):
    """Gestión y seguimiento de presupuestos por categoría de gasto."""

    template_name = "finanzas/presupuestos.html"

    def _render_list(
        self,
        request: HttpRequest,
        anio: int,
        mes: Optional[int],
        form: Optional[PresupuestoCategoriaForm] = None,
    ) -> HttpResponse:
        anios_disponibles = FinanzasService.get_anios_disponibles()
        if anio not in anios_disponibles:
            anios_disponibles.append(anio)
            anios_disponibles.sort()

        seguimiento = FinanzasService.get_seguimiento_presupuestos(anio, mes)
        tiene_anio_anterior = PresupuestoCategoria.objects.filter(anio=anio - 1).exists()
        if form is None:
            form = PresupuestoCategoriaForm(initial={"anio": anio})

        return render(
            request,
            self.template_name,
            {
                "anio_actual": anio,
                "mes_actual": mes,
                "mes_actual_nombre": FinanzasService.MESES_NOMBRES[mes - 1] if mes else None,
                "anios_disponibles": anios_disponibles,
                "meses_lista": list(enumerate(FinanzasService.MESES_NOMBRES, 1)),
                "seguimiento": seguimiento,
                "form": form,
                "tiene_anio_anterior": tiene_anio_anterior,
            },
        )

    def get(self, request: HttpRequest) -> HttpResponse:
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(request, anios_disponibles)
        mes = _int_param(request.GET.get("mes"), None, 1, 12)
        return self._render_list(request, anio, mes)

    def post(self, request: HttpRequest) -> HttpResponse:
        hoy = timezone.localdate()
        anio = _int_param(request.POST.get("anio"), hoy.year, 2000, 2100) or hoy.year
        mes = _int_param(request.GET.get("mes"), None, 1, 12)
        form = PresupuestoCategoriaForm(request.POST)
        if form.is_valid():
            cat = form.cleaned_data["categoria"]
            anio_p = form.cleaned_data["anio"]
            PresupuestoCategoria.objects.update_or_create(
                categoria=cat,
                anio=anio_p,
                defaults={
                    "importe_mensual": form.cleaned_data["importe_mensual"],
                    "notas": form.cleaned_data["notas"],
                },
            )
            messages.success(request, f"Presupuesto guardado para '{cat.nombre}' ({anio_p}).")
            url = f"{reverse('finanzas:presupuestos')}?anio={anio_p}"
            if mes:
                url += f"&mes={mes}"
            return redirect(url)
        return self._render_list(request, anio, mes, form=form)


class PresupuestoUpdateView(LoginRequiredMixin, UpdateView):
    """Edición de un presupuesto por categoría."""

    model = PresupuestoCategoria
    form_class = PresupuestoCategoriaForm
    template_name = "finanzas/presupuesto_form.html"

    def get_success_url(self) -> str:
        return f"{reverse('finanzas:presupuestos')}?anio={self.object.anio}"

    def form_valid(self, form: PresupuestoCategoriaForm) -> HttpResponse:
        messages.success(self.request, f"Presupuesto de '{form.instance.categoria.nombre}' actualizado.")
        return super().form_valid(form)


class PresupuestoDeleteView(LoginRequiredMixin, DeleteView):
    """Eliminación de un presupuesto por categoría."""

    model = PresupuestoCategoria

    def get_success_url(self) -> str:
        return f"{reverse('finanzas:presupuestos')}?anio={self.object.anio}"

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, f"Presupuesto de '{self.object.categoria.nombre}' eliminado.")
        return super().form_valid(form)


class PresupuestoCopiarAnioView(LoginRequiredMixin, View):
    """Copia los presupuestos del año anterior al ejercicio seleccionado si no existen aún."""

    def post(self, request: HttpRequest) -> HttpResponse:
        hoy = timezone.localdate()
        anio = _int_param(request.POST.get("anio"), hoy.year, 2000, 2100) or hoy.year
        previos = PresupuestoCategoria.objects.filter(anio=anio - 1)
        existentes = set(
            PresupuestoCategoria.objects.filter(anio=anio).values_list("categoria_id", flat=True)
        )
        nuevos = [
            PresupuestoCategoria(
                categoria_id=p.categoria_id,
                anio=anio,
                importe_mensual=p.importe_mensual,
                notas=p.notas,
            )
            for p in previos
            if p.categoria_id not in existentes
        ]
        if nuevos:
            PresupuestoCategoria.objects.bulk_create(nuevos)
            messages.success(request, f"Se copiaron {len(nuevos)} presupuestos desde {anio - 1} a {anio}.")
        else:
            messages.info(request, f"No había presupuestos nuevos que copiar desde {anio - 1}.")
        return redirect(f"{reverse('finanzas:presupuestos')}?anio={anio}")


class GraficosDataApiView(LoginRequiredMixin, View):
    """Endpoint que suministra datos estructurados JSON para refresco de gráficos."""

    def get(self, request: HttpRequest) -> JsonResponse:
        hoy = timezone.localdate()
        anio = _int_param(request.GET.get("anio"), hoy.year) or hoy.year
        mes = _int_param(request.GET.get("mes"), None, 1, 12)
        datos = FinanzasService.get_datos_graficos_anuales(anio, mes=mes)
        return JsonResponse(datos)


# ==============================================================================
# CRUD INGRESOS
# ==============================================================================

class IngresoCreateView(LoginRequiredMixin, NextUrlMixin, CreateView):
    """Creación de un nuevo ingreso con soporte para HTMX y formulario tradicional."""

    model = Ingreso
    form_class = IngresoForm
    template_name = "finanzas/ingreso_form.html"
    default_success_url = reverse_lazy("finanzas:cuentas")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        elem_id = self.request.GET.get("elemento")
        cat_id = self.request.GET.get("categoria")
        fecha_param = self.request.GET.get("fecha")
        if fecha_param:
            parsed = _parsear_fecha_param(fecha_param)
            if parsed:
                initial["fecha"] = parsed
        if elem_id:
            initial["elemento"] = elem_id
        elif cat_id:
            elem = Elemento.objects.filter(categoria_id=cat_id).first()
            if elem:
                initial["elemento"] = elem.id
        return initial

    def form_valid(self, form: IngresoForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Ingreso registrado correctamente.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


class IngresoUpdateView(LoginRequiredMixin, NextUrlMixin, UpdateView):
    """Edición de un ingreso existente."""

    model = Ingreso
    form_class = IngresoForm
    template_name = "finanzas/ingreso_form.html"
    default_success_url = reverse_lazy("finanzas:cuentas")

    def form_valid(self, form: IngresoForm) -> HttpResponse:
        messages.success(self.request, "Ingreso actualizado correctamente.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


class IngresoDeleteView(LoginRequiredMixin, NextUrlMixin, DeleteView):
    """Eliminación de un ingreso registrado."""

    model = Ingreso
    default_success_url = reverse_lazy("finanzas:cuentas")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Ingreso eliminado.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


# ==============================================================================
# CRUD GASTOS
# ==============================================================================

class GastoFormContextMixin(NextUrlMixin):
    """Expone el mapa categoría->elementos y las categorías de tarjetas para el desplegable dependiente."""

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        categorias = list(FinanzasService.get_categorias_gasto_queryset())
        elementos_por_categoria: Dict[str, list] = {}
        for elem in (
            Elemento.objects.filter(
                categoria__tipo__in=FinanzasService.TIPOS_CATEGORIA_GASTO,
                finalizado=False,
            )
            .select_related("categoria")
            .order_by("categoria__nombre", "nombre")
        ):
            elementos_por_categoria.setdefault(str(elem.categoria_id), []).append(
                {"id": elem.id, "nombre": elem.nombre, "es_fijo": elem.es_fijo, "medio_pago": elem.medio_pago}
            )
        context["gasto_config"] = {
            "elementos_por_categoria": elementos_por_categoria,
            "categorias_tarjeta": [c.id for c in categorias if c.es_categoria_tarjeta],
        }
        return context


class GastoCreateView(LoginRequiredMixin, GastoFormContextMixin, CreateView):
    """Registro de un nuevo gasto."""

    model = Gasto
    form_class = GastoForm
    template_name = "finanzas/gasto_form.html"
    default_success_url = reverse_lazy("finanzas:cuentas")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        elem_id = self.request.GET.get("elemento")
        cat_id = self.request.GET.get("categoria")
        fecha_param = self.request.GET.get("fecha")
        if fecha_param:
            parsed = _parsear_fecha_param(fecha_param)
            if parsed:
                initial["fecha"] = parsed
        if cat_id:
            initial["categoria"] = cat_id
        if elem_id:
            elem = Elemento.objects.select_related("categoria").filter(id=elem_id).first()
            if elem:
                initial["elemento"] = elem.id
                initial["categoria"] = elem.categoria_id
                initial["medio_pago"] = elem.medio_pago
        elif cat_id:
            elem = Elemento.objects.filter(categoria_id=cat_id).first()
            if elem:
                initial["elemento"] = elem.id
                initial["medio_pago"] = elem.medio_pago
        return initial

    def form_valid(self, form: GastoForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, "Gasto registrado correctamente.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


class GastoUpdateView(LoginRequiredMixin, GastoFormContextMixin, UpdateView):
    """Edición de un gasto."""

    model = Gasto
    form_class = GastoForm
    template_name = "finanzas/gasto_form.html"
    default_success_url = reverse_lazy("finanzas:cuentas")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        if self.object:
            if self.object.elemento_id:
                initial["categoria"] = self.object.elemento.categoria_id
            if self.object.medio_pago:
                initial["medio_pago"] = self.object.medio_pago
        return initial

    def form_valid(self, form: GastoForm) -> HttpResponse:
        messages.success(self.request, "Gasto modificado correctamente.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


class GastoDeleteView(LoginRequiredMixin, NextUrlMixin, DeleteView):
    """Eliminación de un gasto."""

    model = Gasto
    default_success_url = reverse_lazy("finanzas:cuentas")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Gasto eliminado.")
        response = super().form_valid(form)
        if self.request.headers.get("HX-Request"):
            return HttpResponse(status=204, headers={"HX-Refresh": "true"})
        return response


# ==============================================================================
# ADMINISTRACIÓN Y GESTIÓN DE CATEGORÍAS & ELEMENTOS
# ==============================================================================

class AdministracionView(LoginRequiredMixin, TemplateView):
    """Panel de administración y configuración de categorías, elementos, seguros y miembros."""

    template_name = "finanzas/administracion.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        from django.contrib.auth import get_user_model
        from seguros.models import Seguro

        Usuario = get_user_model()

        # Categorías con conteos anotados en SQL (sin cargar todos los apuntes en memoria)
        categorias_ingreso = (
            Categoria.objects.filter(tipo=Categoria.Tipo.INGRESO)
            .prefetch_related(
                Prefetch(
                    "elementos",
                    queryset=Elemento.objects.annotate(num_ingresos=Count("ingresos")).order_by("nombre"),
                )
            )
            .order_by("nombre")
        )
        categorias_gasto = list(
            FinanzasService.get_categorias_gasto_queryset(
                elementos_prefetch=Prefetch(
                    "elementos",
                    queryset=Elemento.objects.select_related("seguro")
                    .annotate(num_gastos=Count("gastos"))
                    .order_by("nombre"),
                )
            )
        )
        for cat in categorias_gasto:
            cat.total_gastos_count = sum(elem.num_gastos for elem in cat.elementos.all())
            if cat.total_gastos_count > 0:
                ultimos = (
                    Gasto.objects.filter(elemento__categoria_id=cat.id)
                    .select_related("elemento", "usuario")
                    .order_by("-fecha", "-id")[:25]
                )
                cat.ultimos_gastos = [(g.elemento, g) for g in ultimos]
            else:
                cat.ultimos_gastos = []

        usuarios = Usuario.objects.all().order_by("-is_staff", "email")

        context.update({
            "categorias_ingreso": categorias_ingreso,
            "categorias_gasto": categorias_gasto,
            "total_categorias": Categoria.objects.count(),
            "total_elementos": Elemento.objects.count(),
            "total_seguros": Seguro.objects.count(),
            "usuarios": usuarios,
            "form_categoria": CategoriaForm(),
            "form_elemento": ElementoForm(),
        })
        return context


class CategoriaCreateView(LoginRequiredMixin, CreateView):
    """Creación de una nueva categoría."""

    model = Categoria
    form_class = CategoriaForm
    template_name = "finanzas/categoria_form.html"
    success_url = reverse_lazy("finanzas:administracion")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        tipo = self.request.GET.get("tipo")
        if tipo in Categoria.Tipo.values:
            initial["tipo"] = tipo
        return initial

    def form_valid(self, form: CategoriaForm) -> HttpResponse:
        messages.success(self.request, f"Categoría '{form.instance.nombre}' creada con éxito.")
        return super().form_valid(form)


class CategoriaUpdateView(LoginRequiredMixin, UpdateView):
    """Edición de categoría existente."""

    model = Categoria
    form_class = CategoriaForm
    template_name = "finanzas/categoria_form.html"
    success_url = reverse_lazy("finanzas:administracion")

    def form_valid(self, form: CategoriaForm) -> HttpResponse:
        messages.success(self.request, f"Categoría '{form.instance.nombre}' actualizada.")
        return super().form_valid(form)


class CategoriaDeleteView(LoginRequiredMixin, DeleteView):
    """Eliminación de una categoría."""

    model = Categoria
    template_name = "finanzas/categoria_confirm_delete.html"
    success_url = reverse_lazy("finanzas:administracion")

    def form_valid(self, form: Any) -> HttpResponse:
        categoria = self.object
        if categoria.elementos.exists():
            messages.error(
                self.request,
                f"No se puede eliminar la categoría '{categoria.nombre}' porque contiene elementos vinculados.",
            )
            return redirect("finanzas:administracion")

        messages.info(self.request, f"Categoría '{categoria.nombre}' eliminada.")
        return super().form_valid(form)


# ==============================================================================
# CRUD ELEMENTOS
# ==============================================================================

class ElementoCreateView(LoginRequiredMixin, CreateView):
    """Creación de un nuevo elemento/concepto en una categoría."""

    model = Elemento
    form_class = ElementoForm
    template_name = "finanzas/elemento_form.html"
    success_url = reverse_lazy("finanzas:administracion")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        cat_id = self.request.GET.get("categoria")
        if cat_id:
            initial["categoria"] = cat_id
        return initial

    def form_valid(self, form: ElementoForm) -> HttpResponse:
        messages.success(self.request, f"Elemento '{form.instance.nombre}' creado en '{form.instance.categoria.nombre}'.")
        return super().form_valid(form)


class ElementoUpdateView(LoginRequiredMixin, UpdateView):
    """Edición de un elemento."""

    model = Elemento
    form_class = ElementoForm
    template_name = "finanzas/elemento_form.html"
    success_url = reverse_lazy("finanzas:administracion")

    def form_valid(self, form: ElementoForm) -> HttpResponse:
        messages.success(self.request, f"Elemento '{form.instance.nombre}' actualizado.")
        return super().form_valid(form)


class ElementoDeleteView(LoginRequiredMixin, DeleteView):
    """Eliminación de un elemento."""

    model = Elemento
    template_name = "finanzas/elemento_confirm_delete.html"
    success_url = reverse_lazy("finanzas:administracion")

    def form_valid(self, form: Any) -> HttpResponse:
        elemento = self.object
        if elemento.gastos.exists() or elemento.ingresos.exists():
            messages.error(
                self.request,
                f"No se puede eliminar el elemento '{elemento.nombre}' porque contiene apuntes registrados.",
            )
            return redirect("finanzas:administracion")

        messages.info(self.request, f"Elemento '{elemento.nombre}' eliminado.")
        return super().form_valid(form)


# ==============================================================================
# VISTAS DE CUENTAS DE AHORRO Y REGISTRO DE SALDOS MENSUALES
# ==============================================================================


class AhorrosListView(LoginRequiredMixin, TemplateView):
    """Vista principal de Cuentas de Ahorro con matriz anual y evolución estadística."""

    template_name = "finanzas/ahorros.html"

    def get_context_data(self, **kwargs: Any) -> Dict[str, Any]:
        context = super().get_context_data(**kwargs)
        anios_disponibles = FinanzasService.get_anios_disponibles()
        anio = _resolver_anio(self.request, anios_disponibles)

        resumen_ahorros = FinanzasService.get_resumen_ahorros_anual(anio=anio)

        context["anio_actual"] = anio
        context["anios_disponibles"] = anios_disponibles
        context["resumen"] = resumen_ahorros
        context["cuentas_activas"] = CuentaAhorro.objects.filter(activo=True).order_by("nombre")
        context["cuentas_inactivas"] = CuentaAhorro.objects.filter(activo=False).order_by("nombre")
        context["form_cuenta"] = CuentaAhorroForm()
        context["graficos"] = resumen_ahorros["graficos"]
        return context


class CuentaAhorroReactivarView(LoginRequiredMixin, View):
    """Reactiva en un clic una cuenta de ahorro previamente desactivada."""

    def post(self, request: HttpRequest, pk: int) -> HttpResponse:
        cuenta = get_object_or_404(CuentaAhorro, pk=pk)
        if not cuenta.activo:
            cuenta.activo = True
            cuenta.save(update_fields=["activo", "actualizado_en"])
            messages.success(request, f"Cuenta de ahorro '{cuenta.nombre}' reactivada.")
        return redirect("finanzas:ahorros")


class GuardarSaldoMensualHtmxView(LoginRequiredMixin, View):
    """Guarda o actualiza de forma instantánea con HTMX el saldo de un mes concreto con validación estricta."""

    def post(self, request: HttpRequest) -> HttpResponse:
        hoy = timezone.localdate()
        cuenta_id = _int_param(request.POST.get("cuenta_id"))
        anio = _int_param(request.POST.get("anio"), hoy.year) or hoy.year
        mes = _int_param(request.POST.get("mes"), hoy.month, 1, 12) or hoy.month
        saldo_str = request.POST.get("saldo", "").replace(",", ".").strip()
        notas = request.POST.get("notas", "").strip()

        if not cuenta_id:
            return HttpResponse("Selecciona una cuenta de ahorro válida.", status=400)

        cuenta = get_object_or_404(CuentaAhorro, id=cuenta_id)

        if saldo_str == "":
            # Si se deja en blanco, eliminar el registro
            RegistroSaldoMensual.objects.filter(cuenta=cuenta, anio=anio, mes=mes).delete()
        else:
            try:
                saldo_dec = Decimal(saldo_str)
            except (ValueError, TypeError, InvalidOperation):
                return HttpResponse("Introduce un saldo válido mayor o igual a 0,00 €.", status=400)

            if saldo_dec < Decimal("0.00"):
                return HttpResponse("Introduce un saldo válido mayor o igual a 0,00 €.", status=400)

            RegistroSaldoMensual.objects.update_or_create(
                cuenta=cuenta,
                anio=anio,
                mes=mes,
                defaults={"saldo": saldo_dec, "notas": notas},
            )

        resumen_ahorros = FinanzasService.get_resumen_ahorros_anual(anio=anio)
        response = render(
            request,
            "finanzas/partials/matriz_ahorros.html",
            {
                "resumen": resumen_ahorros,
                "anio_actual": anio,
                "oob_kpis": True,
            },
        )
        response["HX-Trigger"] = json.dumps({"actualizarGraficos": resumen_ahorros["graficos"]})
        return response


class CuentaAhorroCreateView(LoginRequiredMixin, CreateView):
    """Creación de una nueva cuenta, hucha o depósito de ahorro."""

    model = CuentaAhorro
    form_class = CuentaAhorroForm
    template_name = "finanzas/cuenta_ahorro_form.html"
    success_url = reverse_lazy("finanzas:ahorros")

    def form_valid(self, form: CuentaAhorroForm) -> HttpResponse:
        form.instance.usuario = self.request.user
        messages.success(self.request, f"Cuenta de ahorro '{form.instance.nombre}' creada con éxito.")
        return super().form_valid(form)


class CuentaAhorroUpdateView(LoginRequiredMixin, UpdateView):
    """Edición de una cuenta de ahorro existente."""

    model = CuentaAhorro
    form_class = CuentaAhorroForm
    template_name = "finanzas/cuenta_ahorro_form.html"
    success_url = reverse_lazy("finanzas:ahorros")

    def form_valid(self, form: CuentaAhorroForm) -> HttpResponse:
        messages.success(self.request, f"Cuenta de ahorro '{form.instance.nombre}' actualizada.")
        return super().form_valid(form)


class CuentaAhorroDeleteView(LoginRequiredMixin, DeleteView):
    """Eliminación de una cuenta de ahorro."""

    model = CuentaAhorro
    template_name = "finanzas/cuenta_ahorro_confirm_delete.html"
    success_url = reverse_lazy("finanzas:ahorros")

    def form_valid(self, form: Any) -> HttpResponse:
        nombre = self.object.nombre
        response = super().form_valid(form)
        messages.info(self.request, f"Cuenta de ahorro '{nombre}' y sus registros históricos eliminados.")
        return response


# ==============================================================================
# CRUD TRANSFERENCIAS DE AHORRO (TRASPASOS INTERNOS)
# ==============================================================================


class TransferenciaAhorroCreateView(LoginRequiredMixin, NextUrlMixin, CreateView):
    """Registro de una aportación o retirada entre cuenta corriente y una cuenta de ahorro."""

    model = TransferenciaAhorro
    form_class = TransferenciaAhorroForm
    template_name = "finanzas/transferencia_form.html"
    default_success_url = reverse_lazy("finanzas:ahorros")

    def get_initial(self) -> Dict[str, Any]:
        initial = super().get_initial()
        cuenta_id = self.request.GET.get("cuenta")
        tipo = self.request.GET.get("tipo")
        fecha_param = self.request.GET.get("fecha")
        if cuenta_id and cuenta_id.isdigit():
            initial["cuenta"] = int(cuenta_id)
        if tipo in (TransferenciaAhorro.Tipo.APORTACION, TransferenciaAhorro.Tipo.RETIRADA):
            initial["tipo"] = tipo
        if fecha_param:
            parsed = _parsear_fecha_param(fecha_param)
            if parsed:
                initial["fecha"] = parsed
        return initial

    def form_valid(self, form: TransferenciaAhorroForm) -> HttpResponse:
        with transaction.atomic():
            form.instance.usuario = self.request.user
            response = super().form_valid(form)
            obj: TransferenciaAhorro = self.object
            saldo_actualizado = False

            if form.cleaned_data.get("actualizar_saldo"):
                anio_t = obj.fecha.year
                mes_t = obj.fecha.month
                reg_mes = RegistroSaldoMensual.objects.filter(
                    cuenta=obj.cuenta, anio=anio_t, mes=mes_t
                ).first()
                if reg_mes is not None:
                    saldo_base = reg_mes.saldo
                else:
                    reg_prev = (
                        RegistroSaldoMensual.objects.filter(cuenta=obj.cuenta)
                        .filter(Q(anio__lt=anio_t) | Q(anio=anio_t, mes__lt=mes_t))
                        .order_by("-anio", "-mes")
                        .first()
                    )
                    saldo_base = reg_prev.saldo if reg_prev is not None else Decimal("0.00")

                nuevo_saldo = max(Decimal("0.00"), saldo_base + obj.monto_con_signo)
                RegistroSaldoMensual.objects.update_or_create(
                    cuenta=obj.cuenta,
                    anio=anio_t,
                    mes=mes_t,
                    defaults={"saldo": nuevo_saldo},
                )
                saldo_actualizado = True

        if saldo_actualizado:
            messages.success(
                self.request,
                f"Transferencia registrada y saldo de '{obj.cuenta.nombre}' actualizado automáticamente.",
            )
        else:
            messages.success(self.request, "Transferencia de ahorro registrada correctamente.")
        return response


class TransferenciaAhorroUpdateView(LoginRequiredMixin, NextUrlMixin, UpdateView):
    """Edición de una transferencia de ahorro existente."""

    model = TransferenciaAhorro
    form_class = TransferenciaAhorroForm
    template_name = "finanzas/transferencia_form.html"
    default_success_url = reverse_lazy("finanzas:ahorros")

    def form_valid(self, form: TransferenciaAhorroForm) -> HttpResponse:
        messages.success(self.request, "Transferencia actualizada correctamente.")
        return super().form_valid(form)


class TransferenciaAhorroDeleteView(LoginRequiredMixin, NextUrlMixin, DeleteView):
    """Eliminación de una transferencia de ahorro."""

    model = TransferenciaAhorro
    template_name = "finanzas/transferencia_confirm_delete.html"
    default_success_url = reverse_lazy("finanzas:ahorros")

    def form_valid(self, form: Any) -> HttpResponse:
        messages.info(self.request, "Transferencia de ahorro eliminada.")
        return super().form_valid(form)

