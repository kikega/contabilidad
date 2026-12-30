"""Pruebas unitarias para los modelos del módulo Seguros."""

from decimal import Decimal
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from seguros.models import HistorialRenovacionSeguro, Seguro

Usuario = get_user_model()


class SegurosModelsTests(TestCase):
    """Conjunto de pruebas para validar cálculo de incremento y estado de pólizas."""

    def setUp(self) -> None:
        self.usuario = Usuario.objects.create_user(
            email="titular@ejemplo.com",
            password="Password123!",
        )
        self.fecha_hoy = timezone.localdate()

    def test_calculo_incremento_porcentaje_e_importe(self) -> None:
        """Verifica que el cálculo de incremento anual (importe y porcentaje) sea exacto."""
        seguro = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Mapfre",
            numero_poliza="MAP-2024-9988",
            bien_asegurado="Peugeot 3008",
            gestor_nombre="Laura Martínez",
            gestor_telefono="600112233",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=20),
            prima_actual=Decimal("550.00"),
            prima_anterior=Decimal("500.00"),
        )

        # 550 - 500 = 50.00 de incremento
        self.assertEqual(seguro.incremento_importe, Decimal("50.00"))
        # (50 / 500) * 100 = 10.00%
        self.assertEqual(seguro.incremento_porcentaje, Decimal("10.00"))
        # Vence en 20 días => urgente (<= 30 días)
        self.assertEqual(seguro.estado_vencimiento, "urgente")

    def test_seguro_sin_prima_anterior(self) -> None:
        """Verifica el comportamiento cuando es una nueva póliza sin histórico."""
        seguro_nuevo = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.HOGAR,
            compania="Allianz",
            numero_poliza="ALZ-HOG-1234",
            bien_asegurado="Piso Principal",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=90),
            prima_actual=Decimal("320.00"),
            prima_anterior=None,
        )
        self.assertEqual(seguro_nuevo.incremento_importe, Decimal("0.00"))
        self.assertEqual(seguro_nuevo.incremento_porcentaje, Decimal("0.00"))
        self.assertEqual(seguro_nuevo.estado_vencimiento, "vigente")

    def test_historial_renovacion_seguro(self) -> None:
        """Verifica el registro histórico de primas pagadas."""
        seguro = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.SALUD,
            compania="Sanitas",
            numero_poliza="SAN-MED-5544",
            bien_asegurado="Cobertura Familiar Completa",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=45),
            prima_actual=Decimal("1200.00"),
            prima_anterior=Decimal("1100.00"),
        )
        historial = HistorialRenovacionSeguro.objects.create(
            seguro=seguro,
            ejercicio_anio=2023,
            prima_pagada=Decimal("1050.00"),
            fecha_renovacion=self.fecha_hoy - timedelta(days=365),
            notas="Renovación sin siniestros",
        )
        self.assertEqual(historial.prima_pagada, Decimal("1050.00"))
        self.assertEqual(seguro.historial.count(), 1)

    def test_sync_elemento_automatico_al_crear_seguro(self) -> None:
        """Verifica que al dar de alta un seguro se cree/vincule automáticamente el Elemento en la categoría Seguros."""
        from finanzas.models import Categoria, Elemento
        seguro = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Línea Directa",
            numero_poliza="LD-AUTO-7788",
            bien_asegurado="Toyota Yaris",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=30),
            prima_actual=Decimal("350.00"),
        )
        self.assertIsNotNone(seguro.elemento)
        self.assertEqual(seguro.elemento.nombre, "Línea Directa - Toyota Yaris")
        self.assertEqual(seguro.elemento.categoria.nombre, "Seguros")
        self.assertEqual(seguro.elemento.categoria.tipo, Categoria.Tipo.GASTO)
        self.assertTrue(seguro.elemento.es_fijo)

    def test_registrar_pago_seguro_view_y_resumen_anual(self) -> None:
        """Verifica el registro de un pago contable (Gasto) desde el módulo de seguros y el resumen interanual."""
        from datetime import date
        from django.test import Client
        from django.urls import reverse
        from finanzas.models import Gasto

        seguro = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.HOGAR,
            compania="Mapfre",
            numero_poliza="MAP-HOG-1122",
            bien_asegurado="Chalet Sierra",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=60),
            prima_actual=Decimal("400.00"),
            prima_anterior=Decimal("380.00"),
        )

        client = Client()
        client.force_login(self.usuario)

        # 1. Registrar pago de 2025
        Gasto.objects.create(
            usuario=self.usuario,
            elemento=seguro.elemento,
            fecha=date(2025, 4, 15),
            concepto="Recibo Anual Hogar 2025",
            monto=Decimal("380.00"),
            es_fijo=True,
        )

        # 2. Registrar pago de 2026 mediante el endpoint de pago
        response = client.post(
            reverse("seguros:pago_create", args=[seguro.id]),
            {
                "fecha": "2026-04-15",
                "monto": "400.00",
                "concepto": "Recibo Anual Hogar 2026",
                "notas": "Renovación con incremento del 5.26%",
            },
        )
        self.assertEqual(response.status_code, 302)

        # Verificar que el gasto fue creado
        gastos = seguro.get_gastos()
        self.assertEqual(gastos.count(), 2)

        # Verificar el resumen anual y la comparativa interanual calculada
        resumen = seguro.get_resumen_gastos_anuales()
        self.assertEqual(len(resumen), 2)
        # Primer item es 2026 (más reciente)
        self.assertEqual(resumen[0]["anio"], 2026)
        self.assertEqual(resumen[0]["total"], Decimal("400.00"))
        self.assertEqual(resumen[0]["prev_total"], Decimal("380.00"))
        self.assertEqual(resumen[0]["var_importe"], Decimal("20.00"))
        self.assertEqual(resumen[0]["var_porcentaje"], Decimal("5.26"))

    def test_seguro_service_kpis_y_desacoplamiento(self) -> None:
        """Verifica que SeguroService calcule correctamente los KPIs y resúmenes de pólizas."""
        from seguros.services import SeguroService

        s1 = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Axa",
            numero_poliza="AXA-11",
            bien_asegurado="Coche 1",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=15),
            prima_actual=Decimal("500.00"),
            activo=True,
        )
        s2 = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.HOGAR,
            compania="Mapfre",
            numero_poliza="MAP-22",
            bien_asegurado="Casa",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=50),
            prima_actual=Decimal("300.00"),
            activo=True,
        )
        s3_inactivo = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.VIDA,
            compania="Generali",
            numero_poliza="GEN-33",
            bien_asegurado="Vida",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=10),
            prima_actual=Decimal("200.00"),
            activo=False,
        )

        kpis = SeguroService.get_kpis_seguros(Seguro.objects.all())
        self.assertEqual(kpis["num_polizas"], 2)
        self.assertEqual(kpis["coste_total_anual"], Decimal("800.00"))
        self.assertEqual(kpis["urgentes_count"], 1)  # s1 (15 días)
        self.assertEqual(kpis["proximos_count"], 1)  # s2 (50 días)

    def test_formularios_seguros_formato_dd_mm_yyyy(self) -> None:
        """Verifica que los formularios de seguros acepten fechas en formato dd/mm/yyyy."""
        from datetime import date
        from seguros.forms import HistorialRenovacionSeguroForm, PagoSeguroGastoForm, SeguroForm

        seguro_form = SeguroForm(data={
            "ramo": Seguro.Ramo.COCHE,
            "compania": "Línea Directa",
            "numero_poliza": "LD-12345",
            "bien_asegurado": "Moto",
            "fecha_inicio": "10/02/2026",
            "fecha_vencimiento": "10/02/2027",
            "periodicidad": Seguro.Periodicidad.ANUAL,
            "prima_actual": "180.00",
            "activo": True,
        })
        self.assertTrue(seguro_form.is_valid(), seguro_form.errors)
        seguro = seguro_form.save()
        self.assertEqual(seguro.fecha_inicio, date(2026, 2, 10))
        self.assertEqual(seguro.fecha_vencimiento, date(2027, 2, 10))

        hist_form = HistorialRenovacionSeguroForm(data={
            "ejercicio_anio": 2025,
            "prima_pagada": "170.00",
            "fecha_renovacion": "10/02/2025",
            "notas": "Precio anterior",
        })
        self.assertTrue(hist_form.is_valid(), hist_form.errors)
        hist = hist_form.save(commit=False)
        self.assertEqual(hist.fecha_renovacion, date(2025, 2, 10))

        pago_form = PagoSeguroGastoForm(data={
            "fecha": "10/02/2026",
            "monto": "180.00",
            "concepto": "Recibo Moto",
        })
        self.assertTrue(pago_form.is_valid(), pago_form.errors)
        self.assertEqual(pago_form.cleaned_data["fecha"], date(2026, 2, 10))

    def test_pago_seguro_form_rechaza_importe_no_positivo(self) -> None:
        from seguros.forms import PagoSeguroGastoForm

        for monto_invalido in ("0.00", "-10.00"):
            form = PagoSeguroGastoForm(data={"fecha": "10/02/2026", "monto": monto_invalido})
            self.assertFalse(form.is_valid())
            self.assertIn("monto", form.errors)

    def test_sync_elemento_desambigua_polizas_con_mismo_nombre_base(self) -> None:
        """Dos pólizas con igual compañía y bien asegurado deben desambiguarse sin AttributeError."""
        s1 = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Mapfre",
            numero_poliza="POL-A",
            bien_asegurado="Seat León",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=90),
            prima_actual=Decimal("400.00"),
        )
        s2 = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Mapfre",
            numero_poliza="POL-B",
            bien_asegurado="Seat León",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=90),
            prima_actual=Decimal("420.00"),
        )
        self.assertNotEqual(s1.elemento_id, s2.elemento_id)
        self.assertEqual(s2.elemento.nombre, "Mapfre - Seat León (POL-B)")

    def test_kpis_anualizan_periodicidad_y_listado_muestra_badge_vencido(self) -> None:
        from django.test import Client
        from django.urls import reverse
        from seguros.services import SeguroService

        Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.SALUD,
            compania="Adeslas",
            numero_poliza="ADE-M",
            bien_asegurado="Salud Mensual",
            periodicidad=Seguro.Periodicidad.MENSUAL,
            fecha_vencimiento=self.fecha_hoy + timedelta(days=120),
            prima_actual=Decimal("100.00"),
            activo=True,
        )
        Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.HOGAR,
            compania="Allianz",
            numero_poliza="ALZ-V",
            bien_asegurado="Piso Vencido",
            periodicidad=Seguro.Periodicidad.SEMESTRAL,
            fecha_vencimiento=self.fecha_hoy - timedelta(days=5),
            prima_actual=Decimal("150.00"),
            activo=True,
        )

        kpis = SeguroService.get_kpis_seguros(Seguro.objects.all())
        # 100 * 12 + 150 * 2 = 1500.00
        self.assertEqual(kpis["coste_total_anual"], Decimal("1500.00"))
        self.assertEqual(kpis["vencidos_count"], 1)

        client = Client()
        client.force_login(self.usuario)
        resp = client.get(reverse("seguros:seguro_list"))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Vencido hace 5 días")
        self.assertNotContains(resp, "Vigente (-5d)")

    def test_seguro_delete_limpia_elemento_huerfano_y_conserva_con_gastos(self) -> None:
        from django.test import Client
        from django.urls import reverse
        from finanzas.models import Elemento, Gasto

        client = Client()
        client.force_login(self.usuario)

        # 1. Sin gastos -> borra el elemento huérfano
        s_sin = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.VIDA,
            compania="Zurich",
            numero_poliza="ZUR-1",
            bien_asegurado="Vida Sin Gastos",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=60),
            prima_actual=Decimal("200.00"),
        )
        elem_sin_id = s_sin.elemento_id
        resp1 = client.post(reverse("seguros:seguro_delete", args=[s_sin.id]))
        self.assertEqual(resp1.status_code, 302)
        self.assertFalse(Seguro.objects.filter(id=s_sin.id).exists())
        self.assertFalse(Elemento.objects.filter(id=elem_sin_id).exists())

        # 2. Con gastos -> conserva el elemento
        s_con = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.HOGAR,
            compania="Zurich",
            numero_poliza="ZUR-2",
            bien_asegurado="Hogar Con Gastos",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=60),
            prima_actual=Decimal("300.00"),
        )
        elem_con_id = s_con.elemento_id
        Gasto.objects.create(
            usuario=self.usuario,
            elemento=s_con.elemento,
            concepto="Recibo",
            monto=Decimal("300.00"),
            fecha=self.fecha_hoy,
        )
        resp2 = client.post(reverse("seguros:seguro_delete", args=[s_con.id]))
        self.assertEqual(resp2.status_code, 302)
        self.assertFalse(Seguro.objects.filter(id=s_con.id).exists())
        self.assertTrue(Elemento.objects.filter(id=elem_con_id).exists())

    def test_historial_renovacion_duplicado_no_lanza_500(self) -> None:
        from django.test import Client
        from django.urls import reverse

        seguro = Seguro.objects.create(
            usuario=self.usuario,
            ramo=Seguro.Ramo.COCHE,
            compania="Mutua",
            numero_poliza="MUT-1",
            bien_asegurado="Golf",
            fecha_vencimiento=self.fecha_hoy + timedelta(days=40),
            prima_actual=Decimal("450.00"),
        )
        HistorialRenovacionSeguro.objects.create(
            seguro=seguro,
            ejercicio_anio=2025,
            prima_pagada=Decimal("430.00"),
            fecha_renovacion=self.fecha_hoy - timedelta(days=300),
        )

        client = Client()
        client.force_login(self.usuario)
        resp = client.post(
            reverse("seguros:historial_create", args=[seguro.id]),
            {
                "ejercicio_anio": 2025,
                "prima_pagada": "440.00",
                "fecha_renovacion": "01/01/2025",
                "notas": "Duplicado",
            },
            follow=True,
        )
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Ya existe un registro histórico para el ejercicio 2025")
        self.assertEqual(HistorialRenovacionSeguro.objects.filter(seguro=seguro, ejercicio_anio=2025).count(), 1)

    def test_seguros_filtros_pdf_protegido_evolucion_y_csv(self) -> None:
        import shutil
        import tempfile
        from django.core.files.uploadedfile import SimpleUploadedFile
        from django.test import Client, override_settings
        from django.urls import reverse

        media_tmp = tempfile.mkdtemp()
        pdf_valido = SimpleUploadedFile("poliza.pdf", b"%PDF-1.4\n%%EOF", content_type="application/pdf")
        try:
            with override_settings(MEDIA_ROOT=media_tmp):
                seguro = Seguro.objects.create(
                    usuario=self.usuario,
                    ramo=Seguro.Ramo.HOGAR,
                    compania="Allianz",
                    numero_poliza="ALZ-PDF-1",
                    bien_asegurado="Piso Centro",
                    fecha_vencimiento=self.fecha_hoy + timedelta(days=90),
                    prima_actual=Decimal("310.00"),
                    documento_poliza=pdf_valido,
                )
                client = Client()
                url_doc = reverse("seguros:seguro_documento", args=[seguro.pk])
                # Anónimo -> redirect login
                self.assertEqual(client.get(url_doc).status_code, 302)

                client.force_login(self.usuario)
                resp_doc = client.get(url_doc)
                self.assertEqual(resp_doc.status_code, 200)
                self.assertEqual(resp_doc["Content-Type"], "application/pdf")
                self.assertEqual(resp_doc["Cache-Control"], "private, no-store")
                self.assertEqual(resp_doc["X-Content-Type-Options"], "nosniff")

                # Filtro por búsqueda q
                resp_list = client.get(reverse("seguros:seguro_list"), {"q": "Centro"})
                self.assertContains(resp_list, "Piso Centro")

                # Detalle incluye datos de evolución
                resp_detail = client.get(reverse("seguros:seguro_detail", args=[seguro.pk]))
                self.assertIn("evolucion_primas_chart", resp_detail.context)

                # Exportar CSV
                resp_csv = client.get(reverse("seguros:seguro_exportar_csv"))
                self.assertEqual(resp_csv.status_code, 200)
                self.assertIn("ALZ-PDF-1", resp_csv.content.decode("utf-8"))

                # Borrar póliza elimina PDF tras commit
                storage, nombre = seguro.documento_poliza.storage, seguro.documento_poliza.name
                self.assertTrue(storage.exists(nombre))
                with self.captureOnCommitCallbacks(execute=True):
                    client.post(reverse("seguros:seguro_delete", args=[seguro.pk]))
                self.assertFalse(storage.exists(nombre))
        finally:
            shutil.rmtree(media_tmp, ignore_errors=True)


