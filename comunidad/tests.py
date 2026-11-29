"""Pruebas del módulo de Comunidad de Propietarios (recibos, actas e importación ODS)."""

import io
import shutil
import tempfile
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from comunidad.models import ActaComunidad, ReciboComunidad
from comunidad.services import ComunidadService

Usuario = get_user_model()
MEDIA_TEMPORAL = tempfile.mkdtemp()
PDF_MINIMO = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def pdf(nombre: str = "justificante.pdf", contenido: bytes = PDF_MINIMO) -> SimpleUploadedFile:
    return SimpleUploadedFile(nombre, contenido, content_type="application/pdf")


def crear_ods_prueba(ruta: Path) -> Path:
    """Construye un archivo .ods sintético con grupos plegados, pagos conjuntos, regularización y pendientes."""
    content_xml = """<?xml version="1.0" encoding="UTF-8"?>
<office:document-content
  xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0"
  xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0"
  xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">
  <office:body>
    <office:spreadsheet>
      <table:table table:name="Control Comunidad_2">
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>FECHA</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>CONCEPT0</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>IMPORTE</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>FECHA</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>CONCEPTO</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>IMPORTE</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>SALDO</text:p></table:table-cell>
          <table:table-cell office:value-type="currency" office:value="90.50"><text:p>90,50 €</text:p></table:table-cell>
        </table:table-row>
        <table:table-row-group table:display="false">
          <table:table-row>
            <table:table-cell office:value-type="date" office:date-value="2024-01-01"><text:p>01/01/2024</text:p></table:table-cell>
            <table:table-cell office:value-type="string"><text:p>1 TRIMESTRE 2024</text:p></table:table-cell>
            <table:table-cell office:value-type="float" office:value="200"><text:p>200,00</text:p></table:table-cell>
            <table:table-cell/><table:table-cell/><table:table-cell/>
          </table:table-row>
          <table:table-row>
            <table:table-cell office:value-type="string"><text:p>1-4-2024</text:p></table:table-cell>
            <table:table-cell office:value-type="string"><text:p>2 TRIMESTRE2024</text:p></table:table-cell>
            <table:table-cell office:value-type="float" office:value="200"><text:p>200,00</text:p></table:table-cell>
            <table:table-cell office:value-type="string"><text:p>15-6-24</text:p></table:table-cell>
            <table:table-cell office:value-type="string"><text:p>1 y 2 TRIMESTRE 2024</text:p></table:table-cell>
            <table:table-cell office:value-type="float" office:value="400"><text:p>400,00</text:p></table:table-cell>
          </table:table-row>
          <table:table-row>
            <table:table-cell/>
            <table:table-cell office:value-type="string"><text:p>regulacion</text:p></table:table-cell>
            <table:table-cell office:value-type="float" office:value="-6.79"><text:p>-6,79</text:p></table:table-cell>
            <table:table-cell office:value-type="date" office:date-value="2024-07-01"><text:p>01/07/2024</text:p></table:table-cell>
            <table:table-cell office:value-type="string"><text:p>Pag</text:p></table:table-cell>
            <table:table-cell office:value-type="float" office:value="-6.79"><text:p>-6,79</text:p></table:table-cell>
          </table:table-row>
        </table:table-row-group>
        <table:table-row>
          <table:table-cell office:value-type="string"><text:p>AÑO 2024</text:p></table:table-cell>
          <table:table-cell table:number-columns-repeated="6"/>
          <table:table-cell office:value-type="float" office:value="393.21" table:formula="of:=SUM([.F2:.F4])"><text:p>393,21</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>LIQUIDADO 2024</text:p></table:table-cell>
        </table:table-row>
        <table:table-row>
          <table:table-cell office:value-type="date" office:date-value="2025-02-01"><text:p>01/02/2025</text:p></table:table-cell>
          <table:table-cell office:value-type="string"><text:p>Derrama bajantes</text:p></table:table-cell>
          <table:table-cell office:value-type="float" office:value="90.50"><text:p>90,50</text:p></table:table-cell>
          <table:table-cell/><table:table-cell/><table:table-cell/><table:table-cell/><table:table-cell/><table:table-cell/>
          <table:table-cell office:value-type="string"><text:p>Pendiente de aclarar</text:p></table:table-cell>
        </table:table-row>
      </table:table>
    </office:spreadsheet>
  </office:body>
</office:document-content>"""
    with zipfile.ZipFile(ruta, "w") as zf:
        zf.writestr("content.xml", content_xml.encode("utf-8"))
    return ruta


@override_settings(MEDIA_ROOT=MEDIA_TEMPORAL)
class ComunidadTests(TestCase):
    @classmethod
    def tearDownClass(cls) -> None:
        super().tearDownClass()
        shutil.rmtree(MEDIA_TEMPORAL, ignore_errors=True)

    def setUp(self) -> None:
        self.usuario = Usuario.objects.create_user(email="vecino@ejemplo.com", password="Password123!")
        self.client.force_login(self.usuario)
        self.anio = timezone.localdate().year

    # --- Recibos -----------------------------------------------------------

    def test_alta_recibo_con_justificante_pdf(self) -> None:
        resp = self.client.post(
            reverse("comunidad:recibo_create"),
            {
                "tipo": "CUOTA",
                "concepto": "Cuota ordinaria",
                "ejercicio": self.anio,
                "trimestre": 1,
                "importe": "120.50",
                "fecha_pago": f"05/01/{self.anio}",
                "justificante": pdf(),
            },
        )
        self.assertRedirects(resp, reverse("comunidad:recibo_list"))
        recibo = ReciboComunidad.objects.get()
        self.assertTrue(recibo.pagado)
        self.assertEqual(recibo.usuario, self.usuario)
        self.assertTrue(recibo.justificante.name.startswith(f"comunidad/recibos/{self.anio}/"))

        # El PDF se sirve solo a usuarios autenticados
        url = reverse("comunidad:recibo_justificante", args=[recibo.pk])
        self.assertContains(self.client.get(reverse("comunidad:recibo_update", args=[recibo.pk])), url)
        self.assertContains(self.client.get(reverse("comunidad:recibo_list")), url)
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp["Content-Type"], "application/pdf")
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_rechaza_fichero_que_no_es_pdf(self) -> None:
        resp = self.client.post(
            reverse("comunidad:recibo_create"),
            {
                "tipo": "DERRAMA",
                "concepto": "Derrama fachada",
                "ejercicio": self.anio,
                "importe": "300",
                "justificante": pdf("falso.pdf", b"no soy un pdf"),
            },
        )
        self.assertEqual(resp.status_code, 200)
        self.assertIn("justificante", resp.context["form"].errors)
        self.assertFalse(ReciboComunidad.objects.exists())

    def test_cuota_exige_trimestre_y_derrama_u_otros_lo_ignora(self) -> None:
        datos = {"concepto": "X", "ejercicio": self.anio, "importe": "10", "trimestre": 2}
        resp = self.client.post(reverse("comunidad:recibo_create"), {**datos, "tipo": "CUOTA", "trimestre": ""})
        self.assertIn("trimestre", resp.context["form"].errors)

        self.client.post(reverse("comunidad:recibo_create"), {**datos, "tipo": "DERRAMA"})
        self.assertIsNone(ReciboComunidad.objects.get().trimestre)

        self.client.post(reverse("comunidad:recibo_create"), {**datos, "tipo": "OTROS", "importe": "-6.79"})
        self.assertEqual(ReciboComunidad.objects.filter(tipo="OTROS").get().importe, Decimal("-6.79"))

    def test_kpis_recibos(self) -> None:
        hoy = timezone.localdate()
        ReciboComunidad.objects.create(tipo="CUOTA", concepto="1T", ejercicio=self.anio, trimestre=1,
                                       importe=Decimal("100"), fecha_pago=hoy)
        ReciboComunidad.objects.create(tipo="CUOTA", concepto="2T", ejercicio=self.anio, trimestre=2,
                                       importe=Decimal("100"))
        ReciboComunidad.objects.create(tipo="DERRAMA", concepto="Ascensor", ejercicio=self.anio,
                                       importe=Decimal("250"))
        kpis = ComunidadService.get_kpis_recibos(ReciboComunidad.objects.all())
        self.assertEqual(kpis["total_emitido"], Decimal("450"))
        self.assertEqual(kpis["total_pagado"], Decimal("100"))
        self.assertEqual(kpis["total_pendiente"], Decimal("350"))
        self.assertEqual(kpis["total_derramas"], Decimal("250"))
        self.assertEqual(kpis["num_pendientes"], 2)
        self.assertEqual(kpis["num_sin_justificante"], 1)
        self.assertFalse(kpis["ejercicio_liquidado"])

        resp = self.client.get(reverse("comunidad:recibo_list"), {"estado": "pendiente"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.context["recibos"]), 2)

    def test_eliminar_recibo_borra_el_pdf(self) -> None:
        recibo = ReciboComunidad.objects.create(
            tipo="CUOTA", concepto="1T", ejercicio=self.anio, trimestre=1, importe=Decimal("50"), justificante=pdf()
        )
        storage, nombre = recibo.justificante.storage, recibo.justificante.name
        self.assertTrue(storage.exists(nombre))
        self.client.post(reverse("comunidad:recibo_delete", args=[recibo.pk]))
        self.assertFalse(ReciboComunidad.objects.exists())
        self.assertFalse(storage.exists(nombre))

    # --- Actas -------------------------------------------------------------

    def test_alta_acta_sin_pdf_y_luego_adjuntarlo(self) -> None:
        resp = self.client.post(
            reverse("comunidad:acta_create"),
            {"fecha_reunion": f"15/03/{self.anio}", "tipo": "ORDINARIA", "titulo": "Aprobación de cuentas",
             "observaciones": "Se aprueba el presupuesto."},
        )
        self.assertRedirects(resp, reverse("comunidad:acta_list"))
        acta = ActaComunidad.objects.get()
        self.assertFalse(acta.documento)

        self.client.post(
            reverse("comunidad:acta_update", args=[acta.pk]),
            {"fecha_reunion": f"15/03/{self.anio}", "tipo": "ORDINARIA", "titulo": "Aprobación de cuentas",
             "documento": pdf("acta.pdf")},
        )
        acta.refresh_from_db()
        self.assertTrue(acta.documento.name.endswith(".pdf"))
        resp = self.client.get(reverse("comunidad:acta_documento", args=[acta.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_kpis_actas(self) -> None:
        hoy = timezone.localdate()
        ActaComunidad.objects.create(fecha_reunion=hoy - timedelta(days=30), titulo="Pasada")
        ActaComunidad.objects.create(fecha_reunion=hoy + timedelta(days=10), titulo="Futura")
        kpis = ComunidadService.get_kpis_actas()
        self.assertEqual(kpis["proxima_junta"].titulo, "Futura")
        self.assertEqual(kpis["ultima_junta"].titulo, "Pasada")
        self.assertEqual(kpis["num_actas_pendientes"], 1)
        self.assertEqual(self.client.get(reverse("comunidad:acta_list")).status_code, 200)

    # --- Importación desde ODS ---------------------------------------------

    def test_importar_comunidad_desde_ods_e_idempotencia(self) -> None:
        ruta_ods = crear_ods_prueba(Path(MEDIA_TEMPORAL) / "test_comunidad.ods")

        # 1. --dry-run no guarda nada en la base de datos
        salida = io.StringIO()
        call_command("importar_comunidad", str(ruta_ods), "--dry-run", stdout=salida)
        self.assertEqual(ReciboComunidad.objects.count(), 0)
        self.assertIn("ODS=393.21 € ✓", salida.getvalue())

        # 2. Importación real
        call_command("importar_comunidad", str(ruta_ods), stdout=io.StringIO())
        self.assertEqual(ReciboComunidad.objects.count(), 4)

        # Verifica pago conjunto en 1T y 2T 2024
        c1 = ReciboComunidad.objects.get(ejercicio=2024, trimestre=1)
        c2 = ReciboComunidad.objects.get(ejercicio=2024, trimestre=2)
        self.assertEqual(c1.fecha_pago, date(2024, 6, 15))
        self.assertEqual(c2.fecha_pago, date(2024, 6, 15))
        self.assertIn("Pago conjunto", c1.observaciones)

        # Verifica regularización negativa en 2024 y cuadre del año liquidado
        kpis_2024 = ComunidadService.get_kpis_recibos(ReciboComunidad.objects.filter(ejercicio=2024))
        self.assertEqual(kpis_2024["total_pagado"], Decimal("393.21"))
        self.assertTrue(kpis_2024["ejercicio_liquidado"])
        self.assertEqual(kpis_2024["saldo_global_pendiente"], Decimal("90.50"))

        # Verifica derrama pendiente de 2025 y nota lateral conservada
        derrama = ReciboComunidad.objects.get(ejercicio=2025)
        self.assertEqual(derrama.tipo, ReciboComunidad.Tipo.DERRAMA)
        self.assertFalse(derrama.pagado)
        self.assertIn("Pendiente de aclarar", derrama.observaciones)

        # 3. Re-ejecutar no duplica registros
        call_command("importar_comunidad", str(ruta_ods), stdout=io.StringIO())
        self.assertEqual(ReciboComunidad.objects.count(), 4)
