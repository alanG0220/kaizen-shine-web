from datetime import date, timedelta

from django.contrib import admin, messages
from simple_history.admin import SimpleHistoryAdmin

from .models import ConceptoRetencion, Municipio, TablaTarifas, TarifaICA
from .servicios import nueva_version, validar


@admin.register(Municipio)
class MunicipioAdmin(admin.ModelAdmin):
    list_display = ("codigo_dane", "nombre", "departamento")
    search_fields = ("nombre", "codigo_dane")


class ConceptoInline(admin.TabularInline):
    model = ConceptoRetencion
    extra = 0


class TarifaICAInline(admin.TabularInline):
    model = TarifaICA
    extra = 0


@admin.register(TablaTarifas)
class TablaAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "alcance", "municipio", "vigente_desde", "vigente_hasta", "uvt", "estado", "validada_por")
    list_filter = ("alcance", "estado", "municipio")
    readonly_fields = ("estado", "validada_por", "validada_en")
    inlines = [ConceptoInline, TarifaICAInline]
    actions = ["accion_nueva_version", "accion_validar"]
    fieldsets = (
        (None, {"fields": ("nombre", "alcance", "municipio", ("vigente_desde", "vigente_hasta"), "norma", "notas")}),
        ("Nacional", {"fields": ("uvt", "reteiva_porcentaje")}),
        ("Municipal (ReteICA)", {"fields": (("reteica_base_compras_uvt", "reteica_base_servicios_uvt"),
                                            ("tarifa_residual_comercio", "tarifa_residual_servicios"),
                                            "reteica_excluye_regimen_simple")}),
        ("Validación", {"fields": ("estado", "validada_por", "validada_en")}),
    )

    @admin.action(description="Crear nueva versión (borrador) para un cambio normativo")
    def accion_nueva_version(self, request, queryset):
        for t in queryset:
            n = nueva_version(t, date.today() + timedelta(days=1), f"{t.nombre} (nueva versión)", "PENDIENTE: norma que la soporta")
            self.message_user(request, f"Creada '{n}'. Ajuste fechas, norma y valores, y luego valídela.", messages.SUCCESS)

    @admin.action(description="Validar y poner en uso")
    def accion_validar(self, request, queryset):
        for t in queryset:
            try:
                validar(t, request.user)
                self.message_user(request, f"'{t}' validada y en uso.", messages.SUCCESS)
            except Exception as e:  # noqa: BLE001
                self.message_user(request, f"'{t.nombre}': {e}", messages.ERROR)
