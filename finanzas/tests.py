"""Pruebas unitarias e integradas para el módulo Finanzas, jerarquía Elemento y comando seed_data."""

import json
from decimal import Decimal
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from finanzas.models import (
    Categoria,
    CuentaAhorro,
    Elemento,
    Gasto,
    Ingreso,
    RegistroSaldoMensual,
    TransferenciaAhorro,
)
from finanzas.services import FinanzasService
from seguros.models import Seguro

Usuario = get_user_model()


class FinanzasIntegrationTests(TestCase):
    """Pruebas integradas completas de finanzas, comando de seed data y vistas."""

    def test_seed_data_command_integration(self) -> None:
        """Verifica que el comando seed_data cargue todos los modelos y relaciones jerárquicas."""
        call_command("seed_data", force=True)

        self.assertTrue(Usuario.objects.filter(email="admin@familia.com").exists())
        self.assertTrue(Usuario.objects.filter(email="carlos@familia.com").exists())
        self.assertTrue(Categoria.objects.filter(tipo=Categoria.Tipo.INGRESO).exists())
        self.assertTrue(Categoria.objects.filter(tipo=Categoria.Tipo.GASTO).exists())
        self.assertTrue(Elemento.objects.count() > 0)
        self.assertTrue(Ingreso.objects.count() > 0)
        self.assertTrue(Gasto.objects.count() > 0)
        self.assertTrue(Seguro.objects.count() >= 2)

        # Estructura de préstamos y renting según el diseño de ingresos/gastos generalizados
        self.assertTrue(Categoria.objects.filter(nombre="Préstamos & Financiaciones", tipo=Categoria.Tipo.GASTO).exists())
        self.assertTrue(Elemento.objects.filter(nombre="Hipoteca / Alquiler", categoria__nombre="Préstamos & Financiaciones").exists())
        self.assertTrue(Elemento.objects.filter(nombre="Renting Coche", categoria__nombre="Coches & Movilidad").exists())
        self.assertFalse(Elemento.objects.filter(nombre="Préstamo Coche").exists())

    def test_dashboard_full_render_with_seeded_data(self) -> None:
        """Verifica la respuesta 200 y el contexto del Dashboard con datos cargados."""
        call_command("seed_data", force=True)
        carlos = Usuario.objects.get(email="carlos@familia.com")

        client = Client()
        client.force_login(carlos)

        response = client.get(reverse("finanzas:dashboard"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("kpis", response.context)
        self.assertIn("graficos_data", response.context)
        self.assertIn("comparativa_anual", response.context)
        self.assertGreater(response.context["kpis"]["total_ingresos"], Decimal("0.00"))
        self.assertContains(response, "Comparativa Anual")
        self.assertTrue(response.context["comparativa_anual"]["filas"])

    def test_comparativa_anual_agregaciones_por_anio(self) -> None:
        """Verifica que la comparativa anual agrega ingresos, gastos por categoría y ahorro por año."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="comp@familia.com", password="password123")
        cat_ing = Categoria.objects.create(nombre="Nóminas", tipo=Categoria.Tipo.INGRESO)
        elem_ing = Elemento.objects.create(categoria=cat_ing, nombre="Sueldo Carlos")
        cat_gas = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO, color="#10B981")
        elem_hip = Elemento.objects.create(categoria=cat_gas, nombre="Hipoteca / Alquiler", es_fijo=True)

        Ingreso.objects.create(usuario=carlos, elemento=elem_ing, monto=Decimal("3000.00"), fecha=date(2025, 1, 10))
        Ingreso.objects.create(usuario=carlos, elemento=elem_ing, monto=Decimal("3200.00"), fecha=date(2026, 1, 10))
        Gasto.objects.create(usuario=carlos, elemento=elem_hip, concepto="Cuota", monto=Decimal("850.00"), fecha=date(2025, 1, 5))
        Gasto.objects.create(usuario=carlos, elemento=elem_hip, concepto="Cuota", monto=Decimal("900.00"), fecha=date(2026, 1, 5))

        resumen = FinanzasService.get_comparativa_anual()
        filas = {f["anio"]: f for f in resumen["filas"]}

        self.assertEqual(set(filas.keys()), {2025, 2026})
        self.assertEqual(filas[2025]["ingresos"], Decimal("3000.00"))
        self.assertEqual(filas[2025]["gastos"], Decimal("850.00"))
        self.assertEqual(filas[2025]["balance"], Decimal("2150.00"))
        self.assertEqual(filas[2025]["ahorro"], Decimal("0.00"))
        self.assertEqual(filas[2026]["ingresos"], Decimal("3200.00"))
        self.assertEqual(filas[2026]["gastos"], Decimal("900.00"))
        self.assertEqual(filas[2026]["balance"], Decimal("2300.00"))

        # Desglose por categoría alineado con la lista de categorías
        self.assertEqual(len(resumen["categorias"]), 1)
        self.assertEqual(resumen["categorias"][0]["nombre"], "Gastos Casa")
        self.assertEqual(
            filas[2025]["categorias"][resumen["categorias"][0]["id"]],
            Decimal("850.00"),
        )

        # Series del gráfico
        self.assertEqual(resumen["graficos"]["ingresos"], [3000.0, 3200.0])
        self.assertEqual(resumen["graficos"]["balance"], [2150.0, 2300.0])
        self.assertEqual(resumen["graficos"]["ahorro"], [0.0, 0.0])

    def test_comparativa_anual_incluye_categorias_pagadas_con_tarjeta_sin_duplicar_total(self) -> None:
        """Verifica que categorías pagadas con tarjeta (ej. Supermercado y Alimentación, Restaurantes y Viajes)
        aparecen en el desglose de la comparativa anual sin duplicar el gasto total con la liquidación."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="comp_tarjeta@familia.com", password="password123")
        cat_ing = Categoria.objects.create(nombre="Nóminas", tipo=Categoria.Tipo.INGRESO)
        elem_ing = Elemento.objects.create(categoria=cat_ing, nombre="Sueldo")

        cat_tarjetas = Categoria.objects.create(
            nombre="Tarjetas de Crédito", tipo=Categoria.Tipo.GASTO, color="#53EAFD", es_tarjeta=True
        )
        elem_liq = Elemento.objects.create(
            categoria=cat_tarjetas,
            nombre="Liquidación Visa",
            medio_pago=Elemento.MedioPago.LIQUIDACION_TARJETA,
        )

        cat_super = Categoria.objects.create(nombre="Supermercado y Alimentación", tipo=Categoria.Tipo.GASTO, color="#2C92B8")
        elem_super = Elemento.objects.create(
            categoria=cat_super,
            nombre="Mercadona",
            medio_pago=Elemento.MedioPago.TARJETA,
        )

        cat_rest = Categoria.objects.create(nombre="Restaurantes y Viajes", tipo=Categoria.Tipo.GASTO, color="#ffcc66")
        elem_rest = Elemento.objects.create(
            categoria=cat_rest,
            nombre="Cena / Escapada",
            medio_pago=Elemento.MedioPago.TARJETA,
        )

        Ingreso.objects.create(usuario=carlos, elemento=elem_ing, monto=Decimal("3000.00"), fecha=date(2026, 3, 1))
        Gasto.objects.create(
            usuario=carlos,
            elemento=elem_liq,
            concepto="Recibo mensual tarjeta",
            monto=Decimal("1000.00"),
            fecha=date(2026, 3, 5),
            medio_pago=Gasto.MedioPago.LIQUIDACION_TARJETA,
        )
        Gasto.objects.create(
            usuario=carlos,
            elemento=elem_super,
            concepto="Compra mes",
            monto=Decimal("450.00"),
            fecha=date(2026, 3, 10),
            medio_pago=Gasto.MedioPago.TARJETA,
        )
        Gasto.objects.create(
            usuario=carlos,
            elemento=elem_rest,
            concepto="Viaje fin de semana",
            monto=Decimal("300.00"),
            fecha=date(2026, 3, 15),
            medio_pago=Gasto.MedioPago.TARJETA,
        )

        resumen = FinanzasService.get_comparativa_anual()
        nombres_cats = {c["nombre"]: c["id"] for c in resumen["categorias"]}

        self.assertIn("Supermercado y Alimentación", nombres_cats)
        self.assertIn("Restaurantes y Viajes", nombres_cats)
        self.assertIn("Tarjetas de Crédito", nombres_cats)

        fila_2026 = resumen["filas_por_anio"][2026]
        self.assertEqual(fila_2026["categorias"][nombres_cats["Supermercado y Alimentación"]], Decimal("450.00"))
        self.assertEqual(fila_2026["categorias"][nombres_cats["Restaurantes y Viajes"]], Decimal("300.00"))
        self.assertEqual(fila_2026["categorias"][nombres_cats["Tarjetas de Crédito"]], Decimal("1000.00"))

        # El gasto total real y el balance operativo no duplican los desgloses de tarjeta
        self.assertEqual(fila_2026["gastos"], Decimal("1000.00"))
        self.assertEqual(fila_2026["balance"], Decimal("2000.00"))

        # La gráfica apilada de categorías tampoco duplica: 450 + 300 + 250 (sin desglosar) == 1000
        cats_graf = resumen["graficos"]["categorias"]
        suma_graf_2026 = sum(cats_graf["por_anio"]["2026"])
        self.assertAlmostEqual(suma_graf_2026, 1000.0, places=2)
        self.assertIn("Tarjetas (sin desglosar)", cats_graf["labels"])

    def test_htmx_tabla_transacciones_endpoint(self) -> None:
        """Verifica el endpoint HTMX para la tabla parcial con filtros y paginación."""
        call_command("seed_data", force=True)
        carlos = Usuario.objects.get(email="carlos@familia.com")

        client = Client()
        client.force_login(carlos)

        response = client.get(
            reverse("finanzas:tabla_transacciones_htmx"),
            {"tipo": "INGRESO", "page": "1"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Ingreso")

    def test_cuentas_view_and_htmx_endpoint(self) -> None:
        """Verifica la carga de la vista Cuentas con matriz anual de 12 meses y su modal de detalle HTMX."""
        call_command("seed_data", force=True)
        carlos = Usuario.objects.get(email="carlos@familia.com")

        client = Client()
        client.force_login(carlos)

        # Cuentas page con matriz anual
        response = client.get(reverse("finanzas:cuentas"), {"anio": "2026"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("resumen_anual", response.context)
        self.assertContains(response, "Libro Contable & Cuentas Anuales")
        self.assertContains(response, "Total Ingresos")
        self.assertContains(response, "Total Gastos")

        # Cuentas HTMX annual partial
        response_htmx = client.get(
            reverse("finanzas:cuentas_mes_htmx"),
            {"anio": "2026"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response_htmx.status_code, 200)
        self.assertContains(response_htmx, "Resumen General del Ejercicio 2026")
        self.assertContains(response_htmx, "Categorías de Ingresos")
        self.assertContains(response_htmx, "Categorías de Gastos")

        # Elemento Mes Detalle HTMX Modal
        elem = Elemento.objects.first()
        response_modal = client.get(
            reverse("finanzas:elemento_mes_detalle_htmx"),
            {"elemento_id": elem.id, "anio": "2026", "mes": "1", "tipo": "gasto"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response_modal.status_code, 200)
        self.assertContains(response_modal, elem.nombre)

        # Verificación del orden prioritario de categorías de gastos: Tarjetas primero, luego Gastos Casa
        desglose_gastos = response.context["resumen_anual"]["desglose_gastos"]
        self.assertGreaterEqual(len(desglose_gastos), 2)
        self.assertIn("tarjeta", desglose_gastos[0]["categoria"].nombre.lower())
        self.assertIn("casa", desglose_gastos[1]["categoria"].nombre.lower())

    def test_orden_categorias_gasto_tarjetas_primero_luego_casa(self) -> None:
        """Verifica que el servicio de cuentas devuelva las categorías de gasto ordenadas con Tarjetas primero, luego Gastos Casa, y después el resto alfabéticamente."""
        Categoria.objects.all().delete()
        cat_varios = Categoria.objects.create(nombre="Varios & Imprevistos", tipo=Categoria.Tipo.GASTO)
        cat_casa = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO)
        cat_auto = Categoria.objects.create(nombre="Coches & Movilidad", tipo=Categoria.Tipo.GASTO)
        cat_tarjeta = Categoria.objects.create(nombre="Tarjetas de Crédito", tipo=Categoria.Tipo.GASTO, es_tarjeta=True)
        cat_seguros = Categoria.objects.create(nombre="Seguros", tipo=Categoria.Tipo.GASTO)

        qs = FinanzasService.get_categorias_gasto_queryset()
        nombres = [c.nombre for c in qs]
        self.assertEqual(
            nombres,
            [
                "Tarjetas de Crédito",
                "Gastos Casa",
                "Coches & Movilidad",
                "Seguros",
                "Varios & Imprevistos",
            ],
        )

        resumen = FinanzasService.get_resumen_cuentas_anual(anio=2026)
        nombres_resumen = [item["categoria"].nombre for item in resumen["desglose_gastos"]]
        self.assertEqual(
            nombres_resumen,
            [
                "Tarjetas de Crédito",
                "Gastos Casa",
                "Coches & Movilidad",
                "Seguros",
                "Varios & Imprevistos",
            ],
        )

    def test_administracion_view_and_categoria_crud(self) -> None:
        """Verifica el panel de administración y el ciclo de vida de una categoría."""
        call_command("seed_data", force=True)
        admin_user = Usuario.objects.get(email="admin@familia.com")

        client = Client()
        client.force_login(admin_user)

        # 1. Administracion page
        response_admin = client.get(reverse("finanzas:administracion"))
        self.assertEqual(response_admin.status_code, 200)
        self.assertContains(response_admin, "Administración & Configuración Maestra")
        self.assertContains(response_admin, "Categorías & Elementos de Ingresos")
        self.assertContains(response_admin, "Categorías de Gastos")

        # 2. Crear nueva categoría
        response_create = client.post(
            reverse("finanzas:categoria_create"),
            {
                "nombre": "Criptomonedas / Staking",
                "tipo": Categoria.Tipo.INGRESO,
                "icono": "bitcoin",
                "color": "#3BB8DB",
                "descripcion": "Ingresos por activos digitales",
            },
        )
        self.assertEqual(response_create.status_code, 302)
        cat = Categoria.objects.get(nombre="Criptomonedas / Staking")
        self.assertEqual(cat.tipo, Categoria.Tipo.INGRESO)

        # 3. Editar categoría
        response_update = client.post(
            reverse("finanzas:categoria_update", args=[cat.id]),
            {
                "nombre": "Criptomonedas & Finanzas DeFi",
                "tipo": Categoria.Tipo.INGRESO,
                "icono": "coins",
                "color": "#53EAFD",
                "descripcion": "Actualizado",
            },
        )
        self.assertEqual(response_update.status_code, 302)
        cat.refresh_from_db()
        self.assertEqual(cat.nombre, "Criptomonedas & Finanzas DeFi")

        # 4. Eliminar categoría sin elementos
        response_delete = client.post(reverse("finanzas:categoria_delete", args=[cat.id]))
        self.assertEqual(response_delete.status_code, 302)
        self.assertFalse(Categoria.objects.filter(id=cat.id).exists())

    def test_elemento_crud_lifecycle(self) -> None:
        """Verifica el ciclo de vida de un elemento dentro de una categoría."""
        call_command("seed_data", force=True)
        admin_user = Usuario.objects.get(email="admin@familia.com")
        cat_casa = Categoria.objects.get(nombre="Gastos Casa")

        client = Client()
        client.force_login(admin_user)

        # 1. Crear nuevo elemento
        response_create = client.post(
            reverse("finanzas:elemento_create"),
            {
                "categoria": cat_casa.id,
                "nombre": "Seguridad & Alarma Securitas",
                "es_fijo": True,
                "icono": "shield",
                "descripcion": "Cuota mensual de alarma del hogar",
            },
        )
        self.assertEqual(response_create.status_code, 302)
        elem = Elemento.objects.get(nombre="Seguridad & Alarma Securitas")
        self.assertEqual(elem.categoria, cat_casa)
        self.assertTrue(elem.es_fijo)

        # 2. Editar elemento
        response_update = client.post(
            reverse("finanzas:elemento_update", args=[elem.id]),
            {
                "categoria": cat_casa.id,
                "nombre": "Alarma & Videovigilancia Prosegur",
                "es_fijo": True,
                "icono": "video",
                "descripcion": "Nueva cuota de seguridad",
            },
        )
        self.assertEqual(response_update.status_code, 302)
        elem.refresh_from_db()
        self.assertEqual(elem.nombre, "Alarma & Videovigilancia Prosegur")

        # 3. Eliminar elemento sin gastos asociados
        response_delete = client.post(reverse("finanzas:elemento_delete", args=[elem.id]))
        self.assertEqual(response_delete.status_code, 302)
        self.assertFalse(Elemento.objects.filter(id=elem.id).exists())

    def test_get_anios_disponibles_fallback_empty(self) -> None:
        """Verifica que si no hay movimientos en la base de datos se devuelva al menos el año actual."""
        hoy = timezone.localdate()
        anios = FinanzasService.get_anios_disponibles()
        self.assertEqual(anios, [hoy.year])

    def test_get_anios_disponibles_dinamicos_segun_datos(self) -> None:
        """Verifica que los años disponibles se extraigan dinámicamente de los ingresos y gastos existentes."""
        from datetime import date
        admin_user = Usuario.objects.create_user(email="test_anios@familia.com", password="password123")
        cat = Categoria.objects.create(nombre="Test Cat", tipo=Categoria.Tipo.INGRESO)
        elem = Elemento.objects.create(categoria=cat, nombre="Test Elem")

        # Crear ingreso en 2023 y gasto en 2025
        Ingreso.objects.create(
            usuario=admin_user,
            elemento=elem,
            fecha=date(2023, 5, 10),
            monto=Decimal("1000.00"),
            descripcion="Ingreso 2023",
        )
        Gasto.objects.create(
            usuario=admin_user,
            elemento=elem,
            fecha=date(2025, 8, 20),
            monto=Decimal("200.00"),
            concepto="Gasto 2025",
        )

        anios = FinanzasService.get_anios_disponibles()
        self.assertEqual(anios, [2023, 2025])

        # Verificar que la vista de Cuentas recibe exactamente [2023, 2025]
        client = Client()
        client.force_login(admin_user)
        response = client.get(reverse("finanzas:cuentas"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["anios_disponibles"], [2023, 2025])

    def test_cuentas_ahorro_model_and_resumen_service(self) -> None:
        """Verifica la creación de cuentas de ahorro, registro de saldos y cálculo del resumen anual."""
        from finanzas.models import CuentaAhorro, RegistroSaldoMensual
        carlos = Usuario.objects.create_user(email="carlos_ahorro@familia.com", password="password123")

        cuenta = CuentaAhorro.objects.create(
            usuario=carlos,
            nombre="Fondo Emergencia Test",
            entidad="MyInvestor",
            tipo=CuentaAhorro.Tipo.FONDO_EMERGENCIA,
            objetivo_monto=Decimal("10000.00"),
        )

        RegistroSaldoMensual.objects.create(cuenta=cuenta, anio=2026, mes=1, saldo=Decimal("5000.00"))
        RegistroSaldoMensual.objects.create(cuenta=cuenta, anio=2026, mes=2, saldo=Decimal("5500.00"))

        self.assertEqual(cuenta.get_saldo_mes(2026, 1), Decimal("5000.00"))
        self.assertEqual(cuenta.get_saldo_mes(2026, 2), Decimal("5500.00"))
        self.assertIsNone(cuenta.get_saldo_mes(2026, 3))
        self.assertEqual(cuenta.get_ultimo_saldo().saldo, Decimal("5500.00"))

        # Probar el servicio anual
        resumen = FinanzasService.get_resumen_ahorros_anual(anio=2026)
        self.assertEqual(resumen["kpis"]["total_ahorro_actual"], Decimal("5500.00"))
        self.assertEqual(resumen["kpis"]["crecimiento_anio_importe"], Decimal("500.00"))
        self.assertEqual(resumen["kpis"]["crecimiento_anio_porcentaje"], Decimal("10.00"))
        self.assertEqual(len(resumen["filas_cuentas"]), 1)

    def test_ahorros_view_and_htmx_endpoints(self) -> None:
        """Verifica la página de Ahorros, el guardado reactivo de saldos HTMX y el CRUD de cuentas."""
        from finanzas.models import CuentaAhorro, RegistroSaldoMensual
        carlos = Usuario.objects.create_user(email="carlos_view@familia.com", password="password123")

        client = Client()
        client.force_login(carlos)

        # 1. Crear cuenta de ahorro mediante vista CreateView
        response_create = client.post(
            reverse("finanzas:cuenta_ahorro_create"),
            {
                "nombre": "Hucha Viaje Japón",
                "entidad": "Revolut",
                "tipo": CuentaAhorro.Tipo.AHORRO_OBJETIVO,
                "color": "#10B981",
                "icono": "plane",
                "objetivo_monto": "4000.00",
                "activo": True,
            },
        )
        self.assertEqual(response_create.status_code, 302)
        cuenta = CuentaAhorro.objects.get(nombre="Hucha Viaje Japón")
        self.assertEqual(cuenta.entidad, "Revolut")

        # 2. Cargar la vista principal de Ahorros
        response_list = client.get(reverse("finanzas:ahorros"), {"anio": "2026"})
        self.assertEqual(response_list.status_code, 200)
        self.assertContains(response_list, "Control de Cuentas de Ahorro")
        self.assertContains(response_list, "Hucha Viaje Japón")

        # 3. Guardar saldo mensual mediante endpoint HTMX
        response_htmx = client.post(
            reverse("finanzas:guardar_saldo_mes_htmx"),
            {
                "cuenta_id": str(cuenta.id),
                "anio": "2026",
                "mes": "3",
                "saldo": "1250.50",
                "notas": "Aportación marzo",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response_htmx.status_code, 200)
        self.assertIn("HX-Trigger", response_htmx.headers)

        # Verificar que el registro se guardó
        reg = RegistroSaldoMensual.objects.get(cuenta=cuenta, anio=2026, mes=3)
        self.assertEqual(reg.saldo, Decimal("1250.50"))
        self.assertEqual(reg.notas, "Aportación marzo")

    def test_graficos_no_xss_en_json_script(self) -> None:
        """Verifica que los nombres de categorías/cuentas con marcado no se inyecten como HTML/JS literal."""
        from finanzas.models import CuentaAhorro, Gasto, RegistroSaldoMensual

        payload = '</script><script>alert(1)</script>'
        carlos = Usuario.objects.create_user(email="xss@familia.com", password="password123")

        cat = Categoria.objects.create(
            nombre=f"Maliciosa {payload}",
            tipo=Categoria.Tipo.GASTO,
            color="#3BB8DB",
        )
        elem = Elemento.objects.create(categoria=cat, nombre="Elem XSS")
        Gasto.objects.create(
            usuario=carlos,
            elemento=elem,
            concepto="Compra",
            monto=Decimal("10.00"),
            fecha=timezone.localdate(),
        )

        cuenta = CuentaAhorro.objects.create(
            usuario=carlos,
            nombre=f"Cuenta {payload}",
            entidad="Test",
            tipo=CuentaAhorro.Tipo.OTRO,
        )
        RegistroSaldoMensual.objects.create(cuenta=cuenta, anio=2026, mes=1, saldo=Decimal("100.00"))

        client = Client()
        client.force_login(carlos)

        for url_name, kwargs in [
            ("finanzas:dashboard", {}),
            ("finanzas:ahorros", {"anio": "2026"}),
        ]:
            response = client.get(reverse(url_name), kwargs)
            self.assertEqual(response.status_code, 200)
            content = response.content.decode("utf-8")
            self.assertNotIn(payload, content)

    def test_seed_data_bloqueado_fuera_de_debug(self) -> None:
        """Verifica que seed_data se bloquea en entornos no DEBUG salvo con el flag --force."""
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("seed_data")

    def test_next_url_evita_open_redirect(self) -> None:
        """Verifica que el parámetro 'next' solo permita redirecciones a hosts internos."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="redirect@familia.com", password="password123")
        cat = Categoria.objects.create(nombre="Ingresos Redirect", tipo=Categoria.Tipo.INGRESO)
        elem = Elemento.objects.create(categoria=cat, nombre="Nómina")
        cat_gasto = Categoria.objects.create(nombre="Gastos Redirect", tipo=Categoria.Tipo.GASTO)
        elem_gasto = Elemento.objects.create(categoria=cat_gasto, nombre="Compra")

        client = Client()
        client.force_login(carlos)

        # next externo -> debe caer al fallback interno (cuentas)
        response = client.post(
            reverse("finanzas:ingreso_create"),
            {
                "elemento": elem.id,
                "monto": "100.00",
                "fecha": date.today().isoformat(),
                "descripcion": "",
                "notas": "",
                "next": "https://evil.example.com/robo",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("finanzas:cuentas"), response["Location"])
        self.assertNotIn("evil.example.com", response["Location"])

        # next interno relativo -> se respeta
        response = client.post(
            reverse("finanzas:gasto_create"),
            {
                "categoria": cat_gasto.id,
                "concepto": "Compra",
                "elemento": elem_gasto.id,
                "monto": "20.00",
                "fecha": date.today().isoformat(),
                "es_fijo": "",
                "notas": "",
                "next": "/cuentas/",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertIn("/cuentas/", response["Location"])

    def test_gasto_tarjeta_concepto_automatico_y_elementos_filtrados(self) -> None:
        """Verifica que en la categoría de tarjetas solo aparecen sus elementos y el concepto se genera solo."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="tarjeta@familia.com", password="password123")
        cat_tarjeta = Categoria.objects.create(nombre="Tarjetas de Crédito", tipo=Categoria.Tipo.GASTO, es_tarjeta=True)
        elem_visa = Elemento.objects.create(categoria=cat_tarjeta, nombre="Tarjeta Visa Oro")
        Elemento.objects.create(categoria=cat_tarjeta, nombre="Tarjeta Mastercard")

        cat_casa = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO)
        elem_luz = Elemento.objects.create(categoria=cat_casa, nombre="Electricidad")

        client = Client()
        client.force_login(carlos)

        # El desplegable de elementos solo ofrece los de la categoría de tarjetas
        response = client.get(reverse("finanzas:gasto_create"), {"categoria": cat_tarjeta.id})
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(
            list(form.fields["elemento"].queryset.values_list("nombre", flat=True)),
            ["Tarjeta Mastercard", "Tarjeta Visa Oro"],
        )

        # El concepto se autogenera: liquidación del mes anterior (se paga el día 1 del mes siguiente)
        response = client.post(
            reverse("finanzas:gasto_create"),
            {
                "categoria": cat_tarjeta.id,
                "elemento": elem_visa.id,
                "monto": "510.00",
                "fecha": date(2026, 3, 1).isoformat(),
                "es_fijo": "",
                "notas": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        gasto = Gasto.objects.get(elemento=elem_visa)
        self.assertEqual(gasto.concepto, "Liquidación Tarjetas de Crédito (02/2026)")
        self.assertEqual(gasto.monto, Decimal("510.00"))

        # En el resto de categorías el concepto sigue siendo obligatorio
        response = client.post(
            reverse("finanzas:gasto_create"),
            {
                "categoria": cat_casa.id,
                "elemento": elem_luz.id,
                "monto": "50.00",
                "fecha": date.today().isoformat(),
                "es_fijo": "",
                "notas": "",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("concepto", response.context["form"].errors)

    def test_gasto_elemento_fijo_concepto_y_recurrencia_automaticas(self) -> None:
        """En un elemento recurrente no se pide concepto: se autogenera y el gasto queda marcado como fijo."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="hipo@familia.com", password="password123")
        cat = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO)
        elem = Elemento.objects.create(categoria=cat, nombre="Hipoteca / Alquiler", es_fijo=True)

        client = Client()
        client.force_login(carlos)

        response = client.post(
            reverse("finanzas:gasto_create"),
            {
                "categoria": cat.id,
                "elemento": elem.id,
                "monto": "850.00",
                "fecha": date(2026, 3, 15).isoformat(),
                "concepto": "",
                "es_fijo": "",
                "notas": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        gasto = Gasto.objects.get(elemento=elem)
        self.assertEqual(gasto.concepto, "Cuota Hipoteca / Alquiler (03/2026)")
        self.assertTrue(gasto.es_fijo)

    def test_gasto_elemento_fijo_marca_recurrente_automatico(self) -> None:
        """Si el elemento ya es un compromiso fijo, el gasto se marca como recurrente sin preguntar."""
        carlos = Usuario.objects.create_user(email="fin@familia.com", password="password123")
        cat = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO)
        hipoteca = Elemento.objects.create(categoria=cat, nombre="Hipoteca / Alquiler", es_fijo=True)
        Elemento.objects.create(categoria=cat, nombre="Compra puntual", es_fijo=False)

        client = Client()
        client.force_login(carlos)

        response = client.get(reverse("finanzas:gasto_create"), {"elemento": hipoteca.id})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].fields["es_fijo"].initial)

        # Un elemento no fijo no fuerza el check de recurrencia
        no_fijo = Elemento.objects.get(nombre="Compra puntual")
        response = client.get(reverse("finanzas:gasto_create"), {"elemento": no_fijo.id})
        self.assertFalse(response.context["form"].fields["es_fijo"].initial)

        # El mapa del desplegable dependiente informa si cada elemento es fijo
        config = response.context["gasto_config"]["elementos_por_categoria"][str(cat.id)]
        self.assertEqual(
            {el["nombre"]: el["es_fijo"] for el in config},
            {"Compra puntual": False, "Hipoteca / Alquiler": True},
        )

    def test_elemento_finalizado_se_excluye_del_formulario_de_gasto(self) -> None:
        """Verifica que un elemento marcado como finalizado no se ofrezca para registrar nuevos gastos."""
        from datetime import date

        carlos = Usuario.objects.create_user(email="fin@familia.com", password="password123")
        cat, _ = Categoria.objects.get_or_create(
            nombre="Préstamos & Financiaciones",
            tipo=Categoria.Tipo.GASTO,
        )
        Elemento.objects.create(
            categoria=cat,
            nombre="Hipoteca / Alquiler",
            finalizado=True,
            fecha_finalizacion=date(2026, 5, 1),
        )
        Elemento.objects.create(categoria=cat, nombre="Préstamo Coche")

        client = Client()
        client.force_login(carlos)

        response = client.get(reverse("finanzas:gasto_create"), {"categoria": cat.id})
        self.assertEqual(response.status_code, 200)
        form = response.context["form"]
        self.assertEqual(
            list(form.fields["elemento"].queryset.values_list("nombre", flat=True)),
            ["Préstamo Coche"],
        )

        # La hipoteca finalizada tampoco aparece en el mapa de elementos del desplegable dependiente
        self.assertEqual(
            [el["nombre"] for el in response.context["gasto_config"]["elementos_por_categoria"].get(str(cat.id), [])],
            ["Préstamo Coche"],
        )

    def test_guardar_saldo_mensual_htmx_validacion_estricta(self) -> None:
        """Verifica que el endpoint de guardar saldo rechace valores negativos o inválidos y acepte saldos válidos o borrado."""
        user = Usuario.objects.create_user(email="ahorros_seguridad@familia.com", password="password123")
        cuenta = CuentaAhorro.objects.create(
            usuario=user,
            nombre="Cuenta Seguridad",
            entidad="Banco Test",
        )

        client = Client()
        client.force_login(user)

        url = reverse("finanzas:guardar_saldo_mes_htmx")

        # 1. Guardar saldo válido positivo
        res1 = client.post(url, {
            "cuenta_id": cuenta.id,
            "anio": 2026,
            "mes": 3,
            "saldo": "1500.50",
            "notas": "Saldo marzo",
        })
        self.assertEqual(res1.status_code, 200)
        reg = RegistroSaldoMensual.objects.filter(cuenta=cuenta, anio=2026, mes=3).first()
        self.assertIsNotNone(reg)
        self.assertEqual(reg.saldo, Decimal("1500.50"))

        # 2. Intentar guardar saldo negativo (debe devolver 400 y no actualizar el valor)
        res2 = client.post(url, {
            "cuenta_id": cuenta.id,
            "anio": 2026,
            "mes": 3,
            "saldo": "-350.00",
            "notas": "Saldo negativo no permitido",
        })
        self.assertEqual(res2.status_code, 400)
        reg.refresh_from_db()
        self.assertEqual(reg.saldo, Decimal("1500.50"))  # Permanece sin alterar

        # 2b. Intentar guardar texto no numérico (debe devolver 400 y no alterar el valor)
        res2b = client.post(url, {
            "cuenta_id": cuenta.id,
            "anio": 2026,
            "mes": 3,
            "saldo": "abc",
            "notas": "No numérico",
        })
        self.assertEqual(res2b.status_code, 400)
        reg.refresh_from_db()
        self.assertEqual(reg.saldo, Decimal("1500.50"))

        # 3. Enviar string vacío (debe eliminar el registro)
        res3 = client.post(url, {
            "cuenta_id": cuenta.id,
            "anio": 2026,
            "mes": 3,
            "saldo": "",
            "notas": "",
        })
        self.assertEqual(res3.status_code, 200)
        self.assertFalse(RegistroSaldoMensual.objects.filter(cuenta=cuenta, anio=2026, mes=3).exists())

    def test_elemento_mes_detalle_modal_muestra_concepto_y_elemento(self) -> None:
        """Verifica que el popup modal de apuntes del mes muestre el concepto específico del gasto junto a su elemento."""
        user = Usuario.objects.create_user(email="modal_concepto@familia.com", password="password123")
        cat = Categoria.objects.create(nombre="Ocio y Restauración", tipo=Categoria.Tipo.GASTO)
        elem = Elemento.objects.create(categoria=cat, nombre="Restaurantes")
        
        gasto = Gasto.objects.create(
            usuario=user,
            elemento=elem,
            concepto="Cena Aniversario Especial",
            monto=Decimal("85.50"),
            fecha=timezone.localdate().replace(day=10),
            es_fijo=False,
            notas="Mesa reservada en la terraza",
        )

        client = Client()
        client.force_login(user)

        hoy = timezone.localdate()
        url = reverse("finanzas:elemento_mes_detalle_htmx")
        response = client.get(
            url,
            {
                "elemento_id": elem.id,
                "anio": hoy.year,
                "mes": hoy.month,
                "tipo": "gasto",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(response.status_code, 200)
        # Debe contener tanto el concepto específico como el nombre del elemento y las notas
        self.assertContains(response, "Cena Aniversario Especial")
        self.assertContains(response, "Restaurantes")
        self.assertContains(response, "85,50")
        self.assertContains(response, "Mesa reservada en la terraza")


class FormatoFechaFormulariosTests(TestCase):
    """Verifica que todos los formularios acepten y rendericen fechas en formato dd/mm/yyyy."""

    def setUp(self) -> None:
        self.user = Usuario.objects.create_user(
            email="test_fechas@familia.com",
            first_name="Tester",
            password="password123",
        )
        self.cat_ingreso = Categoria.objects.create(
            nombre="Nóminas Test",
            tipo=Categoria.Tipo.INGRESO,
        )
        self.cat_gasto = Categoria.objects.create(
            nombre="Hogar Test",
            tipo=Categoria.Tipo.GASTO,
        )
        self.elem_ingreso = Elemento.objects.create(
            categoria=self.cat_ingreso,
            nombre="Nómina Tester",
        )
        self.elem_gasto = Elemento.objects.create(
            categoria=self.cat_gasto,
            nombre="Luz Test",
        )

    def test_ingreso_form_acepta_dd_mm_yyyy(self) -> None:
        from datetime import date
        from finanzas.forms import IngresoForm
        form = IngresoForm(data={
            "elemento": self.elem_ingreso.id,
            "monto": "1500.50",
            "fecha": "25/12/2026",
            "descripcion": "Paga extra",
        })
        self.assertTrue(form.is_valid(), form.errors)
        ingreso = form.save(commit=False)
        self.assertEqual(ingreso.fecha, date(2026, 12, 25))

    def test_gasto_form_acepta_dd_mm_yyyy(self) -> None:
        from datetime import date
        from finanzas.forms import GastoForm
        form = GastoForm(data={
            "categoria": self.cat_gasto.id,
            "elemento": self.elem_gasto.id,
            "concepto": "Factura Diciembre",
            "monto": "85.20",
            "fecha": "15/03/2026",
        })
        self.assertTrue(form.is_valid(), form.errors)
        gasto = form.save(commit=False)
        self.assertEqual(gasto.fecha, date(2026, 3, 15))

    def test_elemento_form_acepta_dd_mm_yyyy(self) -> None:
        from datetime import date
        from finanzas.forms import ElementoForm
        form = ElementoForm(data={
            "categoria": self.cat_gasto.id,
            "nombre": "Préstamo Reforma",
            "finalizado": True,
            "fecha_finalizacion": "30/06/2026",
        })
        self.assertTrue(form.is_valid(), form.errors)
        elem = form.save()
        self.assertEqual(elem.fecha_finalizacion, date(2026, 6, 30))

    def test_seguro_form_acepta_dd_mm_yyyy(self) -> None:
        from datetime import date
        from seguros.forms import SeguroForm
        from seguros.models import Seguro
        form = SeguroForm(data={
            "ramo": Seguro.Ramo.HOGAR,
            "compania": "Mapfre Test",
            "numero_poliza": "POL-999",
            "bien_asegurado": "Vivienda Test",
            "fecha_inicio": "01/01/2026",
            "fecha_vencimiento": "01/01/2027",
            "periodicidad": Seguro.Periodicidad.ANUAL,
            "prima_actual": "320.00",
            "activo": True,
        })
        self.assertTrue(form.is_valid(), form.errors)
        seguro = form.save()
        self.assertEqual(seguro.fecha_inicio, date(2026, 1, 1))
        self.assertEqual(seguro.fecha_vencimiento, date(2027, 1, 1))

    def test_pago_seguro_form_acepta_dd_mm_yyyy(self) -> None:
        from datetime import date
        from seguros.forms import PagoSeguroGastoForm
        form = PagoSeguroGastoForm(data={
            "fecha": "15/05/2026",
            "monto": "250.00",
            "concepto": "Recibo Anual",
        })
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.cleaned_data["fecha"], date(2026, 5, 15))

    def test_widget_renderiza_formato_dd_mm_yyyy(self) -> None:
        from datetime import date
        from finanzas.forms import IngresoForm
        ingreso = Ingreso(elemento=self.elem_ingreso, monto=Decimal("100"), fecha=date(2026, 7, 28))
        form = IngresoForm(instance=ingreso)
        html = form["fecha"].as_widget()
        self.assertIn('value="28/07/2026"', html)
        self.assertIn('placeholder="dd/mm/aaaa"', html)
        self.assertIn('datepicker', html)

    def test_cuentas_usabilidad_componentes(self) -> None:
        """Verifica que la página de Cuentas incluya los componentes de usabilidad mejorados."""
        client = Client()
        client.force_login(self.user)
        response = client.get(reverse("finanzas:cuentas"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "filtro-cuentas-input")
        self.assertContains(response, "trimestre-btn")
        self.assertContains(response, "categoria-card")
        self.assertContains(response, "cat-chevron")
        self.assertContains(response, "chartCuentasAnual")
        self.assertContains(response, "btn-toggle-grafico")

        # Verificar que el servicio devuelva mes_actual y es_anio_actual
        resumen = response.context["resumen_anual"]
        self.assertIn("mes_actual", resumen)
        self.assertIn("es_anio_actual", resumen)

    def test_cuentas_paneles_colapsados_por_defecto(self) -> None:
        """Verifica que todos los paneles de categorías en Cuentas inicien agrupados (colapsados)."""
        client = Client()
        client.force_login(self.user)

        for url in (
            reverse("finanzas:cuentas"),
            reverse("finanzas:cuentas_mes_htmx"),
        ):
            response = client.get(url)
            self.assertEqual(response.status_code, 200)
            html = response.content.decode("utf-8")
            self.assertIn("cat-content-body hidden", html)
            self.assertNotIn('class="cat-content-body transition-all', html)
            self.assertIn("cat-chevron -rotate-90", html)
            self.assertIn('aria-expanded="false"', html)


class ElementoMedioPagoWorkflowTests(TestCase):
    """Verifica que el medio de pago se defina a nivel de Elemento y se propague automáticamente al Gasto."""

    def setUp(self) -> None:
        self.user = Usuario.objects.create_user(
            email="medio_pago@familia.com",
            first_name="Tester",
            password="password123",
        )
        self.cat_hogar = Categoria.objects.create(
            nombre="Gastos Hogar",
            tipo=Categoria.Tipo.GASTO,
        )
        self.cat_super = Categoria.objects.create(
            nombre="Supermercado",
            tipo=Categoria.Tipo.GASTO,
        )
        self.cat_tarjeta = Categoria.objects.create(
            nombre="Tarjetas de Crédito",
            tipo=Categoria.Tipo.ESPECIAL_TARJETA,
        )
        self.elem_luz = Elemento.objects.create(
            categoria=self.cat_hogar,
            nombre="Electricidad Iberdrola",
            medio_pago=Elemento.MedioPago.DOMICILIADO,
        )
        self.elem_mercadona = Elemento.objects.create(
            categoria=self.cat_super,
            nombre="Mercadona",
            medio_pago=Elemento.MedioPago.TARJETA,
        )
        self.elem_tarjeta_ing = Elemento.objects.create(
            categoria=self.cat_tarjeta,
            nombre="Tarjeta ING",
            medio_pago=Elemento.MedioPago.LIQUIDACION_TARJETA,
        )

    def test_elemento_default_medio_pago(self) -> None:
        """Un elemento creado sin medio_pago explícito debe tener DOMICILIADO por defecto."""
        elem = Elemento.objects.create(categoria=self.cat_hogar, nombre="Agua Canal")
        self.assertEqual(elem.medio_pago, Elemento.MedioPago.DOMICILIADO)

    def test_gasto_form_adopta_medio_pago_del_elemento(self) -> None:
        """Al inicializar GastoForm con un elemento, initial['medio_pago'] toma el valor del elemento."""
        from finanzas.forms import GastoForm

        form_luz = GastoForm(initial={"categoria": self.cat_hogar.id, "elemento": self.elem_luz.id})
        self.assertEqual(form_luz.fields["medio_pago"].initial, Elemento.MedioPago.DOMICILIADO)

        form_super = GastoForm(initial={"categoria": self.cat_super.id, "elemento": self.elem_mercadona.id})
        self.assertEqual(form_super.fields["medio_pago"].initial, Elemento.MedioPago.TARJETA)

    def test_gasto_guarda_automaticamente_medio_pago_del_elemento_si_no_se_indica(self) -> None:
        """Al guardar un gasto sin enviar medio_pago explícito, se asigna el del elemento."""
        from finanzas.forms import GastoForm

        form = GastoForm(data={
            "categoria": self.cat_super.id,
            "elemento": self.elem_mercadona.id,
            "concepto": "Compra semanal",
            "monto": "120.50",
            "fecha": "10/05/2026",
        })
        self.assertTrue(form.is_valid(), form.errors)
        gasto = form.save()
        self.assertEqual(gasto.medio_pago, Elemento.MedioPago.TARJETA)

    def test_gasto_permite_sobrescribir_medio_pago(self) -> None:
        """El usuario puede cambiar el medio de pago a EFECTIVO aunque el elemento sea TARJETA."""
        from finanzas.forms import GastoForm

        form = GastoForm(data={
            "categoria": self.cat_super.id,
            "elemento": self.elem_mercadona.id,
            "concepto": "Compra en efectivo",
            "monto": "25.00",
            "fecha": "12/05/2026",
            "medio_pago": Elemento.MedioPago.EFECTIVO,
        })
        self.assertTrue(form.is_valid(), form.errors)
        gasto = form.save()
        self.assertEqual(gasto.medio_pago, Elemento.MedioPago.EFECTIVO)

    def test_gasto_create_view_recibe_configuracion_medio_pago(self) -> None:
        """La vista de creación incluye el campo medio_pago en elementos_por_categoria para el JS."""
        client = Client()
        client.force_login(self.user)
        response = client.get(reverse("finanzas:gasto_create"))
        self.assertEqual(response.status_code, 200)
        config = response.context["gasto_config"]
        elementos_super = config["elementos_por_categoria"][str(self.cat_super.id)]
        elem_data = next(e for e in elementos_super if e["id"] == self.elem_mercadona.id)
        self.assertEqual(elem_data["medio_pago"], Elemento.MedioPago.TARJETA)

    def test_administracion_muestra_medio_pago_habitual(self) -> None:
        """La tabla de elementos en administración muestra la insignia de medio de pago habitual."""
        client = Client()
        client.force_login(self.user)
        response = client.get(reverse("finanzas:administracion"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Medio de Pago Habitual")
        self.assertContains(response, "Tarjeta (desglose)")
        self.assertContains(response, "Domiciliado")


class AhorroRealYTransferenciasTests(TestCase):
    """Verifica el cálculo de ahorro real desde CuentaAhorro, arrastre de saldos y TransferenciaAhorro."""

    def setUp(self) -> None:
        self.user = Usuario.objects.create_user(
            email="ahorro_real@familia.com",
            first_name="Kike",
            password="password123",
        )
        self.cat_ing = Categoria.objects.create(nombre="Nóminas", tipo=Categoria.Tipo.INGRESO)
        self.elem_ing = Elemento.objects.create(categoria=self.cat_ing, nombre="Nómina")
        self.cat_gas = Categoria.objects.create(nombre="Hogar", tipo=Categoria.Tipo.GASTO, color="#015F78")
        self.elem_gas = Elemento.objects.create(categoria=self.cat_gas, nombre="Luz")

        self.cuenta_a = CuentaAhorro.objects.create(
            usuario=self.user,
            nombre="Cuenta Naranja",
            entidad="ING",
            tipo=CuentaAhorro.Tipo.CUENTA_REMUNERADA,
            color="#3BB8DB",
        )
        self.cuenta_b = CuentaAhorro.objects.create(
            usuario=self.user,
            nombre="Inversión",
            entidad="Trade Republic",
            tipo=CuentaAhorro.Tipo.INVERSION,
            color="#8B5CF6",
        )

    def test_ahorro_real_en_dashboard_y_comparativa_anual(self) -> None:
        """El ahorro del dashboard y la comparativa anual sale de CuentaAhorro, no de Ingresos - Gastos."""
        from datetime import date

        Ingreso.objects.create(usuario=self.user, elemento=self.elem_ing, monto=Decimal("5000.00"), fecha=date(2025, 6, 1))
        Gasto.objects.create(usuario=self.user, elemento=self.elem_gas, concepto="Gasto 2025", monto=Decimal("2000.00"), fecha=date(2025, 6, 10))
        Ingreso.objects.create(usuario=self.user, elemento=self.elem_ing, monto=Decimal("6000.00"), fecha=date(2026, 6, 1))
        Gasto.objects.create(usuario=self.user, elemento=self.elem_gas, concepto="Gasto 2026", monto=Decimal("4000.00"), fecha=date(2026, 6, 10))

        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2025, mes=12, saldo=Decimal("1000.00"))
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=12, saldo=Decimal("2600.00"))

        comp = FinanzasService.get_comparativa_anual()
        f25 = comp["filas_por_anio"][2025]
        f26 = comp["filas_por_anio"][2026]

        # Balance operativo vs ahorro real en cuentas
        self.assertEqual(f25["balance"], Decimal("3000.00"))
        self.assertEqual(f25["ahorro"], Decimal("1000.00"))
        self.assertEqual(f26["balance"], Decimal("2000.00"))
        self.assertEqual(f26["ahorro"], Decimal("2600.00"))
        self.assertEqual(f26["ahorro_variacion"], Decimal("1600.00"))
        self.assertEqual(comp["graficos"]["ahorro"], [1000.0, 2600.0])
        self.assertEqual(comp["graficos"]["balance"], [3000.0, 2000.0])

    def test_arrastre_saldo_faltante_y_cero_explicito(self) -> None:
        """Arrastra el último saldo si falta una cuenta en un mes, pero respeta saldo explícito 0.00 y no proyecta meses vacíos."""
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=11, saldo=Decimal("500.00"))
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_b, anio=2026, mes=11, saldo=Decimal("1000.00"))
        # En diciembre falta cuenta_b -> debe arrastrar 1000.00
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=12, saldo=Decimal("600.00"))
        # En enero 2027 cuenta_b se registra explícitamente a 0.00 -> NO debe arrastrar 1000.00
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2027, mes=1, saldo=Decimal("600.00"))
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_b, anio=2027, mes=1, saldo=Decimal("0.00"))

        saldos = FinanzasService._calcular_saldos_consolidados_por_mes()
        self.assertEqual(saldos[(2026, 11)]["total"], Decimal("1500.00"))
        self.assertFalse(saldos[(2026, 11)]["tiene_arrastre"])
        self.assertEqual(saldos[(2026, 12)]["total"], Decimal("1600.00"))
        self.assertTrue(saldos[(2026, 12)]["tiene_arrastre"])
        self.assertEqual(saldos[(2027, 1)]["total"], Decimal("600.00"))
        self.assertFalse(saldos[(2027, 1)]["tiene_arrastre"])
        # Meses sin ningún registro no se proyectan
        self.assertNotIn((2027, 2), saldos)

    def test_conciliacion_transferencias_no_altera_ingresos_ni_gastos(self) -> None:
        """Aportaciones y retiradas cuadran cuenta corriente y calculan rendimiento sin alterar ingresos/gastos."""
        from datetime import date

        Ingreso.objects.create(usuario=self.user, elemento=self.elem_ing, monto=Decimal("4000.00"), fecha=date(2026, 3, 1))
        Gasto.objects.create(usuario=self.user, elemento=self.elem_gas, concepto="Alquiler", monto=Decimal("2500.00"), fecha=date(2026, 3, 5))

        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=2, saldo=Decimal("1000.00"))
        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=3, saldo=Decimal("1950.00"))

        TransferenciaAhorro.objects.create(
            usuario=self.user,
            cuenta=self.cuenta_a,
            tipo=TransferenciaAhorro.Tipo.APORTACION,
            monto=Decimal("1200.00"),
            fecha=date(2026, 3, 10),
            concepto="Ahorro mensual",
        )
        TransferenciaAhorro.objects.create(
            usuario=self.user,
            cuenta=self.cuenta_a,
            tipo=TransferenciaAhorro.Tipo.RETIRADA,
            monto=Decimal("300.00"),
            fecha=date(2026, 3, 20),
            concepto="Imprevisto",
        )

        kpis = FinanzasService.calcular_kpis(date(2026, 3, 1), date(2026, 4, 1))
        self.assertEqual(kpis["total_ingresos"], Decimal("4000.00"))
        self.assertEqual(kpis["total_gastos"], Decimal("2500.00"))
        self.assertEqual(kpis["balance_operativo"], Decimal("1500.00"))
        self.assertEqual(kpis["transferencias"]["aportaciones"], Decimal("1200.00"))
        self.assertEqual(kpis["transferencias"]["retiradas"], Decimal("300.00"))
        self.assertEqual(kpis["transferencias"]["neto"], Decimal("900.00"))
        # Cuenta corriente = 1500 - 900 = 600
        self.assertEqual(kpis["variacion_cuenta_corriente"], Decimal("600.00"))
        # Saldo real pasó de 1000 a 1950 (+950); transferido neto = 900 -> rendimiento = +50
        self.assertEqual(kpis["ahorro_total_cuentas"], Decimal("1950.00"))
        self.assertEqual(kpis["variacion_ahorro_cuentas"], Decimal("950.00"))
        self.assertEqual(kpis["rendimiento_ahorro"], Decimal("50.00"))

    def test_transferencia_crud_y_actualizar_saldo_automatico(self) -> None:
        """Verifica alta con fecha dd/mm/yyyy, actualización automática de saldo, edición y borrado."""
        from datetime import date

        RegistroSaldoMensual.objects.create(cuenta=self.cuenta_a, anio=2026, mes=4, saldo=Decimal("2000.00"))

        client = Client()
        client.force_login(self.user)

        # 1. Crear aportación con actualizar_saldo=True en mes 5 (debe partir del saldo previo de mes 4: 2000 + 500 = 2500)
        res_create = client.post(
            reverse("finanzas:transferencia_create"),
            {
                "cuenta": self.cuenta_a.id,
                "tipo": TransferenciaAhorro.Tipo.APORTACION,
                "monto": "500.00",
                "fecha": "15/05/2026",
                "concepto": "Aportación mayo",
                "notas": "",
                "actualizar_saldo": "on",
            },
        )
        self.assertEqual(res_create.status_code, 302)
        transf = TransferenciaAhorro.objects.get(concepto="Aportación mayo")
        self.assertEqual(transf.fecha, date(2026, 5, 15))
        reg_mayo = RegistroSaldoMensual.objects.get(cuenta=self.cuenta_a, anio=2026, mes=5)
        self.assertEqual(reg_mayo.saldo, Decimal("2500.00"))

        # 2. Editar transferencia
        res_update = client.post(
            reverse("finanzas:transferencia_update", args=[transf.id]),
            {
                "cuenta": self.cuenta_a.id,
                "tipo": TransferenciaAhorro.Tipo.APORTACION,
                "monto": "550.00",
                "fecha": "16/05/2026",
                "concepto": "Aportación mayo editada",
                "notas": "Nota",
            },
        )
        self.assertEqual(res_update.status_code, 302)
        transf.refresh_from_db()
        self.assertEqual(transf.monto, Decimal("550.00"))

        # 3. Eliminar transferencia
        res_delete = client.post(reverse("finanzas:transferencia_delete", args=[transf.id]))
        self.assertEqual(res_delete.status_code, 302)
        self.assertFalse(TransferenciaAhorro.objects.filter(id=transf.id).exists())

    def test_periodo_anterior_exacto_y_distribucion_filtrada_por_mes(self) -> None:
        """Verifica que marzo compara contra febrero exacto y que la distribución del donut respeta el mes."""
        from datetime import date

        prev_ini, prev_fin = FinanzasService._calcular_periodo_anterior(date(2026, 3, 1), date(2026, 4, 1))
        self.assertEqual((prev_ini, prev_fin), (date(2026, 2, 1), date(2026, 3, 1)))

        prev_ini_an, prev_fin_an = FinanzasService._calcular_periodo_anterior(date(2026, 1, 1), date(2027, 1, 1))
        self.assertEqual((prev_ini_an, prev_fin_an), (date(2025, 1, 1), date(2026, 1, 1)))

        Gasto.objects.create(usuario=self.user, elemento=self.elem_gas, concepto="Enero", monto=Decimal("100.00"), fecha=date(2026, 1, 10))
        Gasto.objects.create(usuario=self.user, elemento=self.elem_gas, concepto="Marzo", monto=Decimal("250.00"), fecha=date(2026, 3, 10))

        datos_marzo = FinanzasService.get_datos_graficos_anuales(2026, mes=3)
        self.assertEqual(datos_marzo["distribucion"]["data"], [250.0])

        datos_anio = FinanzasService.get_datos_graficos_anuales(2026)
        self.assertEqual(datos_anio["distribucion"]["data"], [350.0])


class FinanzasRegresionBugsYArquitecturaTests(TestCase):
    """Tests de regresión para DeleteView.form_valid, ?tipo=, y Categoria.es_tarjeta."""

    def setUp(self) -> None:
        self.user = Usuario.objects.create_user(email="reg_fin@familia.com", password="password123")
        self.client.force_login(self.user)

    def test_categoria_delete_bloquea_borrado_si_tiene_elementos(self) -> None:
        cat = Categoria.objects.create(nombre="Hogar Protegida", tipo=Categoria.Tipo.GASTO)
        Elemento.objects.create(categoria=cat, nombre="Luz")

        resp = self.client.post(reverse("finanzas:categoria_delete", args=[cat.id]), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(Categoria.objects.filter(id=cat.id).exists())
        self.assertContains(resp, "No se puede eliminar la categoría")

    def test_elemento_delete_bloquea_borrado_si_tiene_apuntes(self) -> None:
        cat = Categoria.objects.create(nombre="Hogar Elem", tipo=Categoria.Tipo.GASTO)
        elem = Elemento.objects.create(categoria=cat, nombre="Agua")
        Gasto.objects.create(
            usuario=self.user,
            elemento=elem,
            concepto="Recibo agua",
            monto=Decimal("40.00"),
            fecha=timezone.localdate(),
        )

        resp = self.client.post(reverse("finanzas:elemento_delete", args=[elem.id]), follow=True)
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(Elemento.objects.filter(id=elem.id).exists())
        self.assertContains(resp, "No se puede eliminar el elemento")

    def test_ingreso_y_gasto_delete_htmx_devuelven_204_y_hx_refresh(self) -> None:
        cat_ing = Categoria.objects.create(nombre="Ing HTMX", tipo=Categoria.Tipo.INGRESO)
        elem_ing = Elemento.objects.create(categoria=cat_ing, nombre="Nómina")
        ing = Ingreso.objects.create(
            usuario=self.user, elemento=elem_ing, monto=Decimal("1000.00"), fecha=timezone.localdate()
        )

        resp_ing = self.client.post(
            reverse("finanzas:ingreso_delete", args=[ing.id]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(resp_ing.status_code, 204)
        self.assertEqual(resp_ing.headers.get("HX-Refresh"), "true")
        self.assertFalse(Ingreso.objects.filter(id=ing.id).exists())

        cat_gas = Categoria.objects.create(nombre="Gas HTMX", tipo=Categoria.Tipo.GASTO)
        elem_gas = Elemento.objects.create(categoria=cat_gas, nombre="Café")
        gas = Gasto.objects.create(
            usuario=self.user,
            elemento=elem_gas,
            concepto="Café",
            monto=Decimal("2.50"),
            fecha=timezone.localdate(),
        )

        resp_gas = self.client.post(
            reverse("finanzas:gasto_delete", args=[gas.id]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(resp_gas.status_code, 204)
        self.assertEqual(resp_gas.headers.get("HX-Refresh"), "true")
        self.assertFalse(Gasto.objects.filter(id=gas.id).exists())

    def test_categoria_create_preselecciona_tipo_desde_query_param(self) -> None:
        resp_ing = self.client.get(reverse("finanzas:categoria_create"), {"tipo": Categoria.Tipo.INGRESO})
        self.assertEqual(resp_ing.status_code, 200)
        self.assertEqual(resp_ing.context["form"].initial.get("tipo"), Categoria.Tipo.INGRESO)

        resp_gas = self.client.get(reverse("finanzas:categoria_create"), {"tipo": Categoria.Tipo.GASTO})
        self.assertEqual(resp_gas.context["form"].initial.get("tipo"), Categoria.Tipo.GASTO)

    def test_categoria_es_tarjeta_renombrada_mantiene_prioridad_y_liquidacion(self) -> None:
        from datetime import date

        cat_casa = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO)
        cat_visa = Categoria.objects.create(
            nombre="Visa / Mastercard", tipo=Categoria.Tipo.GASTO, es_tarjeta=True
        )
        elem_visa = Elemento.objects.create(categoria=cat_visa, nombre="Visa Oro")

        orden = [c.nombre for c in FinanzasService.get_categorias_gasto_queryset()]
        self.assertEqual(orden[0], "Visa / Mastercard")
        self.assertEqual(orden[1], "Gastos Casa")

        resp = self.client.post(
            reverse("finanzas:gasto_create"),
            {
                "categoria": cat_visa.id,
                "elemento": elem_visa.id,
                "monto": "420.00",
                "fecha": date(2026, 4, 1).isoformat(),
                "concepto": "",
            },
        )
        self.assertEqual(resp.status_code, 302)
        gasto = Gasto.objects.get(elemento=elem_visa)
        self.assertEqual(gasto.medio_pago, Gasto.MedioPago.LIQUIDACION_TARJETA)
        self.assertEqual(gasto.concepto, "Liquidación Visa / Mastercard (03/2026)")


class FinanzasBloque4Y5Tests(TestCase):
    """Pruebas para Movimientos, Precarga Fijos, Presupuestos, Alertas, Ahorros y Exportación CSV."""

    def setUp(self) -> None:
        self.user = Usuario.objects.create_user(email="b45@familia.com", password="password123")
        self.client.force_login(self.user)
        self.cat_ing = Categoria.objects.create(nombre="Ingresos", tipo=Categoria.Tipo.INGRESO)
        self.elem_ing = Elemento.objects.create(categoria=self.cat_ing, nombre="Nómina", es_fijo=True)
        self.cat_casa = Categoria.objects.create(nombre="Gastos Casa", tipo=Categoria.Tipo.GASTO, color="#015F78")
        self.elem_luz = Elemento.objects.create(categoria=self.cat_casa, nombre="Luz", es_fijo=True)
        self.elem_agua = Elemento.objects.create(categoria=self.cat_casa, nombre="Agua", es_fijo=False)

    def test_movimientos_globales_filtros_y_export_csv_sanitizado(self) -> None:
        from datetime import date

        cuenta = CuentaAhorro.objects.create(usuario=self.user, nombre="Reserva", entidad="ING")
        Ingreso.objects.create(usuario=self.user, elemento=self.elem_ing, monto=Decimal("2000.00"), fecha=date(2026, 2, 1), descripcion="Nómina Feb")
        Gasto.objects.create(
            usuario=self.user,
            elemento=self.elem_luz,
            concepto="=SUM(A1:A2) Factura",
            monto=Decimal("90.00"),
            fecha=date(2026, 2, 5),
            medio_pago=Gasto.MedioPago.DOMICILIADO,
        )
        TransferenciaAhorro.objects.create(
            usuario=self.user,
            cuenta=cuenta,
            tipo=TransferenciaAhorro.Tipo.APORTACION,
            monto=Decimal("300.00"),
            fecha=date(2026, 2, 10),
            concepto="Ahorro mensual",
        )

        # Vista Movimientos con todos los tipos
        resp = self.client.get(reverse("finanzas:movimientos"), {"anio": "2026"})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.context["resumen_movimientos"]["num_resultados"], 3)

        # Filtro solo transferencias vía HTMX
        resp_tr = self.client.get(
            reverse("finanzas:tabla_transacciones_htmx"),
            {"anio": "2026", "tipo": "TRANSFERENCIA"},
        )
        self.assertEqual(resp_tr.status_code, 200)
        self.assertContains(resp_tr, "Ahorro mensual")
        self.assertNotContains(resp_tr, "Nómina Feb")

        # Exportación CSV sanitiza fórmulas peligrosas y usa BOM + ';'
        resp_csv = self.client.get(reverse("finanzas:movimientos_exportar_csv"), {"anio": "2026"})
        self.assertEqual(resp_csv.status_code, 200)
        self.assertTrue(resp_csv["Content-Type"].startswith("text/csv"))
        contenido = resp_csv.content.decode("utf-8")
        self.assertTrue(contenido.startswith("\ufeff"))
        self.assertIn("'=SUM(A1:A2) Factura", contenido)

        # Exportación CSV de cuentas anual
        resp_cuentas_csv = self.client.get(reverse("finanzas:cuentas_exportar_csv"), {"anio": "2026"})
        self.assertEqual(resp_cuentas_csv.status_code, 200)
        self.assertIn("TOTAL INGRESOS", resp_cuentas_csv.content.decode("utf-8"))

    def test_precargar_fijos_crea_en_lote_y_evita_duplicados(self) -> None:
        from datetime import date

        Ingreso.objects.create(usuario=self.user, elemento=self.elem_ing, monto=Decimal("2500.00"), fecha=date(2026, 1, 5))
        Gasto.objects.create(usuario=self.user, elemento=self.elem_luz, concepto="Luz Ene", monto=Decimal("85.00"), fecha=date(2026, 1, 10))

        url = reverse("finanzas:precargar_fijos")
        resp_get = self.client.get(url, {"anio": 2026, "mes": 2})
        self.assertEqual(resp_get.status_code, 200)
        self.assertEqual(len(resp_get.context["pendientes"]), 2)

        resp_post = self.client.post(
            url,
            {
                "anio": "2026",
                "mes": "2",
                "elemento_ids": [str(self.elem_ing.id), str(self.elem_luz.id)],
                f"monto_{self.elem_ing.id}": "2500.00",
                f"fecha_{self.elem_ing.id}": "05/02/2026",
                f"concepto_{self.elem_ing.id}": "Nómina (02/2026)",
                f"monto_{self.elem_luz.id}": "88.50",
                f"fecha_{self.elem_luz.id}": "10/02/2026",
                f"concepto_{self.elem_luz.id}": "Cuota Luz (02/2026)",
                f"medio_pago_{self.elem_luz.id}": Gasto.MedioPago.DOMICILIADO,
            },
        )
        self.assertEqual(resp_post.status_code, 302)
        self.assertTrue(Ingreso.objects.filter(elemento=self.elem_ing, fecha=date(2026, 2, 5)).exists())
        self.assertTrue(Gasto.objects.filter(elemento=self.elem_luz, fecha=date(2026, 2, 10), monto=Decimal("88.50")).exists())

        # Reenviar en el mismo mes no duplica
        self.client.post(
            url,
            {
                "anio": "2026",
                "mes": "2",
                "elemento_ids": [str(self.elem_luz.id)],
                f"monto_{self.elem_luz.id}": "88.50",
                f"fecha_{self.elem_luz.id}": "10/02/2026",
                f"concepto_{self.elem_luz.id}": "Duplicado",
            },
        )
        self.assertEqual(Gasto.objects.filter(elemento=self.elem_luz, fecha__year=2026, fecha__month=2).count(), 1)

    def test_presupuestos_crud_seguimiento_y_copiar_anio(self) -> None:
        from datetime import date
        from finanzas.models import PresupuestoCategoria

        resp = self.client.post(
            reverse("finanzas:presupuestos"),
            {
                "categoria": self.cat_casa.id,
                "anio": 2026,
                "importe_mensual": "100.00",
                "notas": "Límite casa",
            },
        )
        self.assertEqual(resp.status_code, 302)
        pres = PresupuestoCategoria.objects.get(categoria=self.cat_casa, anio=2026)

        Gasto.objects.create(usuario=self.user, elemento=self.elem_luz, concepto="Luz", monto=Decimal("120.00"), fecha=date(2026, 3, 10))
        seg = FinanzasService.get_seguimiento_presupuestos(2026, mes=3)
        self.assertEqual(len(seg["items"]), 1)
        self.assertEqual(seg["items"][0]["estado"], "excedido")
        self.assertEqual(seg["items"][0]["restante"], Decimal("-20.00"))

        # Copiar de 2026 a 2027
        resp_copy = self.client.post(reverse("finanzas:presupuesto_copiar_anio"), {"anio": 2027})
        self.assertEqual(resp_copy.status_code, 302)
        self.assertTrue(PresupuestoCategoria.objects.filter(categoria=self.cat_casa, anio=2027).exists())

        # Eliminar presupuesto
        resp_del = self.client.post(reverse("finanzas:presupuesto_delete", args=[pres.id]))
        self.assertEqual(resp_del.status_code, 302)
        self.assertFalse(PresupuestoCategoria.objects.filter(id=pres.id).exists())

    def test_ahorros_meta_progreso_y_reactivar_cuenta_inactiva(self) -> None:
        activa = CuentaAhorro.objects.create(
            usuario=self.user, nombre="Meta Viaje", entidad="ING", objetivo_monto=Decimal("2000.00"), activo=True
        )
        inactiva = CuentaAhorro.objects.create(
            usuario=self.user, nombre="Cuenta Antigua", entidad="BBVA", activo=False
        )
        RegistroSaldoMensual.objects.create(cuenta=activa, anio=2026, mes=1, saldo=Decimal("1000.00"))

        resumen = FinanzasService.get_resumen_ahorros_anual(2026)
        self.assertEqual(resumen["filas_cuentas"][0]["porcentaje_meta"], Decimal("50.0"))
        self.assertEqual(resumen["matriz_por_mes"][0]["cuentas"][0]["cuenta_nombre"], "Meta Viaje")

        resp = self.client.get(reverse("finanzas:ahorros"), {"anio": 2026})
        self.assertContains(resp, "Cuenta Antigua")

        resp_react = self.client.post(reverse("finanzas:cuenta_ahorro_reactivar", args=[inactiva.id]))
        self.assertEqual(resp_react.status_code, 302)
        inactiva.refresh_from_db()
        self.assertTrue(inactiva.activo)

    def test_alertas_globales_en_dashboard(self) -> None:
        from datetime import timedelta
        from contabilidad.alertas import AlertasService

        Seguro.objects.create(
            usuario=self.user,
            ramo=Seguro.Ramo.HOGAR,
            compania="Mapfre",
            numero_poliza="AL-1",
            bien_asegurado="Casa",
            fecha_vencimiento=timezone.localdate() - timedelta(days=2),
            prima_actual=Decimal("300.00"),
            activo=True,
        )
        alertas = AlertasService.obtener_alertas()
        self.assertGreaterEqual(alertas["urgentes"], 1)
        resp = self.client.get(reverse("finanzas:dashboard"))
        self.assertContains(resp, "Avisos y Pendientes")






