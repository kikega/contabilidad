"""Servicio unificado de alertas y avisos accionables entre módulos."""

from datetime import timedelta
from decimal import Decimal
from typing import Any, Dict, List

from django.db.models import Count, Sum
from django.urls import reverse
from django.utils import timezone


class AlertasService:
    """Recopila alertas activas de Seguros, Comunidad y Ahorros con consultas ligeras."""

    @staticmethod
    def obtener_alertas() -> Dict[str, Any]:
        from comunidad.models import ActaComunidad, ReciboComunidad
        from finanzas.models import CuentaAhorro, RegistroSaldoMensual
        from seguros.models import Seguro

        hoy = timezone.localdate()
        en_30_dias = hoy + timedelta(days=30)
        items: List[Dict[str, Any]] = []

        # 1. Seguros vencidos
        seguros_vencidos = Seguro.objects.filter(activo=True, fecha_vencimiento__lt=hoy).count()
        if seguros_vencidos:
            items.append({
                "tipo": "error",
                "modulo": "Seguros",
                "titulo": f"{seguros_vencidos} póliza{'s' if seguros_vencidos != 1 else ''} vencida{'s' if seguros_vencidos != 1 else ''}",
                "detalle": "Revisa la renovación o marca la póliza como inactiva.",
                "url": reverse("seguros:seguro_list"),
                "icono": "alert-octagon",
            })

        # 2. Seguros urgentes (<= 30 días)
        seguros_urgentes = Seguro.objects.filter(
            activo=True,
            fecha_vencimiento__gte=hoy,
            fecha_vencimiento__lte=en_30_dias,
        ).count()
        if seguros_urgentes:
            items.append({
                "tipo": "warning",
                "modulo": "Seguros",
                "titulo": f"{seguros_urgentes} renovación{'es' if seguros_urgentes != 1 else ''} de seguro en ≤ 30 días",
                "detalle": "Buen momento para revisar condiciones y negociar prima.",
                "url": reverse("seguros:seguro_list"),
                "icono": "shield-alert",
            })

        # 3. Recibos de comunidad pendientes
        recibos_agg = ReciboComunidad.objects.filter(fecha_pago__isnull=True).aggregate(
            num=Count("id"),
            total=Sum("importe"),
        )
        num_pendientes = recibos_agg["num"] or 0
        if num_pendientes:
            total_pendiente = recibos_agg["total"] or Decimal("0.00")
            items.append({
                "tipo": "warning",
                "modulo": "Comunidad",
                "titulo": f"{num_pendientes} recibo{'s' if num_pendientes != 1 else ''} de comunidad pendiente{'s' if num_pendientes != 1 else ''}",
                "detalle": f"Importe pendiente acumulado: {total_pendiente:.2f} €.",
                "url": f"{reverse('comunidad:recibo_list')}?ejercicio=todos&estado=pendiente",
                "icono": "receipt",
            })

        # 4. Actas de comunidad pasadas sin PDF y próxima junta
        actas_sin_pdf = ActaComunidad.objects.filter(fecha_reunion__lt=hoy, documento="").count()
        if actas_sin_pdf:
            items.append({
                "tipo": "warning",
                "modulo": "Comunidad",
                "titulo": f"{actas_sin_pdf} junta{'s' if actas_sin_pdf != 1 else ''} sin acta PDF adjunta",
                "detalle": "Adjunta el documento para mantener el archivo completo.",
                "url": reverse("comunidad:acta_list"),
                "icono": "file-warning",
            })

        proxima_junta = (
            ActaComunidad.objects.filter(fecha_reunion__gte=hoy, fecha_reunion__lte=en_30_dias)
            .order_by("fecha_reunion")
            .first()
        )
        if proxima_junta:
            items.append({
                "tipo": "info",
                "modulo": "Comunidad",
                "titulo": f"Próxima junta el {proxima_junta.fecha_reunion:%d/%m/%Y}",
                "detalle": proxima_junta.titulo,
                "url": reverse("comunidad:acta_list"),
                "icono": "calendar-clock",
            })

        # 5. Cuentas de ahorro activas sin saldo registrado en el mes en curso
        total_cuentas_activas = CuentaAhorro.objects.filter(activo=True).count()
        if total_cuentas_activas:
            cuentas_con_saldo_mes = (
                RegistroSaldoMensual.objects.filter(
                    cuenta__activo=True,
                    anio=hoy.year,
                    mes=hoy.month,
                )
                .values("cuenta_id")
                .distinct()
                .count()
            )
            sin_actualizar = total_cuentas_activas - cuentas_con_saldo_mes
            if sin_actualizar > 0:
                items.append({
                    "tipo": "info",
                    "modulo": "Ahorros",
                    "titulo": f"{sin_actualizar} cuenta{'s' if sin_actualizar != 1 else ''} de ahorro sin saldo en {hoy:%m/%Y}",
                    "detalle": "Actualiza los saldos mensuales para mantener al día la evolución patrimonial.",
                    "url": f"{reverse('finanzas:ahorros')}?anio={hoy.year}",
                    "icono": "piggy-bank",
                })

        urgentes = sum(1 for item in items if item["tipo"] in ("error", "warning"))
        return {
            "items": items,
            "total": len(items),
            "urgentes": urgentes,
        }
