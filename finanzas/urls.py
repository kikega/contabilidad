"""Enrutamiento de URLs para el módulo de Finanzas."""

from django.urls import path
from finanzas.views import (
    AdministracionView,
    AhorrosListView,
    CategoriaCreateView,
    CategoriaDeleteView,
    CategoriaUpdateView,
    CuentaAhorroCreateView,
    CuentaAhorroDeleteView,
    CuentaAhorroReactivarView,
    CuentaAhorroUpdateView,
    CuentasExportarCsvView,
    CuentasMesHtmxView,
    CuentasView,
    DashboardView,
    ElementoCreateView,
    ElementoDeleteView,
    ElementoMesDetalleHtmxView,
    ElementoUpdateView,
    GastoCreateView,
    GastoDeleteView,
    GastoUpdateView,
    GraficosDataApiView,
    GuardarSaldoMensualHtmxView,
    IngresoCreateView,
    IngresoDeleteView,
    IngresoUpdateView,
    MovimientosExportarCsvView,
    MovimientosView,
    PrecargarFijosView,
    PresupuestoCopiarAnioView,
    PresupuestoDeleteView,
    PresupuestoListView,
    PresupuestoUpdateView,
    TransaccionesTablaHtmxView,
    TransferenciaAhorroCreateView,
    TransferenciaAhorroDeleteView,
    TransferenciaAhorroUpdateView,
)

app_name = "finanzas"

urlpatterns = [
    # Dashboard principal
    path("", DashboardView.as_view(), name="dashboard"),
    path("cuentas/", CuentasView.as_view(), name="cuentas"),
    path("cuentas/mes-htmx/", CuentasMesHtmxView.as_view(), name="cuentas_mes_htmx"),
    path("cuentas/elemento-mes-detalle/", ElementoMesDetalleHtmxView.as_view(), name="elemento_mes_detalle_htmx"),
    path("cuentas/exportar-csv/", CuentasExportarCsvView.as_view(), name="cuentas_exportar_csv"),
    path("cuentas/precargar-fijos/", PrecargarFijosView.as_view(), name="precargar_fijos"),
    path("movimientos/", MovimientosView.as_view(), name="movimientos"),
    path("movimientos/exportar-csv/", MovimientosExportarCsvView.as_view(), name="movimientos_exportar_csv"),
    path("presupuestos/", PresupuestoListView.as_view(), name="presupuestos"),
    path("presupuestos/copiar-anio/", PresupuestoCopiarAnioView.as_view(), name="presupuesto_copiar_anio"),
    path("presupuestos/<int:pk>/editar/", PresupuestoUpdateView.as_view(), name="presupuesto_update"),
    path("presupuestos/<int:pk>/eliminar/", PresupuestoDeleteView.as_view(), name="presupuesto_delete"),
    path("ahorros/", AhorrosListView.as_view(), name="ahorros"),
    path("ahorros/guardar-saldo-htmx/", GuardarSaldoMensualHtmxView.as_view(), name="guardar_saldo_mes_htmx"),
    path("ahorros/cuentas/nueva/", CuentaAhorroCreateView.as_view(), name="cuenta_ahorro_create"),
    path("ahorros/cuentas/<int:pk>/editar/", CuentaAhorroUpdateView.as_view(), name="cuenta_ahorro_update"),
    path("ahorros/cuentas/<int:pk>/eliminar/", CuentaAhorroDeleteView.as_view(), name="cuenta_ahorro_delete"),
    path("ahorros/cuentas/<int:pk>/reactivar/", CuentaAhorroReactivarView.as_view(), name="cuenta_ahorro_reactivar"),
    path("ahorros/transferencias/nueva/", TransferenciaAhorroCreateView.as_view(), name="transferencia_create"),
    path("ahorros/transferencias/<int:pk>/editar/", TransferenciaAhorroUpdateView.as_view(), name="transferencia_update"),
    path("ahorros/transferencias/<int:pk>/eliminar/", TransferenciaAhorroDeleteView.as_view(), name="transferencia_delete"),
    path("administracion/", AdministracionView.as_view(), name="administracion"),
    
    # Categorías
    path("administracion/categorias/nueva/", CategoriaCreateView.as_view(), name="categoria_create"),
    path("administracion/categorias/<int:pk>/editar/", CategoriaUpdateView.as_view(), name="categoria_update"),
    path("administracion/categorias/<int:pk>/eliminar/", CategoriaDeleteView.as_view(), name="categoria_delete"),

    # Elementos / Subcategorías
    path("administracion/elementos/nuevo/", ElementoCreateView.as_view(), name="elemento_create"),
    path("administracion/elementos/<int:pk>/editar/", ElementoUpdateView.as_view(), name="elemento_update"),
    path("administracion/elementos/<int:pk>/eliminar/", ElementoDeleteView.as_view(), name="elemento_delete"),

    path("htmx/tabla-transacciones/", TransaccionesTablaHtmxView.as_view(), name="tabla_transacciones_htmx"),
    path("api/graficos-data/", GraficosDataApiView.as_view(), name="graficos_data_api"),

    # Ingresos
    path("ingresos/nuevo/", IngresoCreateView.as_view(), name="ingreso_create"),
    path("ingresos/<int:pk>/editar/", IngresoUpdateView.as_view(), name="ingreso_update"),
    path("ingresos/<int:pk>/eliminar/", IngresoDeleteView.as_view(), name="ingreso_delete"),

    # Gastos
    path("gastos/nuevo/", GastoCreateView.as_view(), name="gasto_create"),
    path("gastos/<int:pk>/editar/", GastoUpdateView.as_view(), name="gasto_update"),
    path("gastos/<int:pk>/eliminar/", GastoDeleteView.as_view(), name="gasto_delete"),
]

