"""Comando de gestión para importar el histórico de recibos de comunidad desde un archivo ODS."""

from pathlib import Path
from typing import Any, Optional

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from comunidad.models import ReciboComunidad
from comunidad.ods_importer import leer_ods_comunidad

Usuario = get_user_model()


class Command(BaseCommand):
    """Carga en ReciboComunidad los recibos y pagos de una hoja de cálculo ODS."""

    help = (
        "Importa los recibos (cuotas, derramas y regularizaciones) desde el archivo "
        "Comunidad-de-propietarios.ods y verifica los totales anuales y el saldo pendiente."
    )

    def add_arguments(self, parser: Any) -> None:
        parser.add_argument(
            "archivo",
            nargs="?",
            default=str(Path(settings.BASE_DIR) / "Comunidad-de-propietarios.ods"),
            help="Ruta al archivo .ods (por defecto: Comunidad-de-propietarios.ods en la raíz del proyecto).",
        )
        parser.add_argument(
            "--hoja",
            default=None,
            help="Nombre de la hoja a importar (por defecto detecta automáticamente la hoja principal).",
        )
        parser.add_argument(
            "--usuario",
            default=None,
            help="Email del usuario al que asociar los recibos (por defecto el primer usuario activo).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Simula la importación y muestra el cuadre contable sin guardar cambios en la BBDD.",
        )
        parser.add_argument(
            "--limpiar",
            action="store_true",
            help="Elimina antes de importar los recibos existentes que no tengan justificante PDF adjunto.",
        )

    def _obtener_usuario(self, email: Optional[str]) -> Any:
        if email:
            usuario = Usuario.objects.filter(email=email).first()
            if not usuario:
                raise CommandError(f"No existe ningún usuario con el email {email!r}.")
            return usuario
        return (
            Usuario.objects.filter(is_active=True)
            .order_by("-is_superuser", "-is_staff", "id")
            .first()
        )

    def handle(self, *args: Any, **options: Any) -> None:
        ruta_ods = Path(options["archivo"])
        try:
            lectura = leer_ods_comunidad(ruta_ods, nombre_hoja=options["hoja"])
        except (FileNotFoundError, ValueError) as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(
            self.style.MIGRATE_HEADING(
                f"Archivo: {ruta_ods.name} | Hoja: '{lectura.nombre_hoja}' | "
                f"Recibos leídos: {len(lectura.recibos)}"
            )
        )

        # Tabla resumen por ejercicio y verificación contra el ODS
        self.stdout.write("\nCuadre por ejercicio:")
        for res in lectura.resumenes_anuales:
            cuadre = (
                f"ODS={res.gastado_hoja:.2f} € ✓"
                if res.gastado_hoja is not None and res.gastado_hoja == res.pagado_calculado
                else (f"ODS={res.gastado_hoja:.2f} € !" if res.gastado_hoja is not None else "sin fila resumen")
            )
            estado_liq = "LIQUIDADO" if res.pendiente_calculado == 0 else f"PENDIENTE {res.pendiente_calculado:.2f} €"
            self.stdout.write(
                f"  {res.ejercicio}: emitido={res.emitido_calculado:>8.2f} € | "
                f"pagado={res.pagado_calculado:>8.2f} € ({cuadre}) | {estado_liq}"
            )

        self.stdout.write(
            f"\nTotales globales -> Emitido: {lectura.total_emitido:.2f} € | "
            f"Pagado: {lectura.total_pagado:.2f} € | "
            f"Saldo pendiente: {lectura.saldo_pendiente:.2f} €"
            + (f" (celda SALDO en ODS: {lectura.saldo_hoja:.2f} €)" if lectura.saldo_hoja is not None else "")
        )

        for aviso in lectura.avisos:
            self.stdout.write(self.style.WARNING(f"  Aviso: {aviso}"))

        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("\nModo --dry-run: no se ha escrito nada en la base de datos."))
            return

        usuario = self._obtener_usuario(options["usuario"])
        creados = 0
        omitidos = 0
        eliminados = 0

        with transaction.atomic():
            if options["limpiar"]:
                eliminados, _ = ReciboComunidad.objects.filter(justificante="").delete()

            existentes = set(
                ReciboComunidad.objects.values_list(
                    "ejercicio",
                    "tipo",
                    "trimestre",
                    "concepto",
                    "importe",
                    "fecha_emision",
                    "fecha_pago",
                    "observaciones",
                )
            )

            nuevos = []
            for rec in lectura.recibos:
                clave = (
                    rec.ejercicio,
                    rec.tipo,
                    rec.trimestre,
                    rec.concepto,
                    rec.importe,
                    rec.fecha_emision,
                    rec.fecha_pago,
                    rec.observaciones,
                )
                if clave in existentes:
                    omitidos += 1
                    continue
                existentes.add(clave)
                nuevos.append(
                    ReciboComunidad(
                        usuario=usuario,
                        ejercicio=rec.ejercicio,
                        tipo=rec.tipo,
                        trimestre=rec.trimestre,
                        concepto=rec.concepto,
                        importe=rec.importe,
                        fecha_emision=rec.fecha_emision,
                        fecha_pago=rec.fecha_pago,
                        observaciones=rec.observaciones,
                    )
                )

            if nuevos:
                ReciboComunidad.objects.bulk_create(nuevos)
                creados = len(nuevos)

        resumen_msg = f"\nImportación completada: {creados} recibos creados, {omitidos} ya existentes omitidos"
        if eliminados:
            resumen_msg += f", {eliminados} previos eliminados"
        self.stdout.write(self.style.SUCCESS(resumen_msg + "."))
