from datetime import date, timedelta

from django.contrib import admin, messages
from import_export import fields, resources
from import_export.admin import ImportExportMixin
from import_export.widgets import ForeignKeyWidget
from simple_history.admin import SimpleHistoryAdmin

from .models import ConceptoRetencion, Municipio, NovedadNormativa, TablaTarifas, TarifaICA, TarifaImpuesto
from .servicios import nueva_version, validar


class MunicipioRecurso(resources.ModelResource):
    class Meta:
        model = Municipio
        import_id_fields = ("codigo_dane",)
        fields = ("codigo_dane", "nombre", "departamento")


class ConceptoRecurso(resources.ModelResource):
    """Columnas: tabla (id), codigo, nombre, tipo (COM/SER/HON/ARR/TRA/OTR), base_minima_uvt, tarifa_declarante, tarifa_no_declarante, cuenta_puc, nota."""

    class Meta:
        model = ConceptoRetencion
        import_id_fields = ("tabla", "codigo")
        fields = ("tabla", "codigo", "nombre", "tipo", "base_minima_uvt", "tarifa_declarante", "tarifa_no_declarante", "cuenta_puc", "nota")


class TarifaICARecurso(resources.ModelResource):
    """Columnas: tabla (id), codigo_actividad, descripcion, tipo (IND/COM/SER/FIN), tarifa_por_mil."""

    class Meta:
        model = TarifaICA
        import_id_fields = ("tabla", "codigo_actividad")
        fields = ("tabla", "codigo_actividad", "descripcion", "tipo", "tarifa_por_mil")


class TablaRecurso(resources.ModelResource):
    municipio = fields.Field(attribute="municipio", column_name="municipio", widget=ForeignKeyWidget(Municipio, "codigo_dane"))

    class Meta:
        model = TablaTarifas
        fields = ("id", "nombre", "alcance", "municipio", "vigente_desde", "vigente_hasta", "norma", "uvt", "reteiva_porcentaje", "cuenta_reteiva", "cuenta_reteica",
                  "reteica_base_compras_uvt", "reteica_base_servicios_uvt", "tarifa_residual_comercio",
                  "tarifa_residual_servicios", "estado", "notas")

    def before_import_row(self, row, **kwargs):
        row["estado"] = "BOR"  # lo importado siempre entra en borrador; se valida en el administrador


@admin.register(ConceptoRetencion)
class ConceptoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [ConceptoRecurso]
    list_display = ("nombre", "codigo", "tabla", "base_minima_uvt", "tarifa_declarante", "tarifa_no_declarante")
    list_filter = ("tabla",)


@admin.register(TarifaICA)
class TarifaICAAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [TarifaICARecurso]
    list_display = ("codigo_actividad", "descripcion", "tipo", "tarifa_por_mil", "tabla")
    list_filter = ("tabla", "tipo")
    search_fields = ("codigo_actividad", "descripcion")


@admin.register(Municipio)
class MunicipioAdmin(ImportExportMixin, admin.ModelAdmin):
    resource_classes = [MunicipioRecurso]
    list_display = ("codigo_dane", "nombre", "departamento")
    search_fields = ("nombre", "codigo_dane")


class ConceptoInline(admin.TabularInline):
    model = ConceptoRetencion
    extra = 0


class TarifaICAInline(admin.TabularInline):
    model = TarifaICA
    extra = 0



class TarifaImpuestoEnLinea(admin.TabularInline):
    model = TarifaImpuesto
    extra = 0

@admin.register(TablaTarifas)
class TablaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [TablaRecurso]
    list_display = ("nombre", "alcance", "municipio", "vigente_desde", "vigente_hasta", "uvt", "estado", "validada_por")
    list_filter = ("alcance", "estado", "municipio")
    readonly_fields = ("estado", "validada_por", "validada_en")
    inlines = [ConceptoInline, TarifaICAInline, TarifaImpuestoEnLinea]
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


@admin.register(NovedadNormativa)
class NovedadNormativaAdmin(SimpleHistoryAdmin):
    list_display = ("titulo", "estado", "vigencia_desde", "tablas_actualizadas")
    list_filter = ("estado", "tablas_actualizadas")
