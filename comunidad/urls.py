"""Enrutamiento de URLs para el módulo de Comunidad de Propietarios."""

from django.urls import path

from comunidad.views import (
    ActaCreateView,
    ActaDeleteView,
    ActaDocumentoView,
    ActaListView,
    ActaUpdateView,
    ReciboContabilizarFinanzasView,
    ReciboCreateView,
    ReciboDeleteView,
    ReciboExportarCsvView,
    ReciboJustificanteView,
    ReciboListView,
    ReciboMarcarPagadoView,
    ReciboUpdateView,
)

app_name = "comunidad"

urlpatterns = [
    # Recibos (cuotas y derramas)
    path("", ReciboListView.as_view(), name="recibo_list"),
    path("exportar-csv/", ReciboExportarCsvView.as_view(), name="recibo_exportar_csv"),
    path("recibos/nuevo/", ReciboCreateView.as_view(), name="recibo_create"),
    path("recibos/<int:pk>/editar/", ReciboUpdateView.as_view(), name="recibo_update"),
    path("recibos/<int:pk>/eliminar/", ReciboDeleteView.as_view(), name="recibo_delete"),
    path("recibos/<int:pk>/marcar-pagado/", ReciboMarcarPagadoView.as_view(), name="recibo_marcar_pagado"),
    path("recibos/<int:pk>/contabilizar/", ReciboContabilizarFinanzasView.as_view(), name="recibo_contabilizar"),
    path("recibos/<int:pk>/justificante/", ReciboJustificanteView.as_view(), name="recibo_justificante"),
    # Actas de juntas
    path("actas/", ActaListView.as_view(), name="acta_list"),
    path("actas/nueva/", ActaCreateView.as_view(), name="acta_create"),
    path("actas/<int:pk>/editar/", ActaUpdateView.as_view(), name="acta_update"),
    path("actas/<int:pk>/eliminar/", ActaDeleteView.as_view(), name="acta_delete"),
    path("actas/<int:pk>/documento/", ActaDocumentoView.as_view(), name="acta_documento"),
]
