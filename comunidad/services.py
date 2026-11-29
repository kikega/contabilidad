"""Lógica de negocio (KPIs y filtros) del módulo de Comunidad de Propietarios."""

from decimal import Decimal
from typing import Any, Dict, List

from django.db.models import Count, Q, QuerySet, Sum
from django.utils import timezone

from comunidad.models import ActaComunidad, ReciboComunidad


class ComunidadService:
    """Cálculo de indicadores de recibos y actas."""

    @staticmethod
    def get_ejercicios_disponibles() -> List[int]:
        """Años con recibos o actas registrados (más el actual), ordenados de más reciente a más antiguo."""
        anios = set(ReciboComunidad.objects.values_list("ejercicio", flat=True).distinct())
        anios.update(d.year for d in ActaComunidad.objects.dates("fecha_reunion", "year"))
        anios.add(timezone.localdate().year)
        return sorted(anios, reverse=True)

    @staticmethod
    def get_kpis_recibos(qs: QuerySet[ReciboComunidad]) -> Dict[str, Any]:
        """Totales emitidos, pagados y pendientes, desglosados por tipo, más saldo global."""
        cero = Decimal("0.00")
        agg = qs.aggregate(
            total=Sum("importe"),
            pagado=Sum("importe", filter=Q(fecha_pago__isnull=False)),
            pendiente=Sum("importe", filter=Q(fecha_pago__isnull=True)),
            cuotas=Sum("importe", filter=Q(tipo=ReciboComunidad.Tipo.CUOTA)),
            derramas=Sum("importe", filter=Q(tipo=ReciboComunidad.Tipo.DERRAMA)),
            otros=Sum("importe", filter=Q(tipo=ReciboComunidad.Tipo.OTROS)),
            total_recibos=Count("id"),
            num_pendientes=Count("id", filter=Q(fecha_pago__isnull=True)),
            num_sin_justificante=Count("id", filter=Q(fecha_pago__isnull=False, justificante="")),
        )
        saldo_global = (
            ReciboComunidad.objects.filter(fecha_pago__isnull=True).aggregate(s=Sum("importe"))["s"] or cero
        )
        return {
            "total_emitido": agg["total"] or cero,
            "total_pagado": agg["pagado"] or cero,
            "total_pendiente": agg["pendiente"] or cero,
            "total_cuotas": agg["cuotas"] or cero,
            "total_derramas": agg["derramas"] or cero,
            "total_otros": agg["otros"] or cero,
            "num_pendientes": agg["num_pendientes"],
            "num_sin_justificante": agg["num_sin_justificante"],
            "ejercicio_liquidado": agg["total_recibos"] > 0 and agg["num_pendientes"] == 0,
            "saldo_global_pendiente": saldo_global,
        }

    @staticmethod
    def get_kpis_actas() -> Dict[str, Any]:
        """Próxima junta programada, última celebrada y actas pendientes de recibir."""
        hoy = timezone.localdate()
        return {
            "proxima_junta": ActaComunidad.objects.filter(fecha_reunion__gte=hoy).order_by("fecha_reunion").first(),
            "ultima_junta": ActaComunidad.objects.filter(fecha_reunion__lt=hoy).order_by("-fecha_reunion").first(),
            "num_actas_pendientes": ActaComunidad.objects.filter(fecha_reunion__lt=hoy, documento="").count(),
        }
