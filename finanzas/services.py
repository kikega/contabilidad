"""Servicios y capa de lógica de negocio para cálculos financieros y agregaciones."""

import calendar
from datetime import date
from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple
from collections import defaultdict
from django.db.models import Case, Count, DecimalField, IntegerField, Q, Sum, Value, When, QuerySet
from django.db.models.functions import Coalesce, ExtractYear, TruncMonth
from django.urls import reverse
from django.utils import timezone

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


class FinanzasService:
    """Servicio de cálculo y análisis financiero para el Dashboard y reportes."""

    MESES_NOMBRES = [
        "Enero", "Febrero", "Marzo", "Abril", "Mayo", "Junio",
        "Julio", "Agosto", "Septiembre", "Octubre", "Noviembre", "Diciembre"
    ]

    MESES_ABREV = [
        "Ene", "Feb", "Mar", "Abr", "May", "Jun",
        "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"
    ]

    TIPOS_CATEGORIA_GASTO = (Categoria.Tipo.GASTO, Categoria.Tipo.ESPECIAL_TARJETA)
    FILTRO_CATEGORIA_TARJETA = Q(es_tarjeta=True) | Q(tipo=Categoria.Tipo.ESPECIAL_TARJETA)

    @classmethod
    def get_anios_disponibles(cls, usuario_id: Optional[int] = None) -> List[int]:
        """Obtiene la lista ordenada de años para los que existen datos contables registrados."""
        hoy = timezone.localdate()

        filtro_ing = Q()
        filtro_gas = Q()
        filtro_aho = Q()
        filtro_transf = Q()
        if usuario_id:
            filtro_ing = Q(usuario_id=usuario_id)
            filtro_gas = Q(usuario_id=usuario_id)
            filtro_aho = Q(cuenta__usuario_id=usuario_id)
            filtro_transf = Q(usuario_id=usuario_id)

        anios_ingresos = Ingreso.objects.filter(filtro_ing).dates("fecha", "year")
        anios_gastos = Gasto.objects.filter(filtro_gas).dates("fecha", "year")
        anios_ahorros = RegistroSaldoMensual.objects.filter(filtro_aho).values_list("anio", flat=True).distinct()
        anios_transf = TransferenciaAhorro.objects.filter(filtro_transf).dates("fecha", "year")

        anios_set = (
            {d.year for d in anios_ingresos}
            | {d.year for d in anios_gastos}
            | set(anios_ahorros)
            | {d.year for d in anios_transf}
        )

        if not anios_set:
            anios_set.add(hoy.year)

        return sorted(list(anios_set))

    @classmethod
    def get_categorias_gasto_queryset(cls, elementos_prefetch=None) -> QuerySet[Categoria]:
        """Obtiene el queryset de categorías de gasto ordenadas con prioridad:
        1. Tarjetas (es_tarjeta=True o tipo ESPECIAL_TARJETA)
        2. Gastos Casa (nombres con 'gastos casa' o 'casa')
        3. Resto de categorías por orden alfabético.
        """
        prioridad_orden = Case(
            When(cls.FILTRO_CATEGORIA_TARJETA, then=Value(1)),
            When(Q(nombre__icontains="gastos casa") | Q(nombre__iexact="casa"), then=Value(2)),
            default=Value(3),
            output_field=IntegerField(),
        )
        return (
            Categoria.objects.filter(tipo__in=cls.TIPOS_CATEGORIA_GASTO)
            .annotate(prioridad_orden=prioridad_orden)
            .prefetch_related(elementos_prefetch or "elementos")
            .order_by("prioridad_orden", "nombre")
        )

    @staticmethod
    def get_periodo_fechas(
        anio: Optional[int] = None,
        mes: Optional[int] = None
    ) -> Tuple[date, date, int, Optional[int]]:
        """Determina el rango de fechas para filtrado."""
        hoy = timezone.localdate()
        anio_actual = anio or hoy.year
        
        if mes:
            inicio = date(anio_actual, mes, 1)
            if mes == 12:
                fin = date(anio_actual + 1, 1, 1)
            else:
                fin = date(anio_actual, mes + 1, 1)
        else:
            inicio = date(anio_actual, 1, 1)
            fin = date(anio_actual + 1, 1, 1)

        return inicio, fin, anio_actual, mes

    @classmethod
    def _calcular_saldos_consolidados_por_mes(
        cls,
        usuario_id: Optional[int] = None,
    ) -> Dict[Tuple[int, int], Dict[str, Any]]:
        """Calcula el saldo consolidado de todas las cuentas activas por (anio, mes).

        Regla de arrastre: solo se generan entradas para meses en los que al menos una
        cuenta activa tiene un RegistroSaldoMensual. Si en ese mes alguna otra cuenta
        activa no tiene apunte pero sí tenía saldo previo, se arrastra su último saldo
        conocido para evitar caídas artificiales en el total.
        """
        filtro_cuenta = Q(activo=True)
        if usuario_id:
            filtro_cuenta &= Q(usuario_id=usuario_id)

        cuentas_ids = list(CuentaAhorro.objects.filter(filtro_cuenta).values_list("id", flat=True))
        if not cuentas_ids:
            return {}

        registros_por_mes: Dict[Tuple[int, int], Dict[int, Decimal]] = defaultdict(dict)
        for reg in (
            RegistroSaldoMensual.objects.filter(cuenta_id__in=cuentas_ids)
            .order_by("anio", "mes")
            .values("cuenta_id", "anio", "mes", "saldo")
        ):
            registros_por_mes[(reg["anio"], reg["mes"])][reg["cuenta_id"]] = reg["saldo"]

        if not registros_por_mes:
            return {}

        saldos_consolidados: Dict[Tuple[int, int], Dict[str, Any]] = {}
        ultimo_saldo_por_cuenta: Dict[int, Decimal] = {}

        for clave_mes in sorted(registros_por_mes.keys()):
            regs_mes = registros_por_mes[clave_mes]
            num_registradas = len(regs_mes)
            num_arrastradas = 0

            for cid in cuentas_ids:
                if cid in regs_mes and regs_mes[cid] is not None:
                    ultimo_saldo_por_cuenta[cid] = regs_mes[cid]
                elif cid in ultimo_saldo_por_cuenta:
                    num_arrastradas += 1

            total_mes = sum(ultimo_saldo_por_cuenta.values(), Decimal("0.00"))
            saldos_consolidados[clave_mes] = {
                "total": total_mes,
                "cuentas_registradas": num_registradas,
                "cuentas_arrastradas": num_arrastradas,
                "tiene_arrastre": num_arrastradas > 0,
            }

        return saldos_consolidados

    @staticmethod
    def _resumen_ahorro_periodo(
        fecha_inicio: date,
        fecha_fin: date,
        saldos_por_mes: Dict[Tuple[int, int], Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Obtiene el saldo de cierre y la variación real de cuentas de ahorro para [fecha_inicio, fecha_fin)."""
        en_periodo = sorted(
            clave for clave in saldos_por_mes
            if fecha_inicio <= date(clave[0], clave[1], 1) < fecha_fin
        )
        anteriores = sorted(
            clave for clave in saldos_por_mes
            if date(clave[0], clave[1], 1) < fecha_inicio
        )

        ultimo_en_periodo = en_periodo[-1] if en_periodo else None
        primero_en_periodo = en_periodo[0] if en_periodo else None
        ultimo_anterior = anteriores[-1] if anteriores else None
        tiene_datos_periodo = ultimo_en_periodo is not None

        if ultimo_en_periodo is not None:
            saldo_cierre = saldos_por_mes[ultimo_en_periodo]["total"]
            tiene_arrastre = saldos_por_mes[ultimo_en_periodo]["tiene_arrastre"]
        elif ultimo_anterior is not None:
            saldo_cierre = saldos_por_mes[ultimo_anterior]["total"]
            tiene_arrastre = False
        else:
            saldo_cierre = Decimal("0.00")
            tiene_arrastre = False

        if ultimo_anterior is not None:
            saldo_inicio: Optional[Decimal] = saldos_por_mes[ultimo_anterior]["total"]
        elif primero_en_periodo is not None:
            saldo_inicio = saldos_por_mes[primero_en_periodo]["total"]
        else:
            saldo_inicio = None

        variacion = Decimal("0.00")
        variacion_pct = Decimal("0.00")
        if tiene_datos_periodo and saldo_inicio is not None:
            variacion = (saldo_cierre - saldo_inicio).quantize(Decimal("0.01"))
            if saldo_inicio > Decimal("0.00"):
                variacion_pct = ((variacion / saldo_inicio) * Decimal("100.00")).quantize(Decimal("0.01"))

        return {
            "saldo_cierre": saldo_cierre,
            "saldo_inicio": saldo_inicio,
            "variacion": variacion,
            "variacion_pct": variacion_pct,
            "tiene_datos_periodo": tiene_datos_periodo,
            "tiene_arrastre": tiene_arrastre,
        }

    @staticmethod
    def _construir_distribucion_gastos_real(gastos_qs: QuerySet[Gasto]) -> List[Dict[str, Any]]:
        """Construye la distribución real de gastos por categoría sin duplicar compras de tarjeta.

        Incluye todas las categorías reales (DOMICILIADO, EFECTIVO y desgloses TARJETA) más el
        resto no desglosado de la liquidación de tarjeta: max(0, liquidación - desglose).
        """
        total_liquidacion = gastos_qs.filter(
            medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA
        ).aggregate(total=Coalesce(Sum("monto"), Decimal("0.00"), output_field=DecimalField()))["total"]

        total_desglose = gastos_qs.filter(
            medio_pago=Gasto.MedioPago.TARJETA
        ).aggregate(total=Coalesce(Sum("monto"), Decimal("0.00"), output_field=DecimalField()))["total"]

        categorias_qs = (
            gastos_qs.exclude(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)
            .values("elemento__categoria_id", "elemento__categoria__nombre", "elemento__categoria__color")
            .annotate(total=Sum("monto"))
        )

        items: List[Dict[str, Any]] = []
        for item in categorias_qs:
            if item["total"] and item["total"] > Decimal("0.00"):
                items.append({
                    "nombre": item["elemento__categoria__nombre"] or "Varios",
                    "color": item["elemento__categoria__color"] or "#3BB8DB",
                    "total": item["total"],
                })

        resto_tarjeta = max(Decimal("0.00"), total_liquidacion - total_desglose)
        if resto_tarjeta > Decimal("0.00"):
            cat_tarjeta_color = (
                gastos_qs.filter(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)
                .exclude(elemento__categoria__color__isnull=True)
                .values_list("elemento__categoria__color", flat=True)
                .first()
                or "#53EAFD"
            )
            nombre_resto = (
                "Tarjetas (sin desglosar)"
                if total_desglose > Decimal("0.00")
                else "Tarjetas de Crédito"
            )
            items.append({
                "nombre": nombre_resto,
                "color": cat_tarjeta_color,
                "total": resto_tarjeta,
            })

        items.sort(key=lambda x: x["total"], reverse=True)
        return items

    @staticmethod
    def _calcular_periodo_anterior(fecha_inicio: date, fecha_fin: date) -> Tuple[date, date]:
        """Calcula el periodo anterior exacto (año completo o mes calendario)."""
        if (
            fecha_inicio.month == 1
            and fecha_inicio.day == 1
            and fecha_fin == date(fecha_inicio.year + 1, 1, 1)
        ):
            return date(fecha_inicio.year - 1, 1, 1), fecha_inicio

        siguiente_mes = (
            date(fecha_inicio.year + 1, 1, 1)
            if fecha_inicio.month == 12
            else date(fecha_inicio.year, fecha_inicio.month + 1, 1)
        )
        if fecha_inicio.day == 1 and fecha_fin == siguiente_mes:
            if fecha_inicio.month == 1:
                return date(fecha_inicio.year - 1, 12, 1), fecha_inicio
            return date(fecha_inicio.year, fecha_inicio.month - 1, 1), fecha_inicio

        return fecha_inicio - (fecha_fin - fecha_inicio), fecha_inicio

    @classmethod
    def calcular_kpis(
        cls,
        fecha_inicio: date,
        fecha_fin: date,
        usuario_id: Optional[int] = None,
        saldos_por_mes: Optional[Dict[Tuple[int, int], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Calcula los indicadores clave de rendimiento (KPIs) para el periodo seleccionado."""
        filtro_ingresos = Q(fecha__gte=fecha_inicio, fecha__lt=fecha_fin)
        filtro_gastos = Q(fecha__gte=fecha_inicio, fecha__lt=fecha_fin)

        if usuario_id:
            filtro_ingresos &= Q(usuario_id=usuario_id)
            filtro_gastos &= Q(usuario_id=usuario_id)

        total_ingresos = Ingreso.objects.filter(filtro_ingresos).aggregate(
            total=Coalesce(Sum("monto"), Decimal("0.00"), output_field=DecimalField())
        )["total"]

        # Totales de gastos del periodo en una sola consulta condicional
        gastos_agg = Gasto.objects.filter(filtro_gastos).aggregate(
            total_computables=Coalesce(
                Sum("monto", filter=~Q(medio_pago=Gasto.MedioPago.TARJETA)),
                Decimal("0.00"),
                output_field=DecimalField(),
            ),
            total_tarjetas=Coalesce(
                Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)),
                Decimal("0.00"),
                output_field=DecimalField(),
            ),
            total_desglose=Coalesce(
                Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.TARJETA)),
                Decimal("0.00"),
                output_field=DecimalField(),
            ),
        )
        total_gastos = gastos_agg["total_computables"]
        total_tarjetas = gastos_agg["total_tarjetas"]
        total_desglose_tarjeta = gastos_agg["total_desglose"]
        resto_tarjeta_sin_desglosar = max(Decimal("0.00"), total_tarjetas - total_desglose_tarjeta)

        balance_operativo = total_ingresos - total_gastos
        ratio_balance = (
            ((balance_operativo / total_ingresos) * Decimal("100.00")).quantize(Decimal("0.01"))
            if total_ingresos > Decimal("0.00")
            else Decimal("0.00")
        )

        # Transferencias internas a/desde cuentas de ahorro en el periodo
        filtro_transf = Q(fecha__gte=fecha_inicio, fecha__lt=fecha_fin)
        if usuario_id:
            filtro_transf &= Q(usuario_id=usuario_id)

        transf_agrup = (
            TransferenciaAhorro.objects.filter(filtro_transf)
            .values("tipo")
            .annotate(total=Coalesce(Sum("monto"), Decimal("0.00"), output_field=DecimalField()))
        )
        transf_por_tipo = {row["tipo"]: row["total"] for row in transf_agrup}
        total_aportaciones = transf_por_tipo.get(TransferenciaAhorro.Tipo.APORTACION, Decimal("0.00"))
        total_retiradas = transf_por_tipo.get(TransferenciaAhorro.Tipo.RETIRADA, Decimal("0.00"))
        transferencias_netas = (total_aportaciones - total_retiradas).quantize(Decimal("0.01"))
        variacion_cuenta_corriente = (balance_operativo - transferencias_netas).quantize(Decimal("0.01"))

        # Ahorro real consolidado desde Cuentas de Ahorro (RegistroSaldoMensual)
        if saldos_por_mes is None:
            saldos_por_mes = cls._calcular_saldos_consolidados_por_mes(usuario_id)
        resumen_ahorro = cls._resumen_ahorro_periodo(fecha_inicio, fecha_fin, saldos_por_mes)
        ahorro_total_cuentas = resumen_ahorro["saldo_cierre"]
        variacion_ahorro_cuentas = resumen_ahorro["variacion"]
        variacion_ahorro_pct = resumen_ahorro["variacion_pct"]
        ahorro_tiene_datos_periodo = resumen_ahorro["tiene_datos_periodo"]
        ahorro_tiene_arrastre = resumen_ahorro["tiene_arrastre"]
        rendimiento_ahorro = (
            (variacion_ahorro_cuentas - transferencias_netas).quantize(Decimal("0.01"))
            if ahorro_tiene_datos_periodo
            else Decimal("0.00")
        )
        ratio_ahorro_real = (
            ((variacion_ahorro_cuentas / total_ingresos) * Decimal("100.00")).quantize(Decimal("0.01"))
            if total_ingresos > Decimal("0.00")
            else Decimal("0.00")
        )

        # Comparativa con el periodo anterior exacto
        prev_inicio, prev_fin = cls._calcular_periodo_anterior(fecha_inicio, fecha_fin)

        filtro_prev_ing = Q(fecha__gte=prev_inicio, fecha__lt=prev_fin)
        filtro_prev_gas = Q(fecha__gte=prev_inicio, fecha__lt=prev_fin)
        if usuario_id:
            filtro_prev_ing &= Q(usuario_id=usuario_id)
            filtro_prev_gas &= Q(usuario_id=usuario_id)

        prev_ingresos = Ingreso.objects.filter(filtro_prev_ing).aggregate(
            total=Coalesce(Sum("monto"), Decimal("0.00"), output_field=DecimalField())
        )["total"]
        prev_gastos_agg = Gasto.objects.filter(filtro_prev_gas).aggregate(
            total_computables=Coalesce(
                Sum("monto", filter=~Q(medio_pago=Gasto.MedioPago.TARJETA)),
                Decimal("0.00"),
                output_field=DecimalField(),
            ),
            total_tarjetas=Coalesce(
                Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)),
                Decimal("0.00"),
                output_field=DecimalField(),
            ),
        )
        prev_gastos = prev_gastos_agg["total_computables"]
        prev_tarjetas = prev_gastos_agg["total_tarjetas"]
        prev_balance = prev_ingresos - prev_gastos

        def calc_variacion(actual: Decimal, previo: Decimal) -> Tuple[Decimal, str]:
            if previo > Decimal("0.00"):
                var = ((actual - previo) / previo) * Decimal("100.00")
                return var.quantize(Decimal("0.01")), "up" if var >= 0 else "down"
            elif actual > Decimal("0.00"):
                return Decimal("100.00"), "up"
            return Decimal("0.00"), "neutral"

        var_ingresos, dir_ingresos = calc_variacion(total_ingresos, prev_ingresos)
        var_gastos, dir_gastos = calc_variacion(total_gastos, prev_gastos)
        var_ahorro, dir_ahorro = calc_variacion(balance_operativo, prev_balance)
        var_tarjeta, dir_tarjeta = calc_variacion(total_tarjetas, prev_tarjetas)

        return {
            "total_ingresos": total_ingresos,
            "total_gastos": total_gastos,
            "ahorro_neto": balance_operativo,
            "ratio_ahorro": ratio_balance,
            "balance_operativo": balance_operativo,
            "ratio_balance": ratio_balance,
            "ahorro_total_cuentas": ahorro_total_cuentas,
            "variacion_ahorro_cuentas": variacion_ahorro_cuentas,
            "variacion_ahorro_pct": variacion_ahorro_pct,
            "ahorro_tiene_datos_periodo": ahorro_tiene_datos_periodo,
            "ahorro_tiene_arrastre": ahorro_tiene_arrastre,
            "ratio_ahorro_real": ratio_ahorro_real,
            "rendimiento_ahorro": rendimiento_ahorro,
            "variacion_cuenta_corriente": variacion_cuenta_corriente,
            "transferencias": {
                "aportaciones": total_aportaciones,
                "retiradas": total_retiradas,
                "neto": transferencias_netas,
            },
            "control_tarjeta": {
                "total_liquidacion": total_tarjetas,
                "total_desglosado": total_desglose_tarjeta,
                "resto_sin_desglosar": resto_tarjeta_sin_desglosar,
                "variacion": var_tarjeta,
                "direccion": dir_tarjeta,
            },
            "tendencias": {
                "ingresos": {"variacion": var_ingresos, "direccion": dir_ingresos},
                "gastos": {"variacion": var_gastos, "direccion": dir_gastos},
                "ahorro": {"variacion": var_ahorro, "direccion": dir_ahorro},
                "tarjeta": {"variacion": var_tarjeta, "direccion": dir_tarjeta},
            },
        }

    @classmethod
    def get_datos_graficos_anuales(
        cls,
        anio: int,
        usuario_id: Optional[int] = None,
        mes: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Genera las series de datos para los gráficos anuales: Ingresos vs Gastos y Distribución por Categoría."""
        inicio_anio = date(anio, 1, 1)
        fin_anio = date(anio + 1, 1, 1)

        filtro_ingresos = Q(fecha__gte=inicio_anio, fecha__lt=fin_anio)
        filtro_gastos = Q(fecha__gte=inicio_anio, fecha__lt=fin_anio)
        if usuario_id:
            filtro_ingresos &= Q(usuario_id=usuario_id)
            filtro_gastos &= Q(usuario_id=usuario_id)

        # Agrupación de ingresos por mes
        ingresos_por_mes_qs = (
            Ingreso.objects.filter(filtro_ingresos)
            .annotate(mes=TruncMonth("fecha"))
            .values("mes")
            .annotate(total=Sum("monto"))
            .order_by("mes")
        )
        dict_ingresos = {item["mes"].month: item["total"] for item in ingresos_por_mes_qs}

        # Agrupación de gastos computables por mes (excluye desglose de tarjeta)
        gastos_computables_filtro = filtro_gastos & ~Q(medio_pago=Gasto.MedioPago.TARJETA)
        gastos_por_mes_qs = (
            Gasto.objects.filter(gastos_computables_filtro)
            .annotate(mes=TruncMonth("fecha"))
            .values("mes")
            .annotate(total=Sum("monto"))
            .order_by("mes")
        )
        dict_gastos = {item["mes"].month: item["total"] for item in gastos_por_mes_qs}

        ingresos_series: List[float] = []
        gastos_series: List[float] = []
        ahorro_mensual_series: List[float] = []
        ahorro_acumulado_series: List[float] = []

        acumulado = Decimal("0.00")
        for m in range(1, 13):
            ing = dict_ingresos.get(m, Decimal("0.00"))
            gas = dict_gastos.get(m, Decimal("0.00"))
            neto = ing - gas
            acumulado += neto

            ingresos_series.append(float(ing))
            gastos_series.append(float(gas))
            ahorro_mensual_series.append(float(neto))
            ahorro_acumulado_series.append(float(acumulado))

        # Distribución real de gastos por categoría (respeta mes si se filtró, sin duplicar tarjetas)
        if mes:
            inicio_dist, fin_dist, _, _ = cls.get_periodo_fechas(anio, mes)
            filtro_dist = Q(fecha__gte=inicio_dist, fecha__lt=fin_dist)
            if usuario_id:
                filtro_dist &= Q(usuario_id=usuario_id)
        else:
            filtro_dist = filtro_gastos

        distribucion_items = cls._construir_distribucion_gastos_real(Gasto.objects.filter(filtro_dist))

        dist_labels: List[str] = [item["nombre"] for item in distribucion_items]
        dist_data: List[float] = [float(item["total"]) for item in distribucion_items]
        dist_colors: List[str] = [item["color"] for item in distribucion_items]

        return {
            "meses": cls.MESES_ABREV,
            "ingresos": ingresos_series,
            "gastos": gastos_series,
            "ahorro_mensual": ahorro_mensual_series,
            "ahorro_acumulado": ahorro_acumulado_series,
            "distribucion": {
                "labels": dist_labels,
                "data": dist_data,
                "colors": dist_colors,
            },
        }

    @classmethod
    def get_comparativa_anual(
        cls,
        usuario_id: Optional[int] = None,
        saldos_por_mes: Optional[Dict[Tuple[int, int], Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """Agrega por año ingresos, gastos, balance operativo, transferencias y ahorro real de cuentas de ahorro."""
        filtro_ing = Q()
        filtro_gas = Q()
        filtro_transf = Q()
        if usuario_id:
            filtro_ing = Q(usuario_id=usuario_id)
            filtro_gas = Q(usuario_id=usuario_id)
            filtro_transf = Q(usuario_id=usuario_id)

        anios = cls.get_anios_disponibles(usuario_id)
        hoy = timezone.localdate()

        # Saldos consolidados reales de cuentas de ahorro (con arrastre)
        if saldos_por_mes is None:
            saldos_por_mes = cls._calcular_saldos_consolidados_por_mes(usuario_id)

        # Ingresos totales por año
        ingresos_qs = (
            Ingreso.objects.filter(filtro_ing)
            .annotate(anio=ExtractYear("fecha"))
            .values("anio")
            .annotate(total=Sum("monto"))
        )
        ingresos_por_anio = {int(f["anio"]): f["total"] for f in ingresos_qs}

        # Transferencias de ahorro por año y tipo
        transf_qs = (
            TransferenciaAhorro.objects.filter(filtro_transf)
            .annotate(anio=ExtractYear("fecha"))
            .values("anio", "tipo")
            .annotate(total=Sum("monto"))
        )
        aportaciones_por_anio: Dict[int, Decimal] = defaultdict(Decimal)
        retiradas_por_anio: Dict[int, Decimal] = defaultdict(Decimal)
        for f in transf_qs:
            anio_t = int(f["anio"])
            if f["tipo"] == TransferenciaAhorro.Tipo.APORTACION:
                aportaciones_por_anio[anio_t] += f["total"]
            else:
                retiradas_por_anio[anio_t] += f["total"]

        # Gastos por año y categoría para la tabla (desglose completo, incluyendo pagos con tarjeta)
        gastos_qs = (
            Gasto.objects.filter(
                filtro_gas,
                elemento__categoria__tipo__in=[Categoria.Tipo.GASTO, Categoria.Tipo.ESPECIAL_TARJETA],
            )
            .annotate(anio=ExtractYear("fecha"))
            .values("anio", "elemento__categoria_id", "elemento__categoria__nombre", "elemento__categoria__color")
            .annotate(total=Sum("monto"))
        )

        # Totales reales de gastos, liquidaciones y desgloses de tarjeta por año en una sola consulta
        gastos_anio_agg_qs = (
            Gasto.objects.filter(filtro_gas)
            .annotate(anio=ExtractYear("fecha"))
            .values("anio")
            .annotate(
                total_computables=Coalesce(
                    Sum("monto", filter=~Q(medio_pago=Gasto.MedioPago.TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
                total_liq=Coalesce(
                    Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
                total_desg=Coalesce(
                    Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
            )
        )
        gastos_por_anio: Dict[int, Decimal] = {}
        liq_por_anio: Dict[int, Decimal] = {}
        desg_por_anio: Dict[int, Decimal] = {}
        for f in gastos_anio_agg_qs:
            anio_g = int(f["anio"])
            gastos_por_anio[anio_g] = f["total_computables"]
            liq_por_anio[anio_g] = f["total_liq"]
            desg_por_anio[anio_g] = f["total_desg"]

        gastos_por_cat: Dict[int, Dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        categorias_info: Dict[int, Dict[str, str]] = {}
        for f in gastos_qs:
            cid = f["elemento__categoria_id"]
            anio = int(f["anio"])
            categorias_info[cid] = {
                "nombre": f["elemento__categoria__nombre"] or "Varios",
                "color": f["elemento__categoria__color"] or "#3BB8DB",
            }
            gastos_por_cat[cid][anio] = f["total"]

        # Categorías ordenadas por su total histórico (mayor a menor) para la tabla
        total_historico = {
            cid: sum(gastos_por_cat[cid].values(), Decimal("0.00"))
            for cid in gastos_por_cat
        }
        categorias_orden = sorted(total_historico, key=lambda cid: total_historico[cid], reverse=True)

        # Categorías sin doble conteo de tarjeta para la gráfica apilada (chartCategoriasAnual)
        gastos_no_liq_qs = (
            Gasto.objects.filter(filtro_gas)
            .exclude(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)
            .annotate(anio=ExtractYear("fecha"))
            .values("anio", "elemento__categoria_id", "elemento__categoria__nombre", "elemento__categoria__color")
            .annotate(total=Sum("monto"))
        )
        gastos_graf_por_cat: Dict[Any, Dict[int, Decimal]] = defaultdict(lambda: defaultdict(Decimal))
        categorias_graf_info: Dict[Any, Dict[str, str]] = {}
        for f in gastos_no_liq_qs:
            cid = f["elemento__categoria_id"] or "__VARIOS__"
            anio_g = int(f["anio"])
            categorias_graf_info[cid] = {
                "nombre": f["elemento__categoria__nombre"] or "Varios",
                "color": f["elemento__categoria__color"] or "#3BB8DB",
            }
            gastos_graf_por_cat[cid][anio_g] += f["total"]

        color_tarjeta = (
            Gasto.objects.filter(filtro_gas, medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)
            .exclude(elemento__categoria__color__isnull=True)
            .values_list("elemento__categoria__color", flat=True)
            .first()
            or "#53EAFD"
        )
        hay_desglose_tarjeta = any(v > Decimal("0.00") for v in desg_por_anio.values())
        for anio in anios:
            resto = max(Decimal("0.00"), liq_por_anio.get(anio, Decimal("0.00")) - desg_por_anio.get(anio, Decimal("0.00")))
            if resto > Decimal("0.00"):
                categorias_graf_info["__TARJETA_RESTO__"] = {
                    "nombre": "Tarjetas (sin desglosar)" if hay_desglose_tarjeta else "Tarjetas de Crédito",
                    "color": color_tarjeta,
                }
                gastos_graf_por_cat["__TARJETA_RESTO__"][anio] = resto

        total_hist_graf = {
            cid: sum(gastos_graf_por_cat[cid].values(), Decimal("0.00"))
            for cid in gastos_graf_por_cat
        }
        categorias_graf_orden = sorted(
            [cid for cid, tot in total_hist_graf.items() if tot > Decimal("0.00")],
            key=lambda cid: total_hist_graf[cid],
            reverse=True,
        )

        filas = []
        for anio in anios:
            total_ing = ingresos_por_anio.get(anio, Decimal("0.00"))
            total_gas = gastos_por_anio.get(anio, Decimal("0.00"))
            balance = total_ing - total_gas
            ratio_balance = (
                ((balance / total_ing) * Decimal("100.00")).quantize(Decimal("0.01"))
                if total_ing > Decimal("0.00")
                else Decimal("0.00")
            )

            aport = aportaciones_por_anio.get(anio, Decimal("0.00"))
            retir = retiradas_por_anio.get(anio, Decimal("0.00"))
            transf_netas = (aport - retir).quantize(Decimal("0.01"))

            res_aho = cls._resumen_ahorro_periodo(date(anio, 1, 1), date(anio + 1, 1, 1), saldos_por_mes)
            ahorro_cierre = res_aho["saldo_cierre"] if res_aho["tiene_datos_periodo"] else Decimal("0.00")
            ahorro_variacion = res_aho["variacion"]
            rendimiento = (
                (ahorro_variacion - transf_netas).quantize(Decimal("0.01"))
                if res_aho["tiene_datos_periodo"]
                else Decimal("0.00")
            )
            ratio_ahorro = (
                ((ahorro_variacion / total_ing) * Decimal("100.00")).quantize(Decimal("0.01"))
                if total_ing > Decimal("0.00")
                else Decimal("0.00")
            )
            es_parcial = bool(anio > hoy.year or (anio == hoy.year and hoy.month < 12))

            filas.append({
                "anio": anio,
                "ingresos": total_ing,
                "gastos": total_gas,
                "balance": balance,
                "ratio_balance": ratio_balance,
                "aportaciones": aport,
                "retiradas": retir,
                "transferencias_netas": transf_netas,
                "ahorro": ahorro_cierre,
                "ahorro_tiene_datos": res_aho["tiene_datos_periodo"],
                "ahorro_tiene_arrastre": res_aho["tiene_arrastre"],
                "ahorro_variacion": ahorro_variacion,
                "rendimiento_ahorro": rendimiento,
                "ratio_ahorro": ratio_ahorro,
                "es_parcial": es_parcial,
                "categorias": {
                    cid: gastos_por_cat[cid].get(anio, Decimal("0.00"))
                    for cid in categorias_orden
                },
            })

        return {
            "anios": anios,
            "filas": filas,
            "filas_por_anio": {f["anio"]: f for f in filas},
            "tiene_anios_parciales": any(f["es_parcial"] for f in filas),
            "categorias": [
                {
                    "id": cid,
                    "nombre": categorias_info[cid]["nombre"],
                    "color": categorias_info[cid]["color"],
                }
                for cid in categorias_orden
            ],
            "graficos": {
                "anios": anios,
                "es_parcial": [f["es_parcial"] for f in filas],
                "ingresos": [float(f["ingresos"]) for f in filas],
                "gastos": [float(f["gastos"]) for f in filas],
                "balance": [float(f["balance"]) for f in filas],
                "ahorro": [float(f["ahorro"]) for f in filas],
                "ahorro_variacion": [float(f["ahorro_variacion"]) for f in filas],
                "transferencias_netas": [float(f["transferencias_netas"]) for f in filas],
                "categorias": {
                    "labels": [categorias_graf_info[cid]["nombre"] for cid in categorias_graf_orden],
                    "colors": [categorias_graf_info[cid]["color"] for cid in categorias_graf_orden],
                    "por_anio": {
                        str(anio): [float(gastos_graf_por_cat[cid].get(anio, Decimal("0.00"))) for cid in categorias_graf_orden]
                        for anio in anios
                    },
                },
            },
        }

    @classmethod
    def get_resumen_cuentas_anual(
        cls,
        anio: int,
        usuario_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Calcula la matriz completa anual (12 meses) de ingresos y gastos organizados por categorías y elementos."""
        inicio_anio = date(anio, 1, 1)
        fin_anio = date(anio + 1, 1, 1)

        def _agregados_por_elemento_mes(modelo) -> Dict[int, Dict[int, Tuple[Decimal, int]]]:
            """Agrupa en SQL los importes por elemento y mes: {elemento_id: {mes: (total, count)}}."""
            qs = modelo.objects.filter(fecha__gte=inicio_anio, fecha__lt=fin_anio)
            if usuario_id:
                qs = qs.filter(usuario_id=usuario_id)
            filas = (
                qs.exclude(elemento_id__isnull=True)
                .values("elemento_id")
                .annotate(mes=TruncMonth("fecha"))
                .values("elemento_id", "mes")
                .annotate(total=Sum("monto"), count=Count("id"))
            )
            agregados: Dict[int, Dict[int, Tuple[Decimal, int]]] = {}
            for fila in filas:
                agregados.setdefault(fila["elemento_id"], {})[fila["mes"].month] = (
                    fila["total"],
                    fila["count"],
                )
            return agregados

        def _construir_desglose(categorias_qs, agregados):
            desglose = []
            totales_mes = [Decimal("0.00")] * 12
            total_anual = Decimal("0.00")

            for cat in categorias_qs:
                elementos_data = []
                totales_mes_cat = [Decimal("0.00")] * 12
                total_anual_cat = Decimal("0.00")

                for elem in cat.elementos.all():
                    meses_elem = []
                    total_anual_elem = Decimal("0.00")
                    por_mes = agregados.get(elem.id, {})

                    for m in range(1, 13):
                        total_m, count_m = por_mes.get(m, (Decimal("0.00"), 0))
                        meses_elem.append({"mes": m, "total": total_m, "count": count_m})

                        total_anual_elem += total_m
                        totales_mes_cat[m - 1] += total_m
                        totales_mes[m - 1] += total_m

                    total_anual_cat += total_anual_elem
                    total_anual += total_anual_elem

                    elementos_data.append({
                        "elemento": elem,
                        "meses": meses_elem,
                        "total_anual": total_anual_elem,
                        "tiene_apuntes": total_anual_elem > Decimal("0.00"),
                    })

                desglose.append({
                    "categoria": cat,
                    "elementos": elementos_data,
                    "totales_meses": totales_mes_cat,
                    "total_anual": total_anual_cat,
                    "tiene_apuntes": total_anual_cat > Decimal("0.00"),
                })

            return desglose, totales_mes, total_anual

        # 1. Ingresos
        categorias_ingreso_qs = (
            Categoria.objects.filter(tipo=Categoria.Tipo.INGRESO)
            .prefetch_related("elementos")
            .order_by("nombre")
        )
        desglose_ingresos, totales_ingresos_mes, total_anual_ingresos = _construir_desglose(
            categorias_ingreso_qs,
            _agregados_por_elemento_mes(Ingreso),
        )

        # 2. Gastos por categoría y elemento (desglose visual completo)
        desglose_gastos, _, _ = _construir_desglose(
            cls.get_categorias_gasto_queryset(),
            _agregados_por_elemento_mes(Gasto),
        )

        # 2.1 Totales globales de gastos y tarjetas mes a mes en una sola consulta condicional
        totales_gastos_mes = [Decimal("0.00")] * 12
        totales_liq_tarjeta_mes = [Decimal("0.00")] * 12
        totales_desg_tarjeta_mes = [Decimal("0.00")] * 12
        qs_gastos_anio = Gasto.objects.filter(fecha__gte=inicio_anio, fecha__lt=fin_anio)
        if usuario_id:
            qs_gastos_anio = qs_gastos_anio.filter(usuario_id=usuario_id)

        agrup_gastos_mes = (
            qs_gastos_anio.annotate(mes=TruncMonth("fecha"))
            .values("mes")
            .annotate(
                total_computables=Coalesce(
                    Sum("monto", filter=~Q(medio_pago=Gasto.MedioPago.TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
                total_liq=Coalesce(
                    Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
                total_desg=Coalesce(
                    Sum("monto", filter=Q(medio_pago=Gasto.MedioPago.TARJETA)),
                    Decimal("0.00"),
                    output_field=DecimalField(),
                ),
            )
        )
        for fila in agrup_gastos_mes:
            idx = fila["mes"].month - 1
            totales_gastos_mes[idx] = fila["total_computables"]
            totales_liq_tarjeta_mes[idx] = fila["total_liq"]
            totales_desg_tarjeta_mes[idx] = fila["total_desg"]
        total_anual_gastos = sum(totales_gastos_mes, Decimal("0.00"))

        totales_resto_tarjeta_mes = [
            max(Decimal("0.00"), liq - desg)
            for liq, desg in zip(totales_liq_tarjeta_mes, totales_desg_tarjeta_mes)
        ]

        total_anual_liq_tarjeta = sum(totales_liq_tarjeta_mes, Decimal("0.00"))
        total_anual_desg_tarjeta = sum(totales_desg_tarjeta_mes, Decimal("0.00"))
        total_anual_resto_tarjeta = max(Decimal("0.00"), total_anual_liq_tarjeta - total_anual_desg_tarjeta)

        # 2.3 Transferencias a/desde cuentas de ahorro en el año
        qs_transf = TransferenciaAhorro.objects.filter(fecha__gte=inicio_anio, fecha__lt=fin_anio)
        if usuario_id:
            qs_transf = qs_transf.filter(usuario_id=usuario_id)

        totales_aportaciones_mes = [Decimal("0.00")] * 12
        totales_retiradas_mes = [Decimal("0.00")] * 12
        for f in qs_transf.annotate(mes=TruncMonth("fecha")).values("mes", "tipo").annotate(total=Sum("monto")):
            idx = f["mes"].month - 1
            if f["tipo"] == TransferenciaAhorro.Tipo.APORTACION:
                totales_aportaciones_mes[idx] += f["total"]
            else:
                totales_retiradas_mes[idx] += f["total"]

        totales_transferencias_mes = [
            (ap - ret).quantize(Decimal("0.01"))
            for ap, ret in zip(totales_aportaciones_mes, totales_retiradas_mes)
        ]
        total_anual_aportaciones = sum(totales_aportaciones_mes, Decimal("0.00"))
        total_anual_retiradas = sum(totales_retiradas_mes, Decimal("0.00"))
        total_anual_transferencias = (total_anual_aportaciones - total_anual_retiradas).quantize(Decimal("0.01"))

        # 3. Totales globales mes a mes
        resumen_global_meses = []
        for m in range(1, 13):
            ing_m = totales_ingresos_mes[m - 1]
            gas_m = totales_gastos_mes[m - 1]
            bal_m = ing_m - gas_m
            transf_m = totales_transferencias_mes[m - 1]
            resumen_global_meses.append({
                "mes": m,
                "nombre": cls.MESES_ABREV[m - 1],
                "ingresos": ing_m,
                "gastos": gas_m,
                "balance": bal_m,
                "transferencias_netas": transf_m,
                "flujo_caja": (bal_m - transf_m).quantize(Decimal("0.01")),
            })

        balance_anual = total_anual_ingresos - total_anual_gastos
        flujo_caja_anual = (balance_anual - total_anual_transferencias).quantize(Decimal("0.01"))
        ratio_ahorro_anual = (
            ((balance_anual / total_anual_ingresos) * Decimal("100.00")).quantize(Decimal("0.01"))
            if total_anual_ingresos > Decimal("0.00")
            else Decimal("0.00")
        )

        hoy = timezone.localdate()
        es_anio_actual = bool(anio == hoy.year)
        mes_actual = hoy.month

        return {
            "anio": anio,
            "mes_actual": mes_actual,
            "es_anio_actual": es_anio_actual,
            "meses_abrev": cls.MESES_ABREV,
            "meses_nombres": cls.MESES_NOMBRES,
            "desglose_ingresos": desglose_ingresos,
            "desglose_gastos": desglose_gastos,
            "totales_ingresos_mes": totales_ingresos_mes,
            "totales_gastos_mes": totales_gastos_mes,
            "resumen_global_meses": resumen_global_meses,
            "total_anual_ingresos": total_anual_ingresos,
            "total_anual_gastos": total_anual_gastos,
            "balance_anual": balance_anual,
            "flujo_caja_anual": flujo_caja_anual,
            "ratio_ahorro_anual": ratio_ahorro_anual,
            "totales_liq_tarjeta_mes": totales_liq_tarjeta_mes,
            "totales_desg_tarjeta_mes": totales_desg_tarjeta_mes,
            "totales_resto_tarjeta_mes": totales_resto_tarjeta_mes,
            "total_anual_liq_tarjeta": total_anual_liq_tarjeta,
            "total_anual_desg_tarjeta": total_anual_desg_tarjeta,
            "total_anual_resto_tarjeta": total_anual_resto_tarjeta,
            "totales_transferencias_mes": totales_transferencias_mes,
            "total_anual_aportaciones": total_anual_aportaciones,
            "total_anual_retiradas": total_anual_retiradas,
            "total_anual_transferencias": total_anual_transferencias,
        }

    @classmethod
    def get_resumen_ahorros_anual(
        cls,
        anio: int,
        usuario_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Calcula la matriz de saldos mensuales, totales, evoluciones y métricas para las cuentas de ahorro."""
        hoy = timezone.localdate()

        filtro_cuenta = Q(activo=True)
        if usuario_id:
            filtro_cuenta &= Q(usuario_id=usuario_id)

        cuentas_qs = CuentaAhorro.objects.filter(filtro_cuenta).order_by("nombre")
        cuentas = list(cuentas_qs)

        # Carga masiva de saldos en una sola query para evitar consultas N+1
        saldos_por_cuenta: Dict[int, List["RegistroSaldoMensual"]] = defaultdict(list)
        for reg in RegistroSaldoMensual.objects.filter(cuenta__in=cuentas_qs).order_by("anio", "mes"):
            saldos_por_cuenta[reg.cuenta_id].append(reg)

        filas_cuentas = []
        totales_meses: List[Optional[Decimal]] = [None] * 12
        series_chart_cuentas = []

        total_ahorro_actual = Decimal("0.00")
        total_meta_ahorro = Decimal("0.00")
        tiene_metas = False

        distribucion_labels = []
        distribucion_data = []
        distribucion_colors = []

        for cuenta in cuentas:
            saldos_cuenta = saldos_por_cuenta.get(cuenta.id, [])
            saldos_anio = {s.mes: s for s in saldos_cuenta if s.anio == anio}
            previos = [s for s in saldos_cuenta if s.anio < anio]

            # Saldo a cierre de año anterior para calcular variación
            saldo_anterior_cierre = next((s for s in saldos_cuenta if s.anio == anio - 1 and s.mes == 12), None)
            if not saldo_anterior_cierre and previos:
                saldo_anterior_cierre = previos[-1]  # lista ordenada por (anio, mes)

            meses_datos = []
            datos_grafico_cuenta: List[Optional[float]] = []
            ultimo_saldo_cuenta: Optional[Decimal] = None
            primer_saldo_cuenta: Optional[Decimal] = saldo_anterior_cierre.saldo if saldo_anterior_cierre else None

            for m in range(1, 13):
                reg = saldos_anio.get(m)
                val_saldo = reg.saldo if reg else None
                notas = reg.notas if reg else ""
                reg_id = reg.id if reg else None

                meses_datos.append({
                    "mes": m,
                    "saldo": val_saldo,
                    "notas": notas,
                    "id": reg_id,
                })

                if val_saldo is not None:
                    ultimo_saldo_cuenta = val_saldo
                    if primer_saldo_cuenta is None:
                        primer_saldo_cuenta = val_saldo
                    # Sumar al total del mes
                    if totales_meses[m - 1] is None:
                        totales_meses[m - 1] = val_saldo
                    else:
                        totales_meses[m - 1] += val_saldo
                    datos_grafico_cuenta.append(float(val_saldo))
                else:
                    datos_grafico_cuenta.append(None)

            # Variación anual de esta cuenta
            variacion_cuenta_imp = Decimal("0.00")
            variacion_cuenta_pct = Decimal("0.00")
            if ultimo_saldo_cuenta is not None and primer_saldo_cuenta is not None:
                variacion_cuenta_imp = (ultimo_saldo_cuenta - primer_saldo_cuenta).quantize(Decimal("0.01"))
                if primer_saldo_cuenta > Decimal("0.00"):
                    variacion_cuenta_pct = (((ultimo_saldo_cuenta - primer_saldo_cuenta) / primer_saldo_cuenta) * Decimal("100.00")).quantize(Decimal("0.01"))

            # Último saldo absoluto general de la cuenta
            ultimo_absoluto = saldos_cuenta[-1] if saldos_cuenta else None
            saldo_act = ultimo_absoluto.saldo if ultimo_absoluto else Decimal("0.00")
            total_ahorro_actual += saldo_act

            if cuenta.objetivo_monto:
                total_meta_ahorro += cuenta.objetivo_monto
                tiene_metas = True

            if saldo_act > Decimal("0.00"):
                distribucion_labels.append(cuenta.nombre)
                distribucion_data.append(float(saldo_act))
                distribucion_colors.append(cuenta.color)

            porcentaje_meta_cuenta: Optional[Decimal] = None
            porcentaje_meta_barra: Decimal = Decimal("0.0")
            if cuenta.objetivo_monto and cuenta.objetivo_monto > Decimal("0.00"):
                porcentaje_meta_cuenta = (
                    (saldo_act / cuenta.objetivo_monto) * Decimal("100.00")
                ).quantize(Decimal("0.1"))
                porcentaje_meta_barra = min(porcentaje_meta_cuenta, Decimal("100.0"))

            filas_cuentas.append({
                "cuenta": cuenta,
                "meses": meses_datos,
                "saldo_actual": saldo_act,
                "ultimo_saldo_anio": ultimo_saldo_cuenta,
                "variacion_importe": variacion_cuenta_imp,
                "variacion_porcentaje": variacion_cuenta_pct,
                "porcentaje_meta": porcentaje_meta_cuenta,
                "porcentaje_meta_barra": porcentaje_meta_barra,
            })

            series_chart_cuentas.append({
                "nombre": cuenta.nombre,
                "color": cuenta.color,
                "icono": cuenta.icono,
                "datos": datos_grafico_cuenta,
            })

        # Saldos consolidados con arrastre (misma regla que Dashboard)
        saldos_consolidados_por_mes = cls._calcular_saldos_consolidados_por_mes(usuario_id)

        # Cálculo de variaciones mes a mes en los totales (con arrastre cuando falta una cuenta en un mes)
        totales_meses_data = []
        evolucion_total_chart: List[Optional[float]] = []
        prev_total_m: Optional[Decimal] = None
        # Referencia del cierre del año anterior para la variación de enero
        anteriores_anio = sorted(k for k in saldos_consolidados_por_mes if k[0] < anio)
        if anteriores_anio:
            prev_total_m = saldos_consolidados_por_mes[anteriores_anio[-1]]["total"]

        ultimo_total_registrado: Optional[Decimal] = None
        penultimo_total_registrado: Optional[Decimal] = prev_total_m

        for m_idx in range(12):
            mes_num = m_idx + 1
            info_mes = saldos_consolidados_por_mes.get((anio, mes_num))
            tot_val = info_mes["total"] if info_mes is not None else None
            tiene_arrastre_m = info_mes["tiene_arrastre"] if info_mes is not None else False
            var_m = Decimal("0.00")
            if tot_val is not None:
                if prev_total_m is not None:
                    var_m = (tot_val - prev_total_m).quantize(Decimal("0.01"))
                penultimo_total_registrado = prev_total_m
                ultimo_total_registrado = tot_val
                prev_total_m = tot_val
                evolucion_total_chart.append(float(tot_val))
            else:
                evolucion_total_chart.append(None)

            totales_meses_data.append({
                "mes": mes_num,
                "total": tot_val,
                "variacion_mes": var_m,
                "tiene_arrastre": tiene_arrastre_m,
            })

        # Variación del último mes registrado
        var_ultimo_mes_imp = Decimal("0.00")
        var_ultimo_mes_pct = Decimal("0.00")
        if ultimo_total_registrado is not None and penultimo_total_registrado is not None:
            var_ultimo_mes_imp = (ultimo_total_registrado - penultimo_total_registrado).quantize(Decimal("0.01"))
            if penultimo_total_registrado > Decimal("0.00"):
                var_ultimo_mes_pct = (((ultimo_total_registrado - penultimo_total_registrado) / penultimo_total_registrado) * Decimal("100.00")).quantize(Decimal("0.01"))

        # Crecimiento acumulado en el año (compara contra cierre del año anterior si existe, o primer mes del año)
        res_periodo_anio = cls._resumen_ahorro_periodo(
            date(anio, 1, 1), date(anio + 1, 1, 1), saldos_consolidados_por_mes
        )
        crecimiento_anio_imp = res_periodo_anio["variacion"]
        crecimiento_anio_pct = res_periodo_anio["variacion_pct"]

        # Transferencias registradas en el año
        filtro_transf_anio = Q(fecha__gte=date(anio, 1, 1), fecha__lt=date(anio + 1, 1, 1))
        if usuario_id:
            filtro_transf_anio &= Q(usuario_id=usuario_id)
        transferencias_anio = list(
            TransferenciaAhorro.objects.filter(filtro_transf_anio)
            .select_related("cuenta", "usuario")
            .order_by("-fecha", "-creado_en")
        )
        aportaciones_anio = sum(
            (t.monto for t in transferencias_anio if t.tipo == TransferenciaAhorro.Tipo.APORTACION),
            Decimal("0.00"),
        )
        retiradas_anio = sum(
            (t.monto for t in transferencias_anio if t.tipo == TransferenciaAhorro.Tipo.RETIRADA),
            Decimal("0.00"),
        )
        transferencias_netas_anio = (aportaciones_anio - retiradas_anio).quantize(Decimal("0.01"))
        rendimiento_anio = (
            (crecimiento_anio_imp - transferencias_netas_anio).quantize(Decimal("0.01"))
            if res_periodo_anio["tiene_datos_periodo"]
            else Decimal("0.00")
        )

        porcentaje_meta = (
            ((total_ahorro_actual / total_meta_ahorro) * Decimal("100.00")).quantize(Decimal("0.01"))
            if tiene_metas and total_meta_ahorro > Decimal("0.00")
            else None
        )

        # Datos para comparativa con año anterior
        totales_anio_anterior: List[Optional[float]] = [
            float(saldos_consolidados_por_mes[(anio - 1, m)]["total"])
            if (anio - 1, m) in saldos_consolidados_por_mes
            else None
            for m in range(1, 13)
        ]

        # Matriz transpuesta para la vista: cada mes como fila y una columna por cuenta
        totales_por_mes = {t["mes"]: t for t in totales_meses_data}
        matriz_por_mes = []
        for m in range(1, 13):
            total_mes = totales_por_mes.get(
                m, {"total": None, "variacion_mes": Decimal("0.00"), "tiene_arrastre": False}
            )
            matriz_por_mes.append({
                "mes": m,
                "abrev": cls.MESES_ABREV[m - 1],
                "nombre": cls.MESES_NOMBRES[m - 1],
                "cuentas": [
                    {
                        **fila["meses"][m - 1],
                        "cuenta_id": fila["cuenta"].id,
                        "cuenta_nombre": fila["cuenta"].nombre,
                    }
                    for fila in filas_cuentas
                ],
                "total": total_mes.get("total"),
                "variacion_mes": total_mes.get("variacion_mes", Decimal("0.00")),
                "tiene_arrastre": total_mes.get("tiene_arrastre", False),
            })

        return {
            "anio": anio,
            "meses_abrev": cls.MESES_ABREV,
            "meses_nombres": cls.MESES_NOMBRES,
            "meses_lista": list(enumerate(cls.MESES_NOMBRES, 1)),
            "filas_cuentas": filas_cuentas,
            "matriz_por_mes": matriz_por_mes,
            "totales_meses": totales_meses_data,
            "transferencias": transferencias_anio,
            "transferencias_resumen": {
                "aportaciones": aportaciones_anio,
                "retiradas": retiradas_anio,
                "neto": transferencias_netas_anio,
                "rendimiento": rendimiento_anio,
            },
            "kpis": {
                "total_ahorro_actual": total_ahorro_actual,
                "total_meta_ahorro": total_meta_ahorro,
                "porcentaje_meta": porcentaje_meta,
                "crecimiento_anio_importe": crecimiento_anio_imp,
                "crecimiento_anio_porcentaje": crecimiento_anio_pct,
                "aportacion_ultimo_mes_importe": var_ultimo_mes_imp,
                "aportacion_ultimo_mes_porcentaje": var_ultimo_mes_pct,
                "aportaciones_anio": aportaciones_anio,
                "retiradas_anio": retiradas_anio,
                "transferencias_netas_anio": transferencias_netas_anio,
                "rendimiento_anio": rendimiento_anio,
                "num_cuentas": cuentas_qs.count(),
            },
            "graficos": {
                "meses": cls.MESES_ABREV,
                "evolucion_total": evolucion_total_chart,
                "series_cuentas": series_chart_cuentas,
                "distribucion": {
                    "labels": distribucion_labels,
                    "data": distribucion_data,
                    "colors": distribucion_colors,
                },
                "comparativa": {
                    "anio_actual": anio,
                    "data_actual": evolucion_total_chart,
                    "anio_anterior": anio - 1,
                    "data_anterior": totales_anio_anterior,
                },
            },
        }

    @classmethod
    def buscar_movimientos(
        cls,
        anio: Optional[int] = None,
        mes: Optional[int] = None,
        tipo: str = "TODOS",
        categoria_id: Optional[int] = None,
        elemento_id: Optional[int] = None,
        medio_pago: str = "",
        busqueda: str = "",
    ) -> Dict[str, Any]:
        """Consulta unificada y filtrable de ingresos, gastos y transferencias con totales."""
        filtro_fecha = Q()
        if anio:
            inicio, fin, _, _ = cls.get_periodo_fechas(anio, mes)
            filtro_fecha = Q(fecha__gte=inicio, fecha__lt=fin)
        elif mes:
            filtro_fecha = Q(fecha__month=mes)

        movimientos: List[Dict[str, Any]] = []
        total_ingresos = Decimal("0.00")
        total_gastos = Decimal("0.00")
        total_gastos_tarjeta = Decimal("0.00")
        total_transferencias_neto = Decimal("0.00")

        incluir_ingresos = tipo in ("TODOS", "INGRESO") and not medio_pago
        incluir_gastos = tipo in ("TODOS", "GASTO")
        incluir_transferencias = (
            tipo in ("TODOS", "TRANSFERENCIA")
            and not categoria_id
            and not elemento_id
            and not medio_pago
        )

        if incluir_ingresos:
            qs_ing = Ingreso.objects.filter(filtro_fecha).select_related("elemento__categoria", "usuario")
            if categoria_id:
                qs_ing = qs_ing.filter(elemento__categoria_id=categoria_id)
            if elemento_id:
                qs_ing = qs_ing.filter(elemento_id=elemento_id)
            if busqueda:
                qs_ing = qs_ing.filter(
                    Q(descripcion__icontains=busqueda)
                    | Q(notas__icontains=busqueda)
                    | Q(elemento__nombre__icontains=busqueda)
                    | Q(elemento__categoria__nombre__icontains=busqueda)
                )
            for ing in qs_ing:
                elem_nom = ing.elemento.nombre if ing.elemento else (ing.descripcion or "Ingreso")
                cat_nom = ing.elemento.categoria.nombre if (ing.elemento and ing.elemento.categoria) else "Ingresos"
                cat_col = ing.elemento.categoria.color if (ing.elemento and ing.elemento.categoria) else "#3BB8DB"
                total_ingresos += ing.monto
                movimientos.append({
                    "id": ing.id,
                    "tipo": "INGRESO",
                    "fecha": ing.fecha,
                    "concepto": ing.descripcion or elem_nom,
                    "notas": ing.notas,
                    "elemento": elem_nom,
                    "categoria": cat_nom,
                    "categoria_color": cat_col,
                    "monto": ing.monto,
                    "medio_pago": "",
                    "medio_pago_display": "Ingreso",
                    "computa_en_total": True,
                    "usuario": ing.usuario.get_short_name() if ing.usuario else "-",
                    "es_positivo": True,
                    "edit_url": reverse("finanzas:ingreso_update", kwargs={"pk": ing.id}),
                    "delete_url": reverse("finanzas:ingreso_delete", kwargs={"pk": ing.id}),
                })

        if incluir_gastos:
            qs_gas = Gasto.objects.filter(filtro_fecha).select_related("elemento__categoria", "usuario")
            if categoria_id:
                qs_gas = qs_gas.filter(elemento__categoria_id=categoria_id)
            if elemento_id:
                qs_gas = qs_gas.filter(elemento_id=elemento_id)
            if medio_pago:
                qs_gas = qs_gas.filter(medio_pago=medio_pago)
            if busqueda:
                qs_gas = qs_gas.filter(
                    Q(concepto__icontains=busqueda)
                    | Q(notas__icontains=busqueda)
                    | Q(elemento__nombre__icontains=busqueda)
                    | Q(elemento__categoria__nombre__icontains=busqueda)
                )
            for gas in qs_gas:
                elem_nom = gas.elemento.nombre if gas.elemento else gas.concepto
                cat_nom = gas.elemento.categoria.nombre if (gas.elemento and gas.elemento.categoria) else "Gastos"
                cat_col = gas.elemento.categoria.color if (gas.elemento and gas.elemento.categoria) else "#015F78"
                if gas.computa_en_total:
                    total_gastos += gas.monto
                else:
                    total_gastos_tarjeta += gas.monto
                movimientos.append({
                    "id": gas.id,
                    "tipo": "GASTO",
                    "fecha": gas.fecha,
                    "concepto": gas.concepto,
                    "notas": gas.notas,
                    "elemento": elem_nom,
                    "categoria": cat_nom,
                    "categoria_color": cat_col,
                    "monto": gas.monto,
                    "medio_pago": gas.medio_pago,
                    "medio_pago_display": gas.get_medio_pago_display(),
                    "computa_en_total": gas.computa_en_total,
                    "usuario": gas.usuario.get_short_name() if gas.usuario else "-",
                    "es_positivo": False,
                    "edit_url": reverse("finanzas:gasto_update", kwargs={"pk": gas.id}),
                    "delete_url": reverse("finanzas:gasto_delete", kwargs={"pk": gas.id}),
                })

        if incluir_transferencias:
            qs_tr = TransferenciaAhorro.objects.filter(filtro_fecha).select_related("cuenta", "usuario")
            if busqueda:
                qs_tr = qs_tr.filter(
                    Q(concepto__icontains=busqueda)
                    | Q(notas__icontains=busqueda)
                    | Q(cuenta__nombre__icontains=busqueda)
                    | Q(cuenta__entidad__icontains=busqueda)
                )
            for tr in qs_tr:
                total_transferencias_neto += tr.monto_con_signo
                es_aportacion = tr.tipo == TransferenciaAhorro.Tipo.APORTACION
                movimientos.append({
                    "id": tr.id,
                    "tipo": "TRANSFERENCIA",
                    "subtipo_transferencia": tr.tipo,
                    "fecha": tr.fecha,
                    "concepto": tr.concepto or tr.get_tipo_display(),
                    "notas": tr.notas,
                    "elemento": tr.cuenta.entidad,
                    "categoria": tr.cuenta.nombre,
                    "categoria_color": tr.cuenta.color or "#10B981",
                    "monto": tr.monto,
                    "medio_pago": tr.tipo,
                    "medio_pago_display": tr.get_tipo_display(),
                    "computa_en_total": False,
                    "usuario": tr.usuario.get_short_name() if tr.usuario else "-",
                    "es_positivo": es_aportacion,
                    "edit_url": reverse("finanzas:transferencia_update", kwargs={"pk": tr.id}),
                    "delete_url": reverse("finanzas:transferencia_delete", kwargs={"pk": tr.id}),
                })

        movimientos.sort(key=lambda x: (x["fecha"], x["id"]), reverse=True)

        return {
            "movimientos": movimientos,
            "num_resultados": len(movimientos),
            "total_ingresos": total_ingresos,
            "total_gastos": total_gastos,
            "total_gastos_tarjeta": total_gastos_tarjeta,
            "total_transferencias_neto": total_transferencias_neto,
        }

    @classmethod
    def get_seguimiento_presupuestos(
        cls,
        anio: int,
        mes: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Compara el gasto real por categoría frente a los presupuestos definidos para el ejercicio."""
        presupuestos = list(
            PresupuestoCategoria.objects.filter(anio=anio)
            .select_related("categoria")
            .order_by("categoria__nombre")
        )
        cero = Decimal("0.00")
        if not presupuestos:
            return {
                "items": [],
                "total_presupuestado": cero,
                "total_gastado": cero,
                "total_restante": cero,
                "porcentaje_global": Decimal("0.0"),
                "es_mensual": bool(mes),
            }

        inicio, fin, _, _ = cls.get_periodo_fechas(anio, mes)
        cat_ids = [p.categoria_id for p in presupuestos]
        gastos_por_cat = {
            row["elemento__categoria_id"]: row["total"] or cero
            for row in (
                Gasto.objects.filter(
                    fecha__gte=inicio,
                    fecha__lt=fin,
                    elemento__categoria_id__in=cat_ids,
                )
                .values("elemento__categoria_id")
                .annotate(total=Sum("monto"))
            )
        }

        items: List[Dict[str, Any]] = []
        total_presupuestado = cero
        total_gastado = cero
        for p in presupuestos:
            objetivo = p.importe_mensual if mes else p.importe_anual
            gastado = gastos_por_cat.get(p.categoria_id, cero)
            restante = (objetivo - gastado).quantize(Decimal("0.01"))
            porcentaje = (
                ((gastado / objetivo) * Decimal("100.00")).quantize(Decimal("0.1"))
                if objetivo > cero
                else Decimal("0.0")
            )
            porcentaje_barra = min(porcentaje, Decimal("100.0"))
            if porcentaje > Decimal("100.0"):
                estado = "excedido"
            elif porcentaje >= Decimal("80.0"):
                estado = "alerta"
            else:
                estado = "ok"

            total_presupuestado += objetivo
            total_gastado += gastado
            items.append({
                "presupuesto": p,
                "categoria": p.categoria,
                "objetivo": objetivo,
                "gastado": gastado,
                "restante": restante,
                "porcentaje": porcentaje,
                "porcentaje_barra": porcentaje_barra,
                "estado": estado,
            })

        total_restante = (total_presupuestado - total_gastado).quantize(Decimal("0.01"))
        porcentaje_global = (
            ((total_gastado / total_presupuestado) * Decimal("100.00")).quantize(Decimal("0.1"))
            if total_presupuestado > cero
            else Decimal("0.0")
        )
        return {
            "items": items,
            "total_presupuestado": total_presupuestado,
            "total_gastado": total_gastado,
            "total_restante": total_restante,
            "porcentaje_global": porcentaje_global,
            "es_mensual": bool(mes),
        }

    @classmethod
    def get_candidatos_precarga_fijos(cls, anio: int, mes: int) -> Dict[str, Any]:
        """Lista elementos fijos activos pendientes de registrar en (anio, mes) con importe sugerido."""
        inicio, fin, _, _ = cls.get_periodo_fechas(anio, mes)
        ultimo_dia_mes = calendar.monthrange(anio, mes)[1]

        elementos_fijos = list(
            Elemento.objects.filter(es_fijo=True, finalizado=False)
            .select_related("categoria")
            .order_by("categoria__tipo", "categoria__nombre", "nombre")
        )

        ingresos_mes_ids = set(
            Ingreso.objects.filter(fecha__gte=inicio, fecha__lt=fin)
            .values_list("elemento_id", flat=True)
            .distinct()
        )
        gastos_mes_ids = set(
            Gasto.objects.filter(fecha__gte=inicio, fecha__lt=fin)
            .values_list("elemento_id", flat=True)
            .distinct()
        )

        pendientes: List[Dict[str, Any]] = []
        ya_registrados: List[Dict[str, Any]] = []

        for elem in elementos_fijos:
            es_ingreso = elem.categoria.tipo == Categoria.Tipo.INGRESO
            ya_existe = (elem.id in ingresos_mes_ids) if es_ingreso else (elem.id in gastos_mes_ids)
            if ya_existe:
                ya_registrados.append({"elemento": elem, "es_ingreso": es_ingreso})
                continue

            if es_ingreso:
                ultimo = Ingreso.objects.filter(elemento=elem, fecha__lt=inicio).order_by("-fecha", "-id").first()
                monto_sug = ultimo.monto if ultimo else Decimal("0.00")
                dia_sug = min(ultimo.fecha.day, ultimo_dia_mes) if ultimo else 1
                concepto_sug = f"{elem.nombre} ({mes:02d}/{anio})"
                medio_sug = ""
            else:
                ultimo = Gasto.objects.filter(elemento=elem, fecha__lt=inicio).order_by("-fecha", "-id").first()
                monto_sug = ultimo.monto if ultimo else Decimal("0.00")
                dia_sug = min(ultimo.fecha.day, ultimo_dia_mes) if ultimo else 1
                concepto_sug = f"Cuota {elem.nombre} ({mes:02d}/{anio})"
                medio_sug = (
                    ultimo.medio_pago
                    if ultimo
                    else (
                        Gasto.MedioPago.LIQUIDACION_TARJETA
                        if elem.categoria.es_categoria_tarjeta
                        else (elem.medio_pago or Gasto.MedioPago.DOMICILIADO)
                    )
                )

            pendientes.append({
                "elemento": elem,
                "es_ingreso": es_ingreso,
                "monto_sugerido": monto_sug,
                "fecha_sugerida": date(anio, mes, dia_sug),
                "concepto_sugerido": concepto_sug,
                "medio_pago_sugerido": medio_sug,
                "preseleccionar": monto_sug > Decimal("0.00"),
            })

        return {
            "pendientes": pendientes,
            "ya_registrados": ya_registrados,
        }
