"""Configuración del panel de administración para el módulo de Comunidad de Propietarios."""

from django.contrib import admin

from comunidad.models import ActaComunidad, ReciboComunidad


@admin.register(ReciboComunidad)
class ReciboComunidadAdmin(admin.ModelAdmin):
    list_display = ("concepto", "tipo", "ejercicio", "trimestre", "importe", "fecha_pago", "tiene_justificante")
    list_filter = ("tipo", "ejercicio", "trimestre")
    search_fields = ("concepto", "observaciones")
    date_hierarchy = "fecha_pago"
    list_select_related = ("usuario",)

    @admin.display(description="Justificante", boolean=True)
    def tiene_justificante(self, obj: ReciboComunidad) -> bool:
        return bool(obj.justificante)


@admin.register(ActaComunidad)
class ActaComunidadAdmin(admin.ModelAdmin):
    list_display = ("fecha_reunion", "tipo", "titulo", "tiene_acta")
    list_filter = ("tipo",)
    search_fields = ("titulo", "observaciones")
    date_hierarchy = "fecha_reunion"
    list_select_related = ("usuario",)

    @admin.display(description="Acta", boolean=True)
    def tiene_acta(self, obj: ActaComunidad) -> bool:
        return bool(obj.documento)
