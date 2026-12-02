from django.contrib import admin
from import_export import fields, resources
from import_export.admin import ImportExportMixin
from import_export.widgets import ForeignKeyWidget
from simple_history.admin import SimpleHistoryAdmin

from .models import ReglaTercero, Tercero


class TerceroRecurso(resources.ModelResource):
    """Columnas: nit, dv, nombre, tipo_persona (1 jurídica / 2 natural), responsabilidades (ej. O-13;O-23), ciiu, municipio (DANE), declarante (1/0/vacío)."""

    class Meta:
        model = Tercero
        import_id_fields = ("nit",)
        fields = ("nit", "dv", "nombre", "tipo_persona", "responsabilidades", "ciiu", "municipio", "declarante")


class ReglaRecurso(resources.ModelResource):
    tercero = fields.Field(attribute="tercero", column_name="nit_tercero", widget=ForeignKeyWidget(Tercero, "nit"))
    cuenta_codigo = fields.Field(attribute="cuenta__codigo", column_name="cuenta", readonly=True)

    class Meta:
        model = ReglaTercero
        fields = ("empresa", "tercero", "tipo_item", "cuenta_codigo", "concepto_retencion", "estado",
                  "veces_aprobada", "veces_corregida", "automatica")
        export_order = fields


@admin.register(Tercero)
class TerceroAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [TerceroRecurso]
    list_display = ("nombre", "nit", "dv", "tipo_persona", "responsabilidades", "ciiu", "municipio", "declarante", "completa")
    list_filter = ("tipo_persona", "declarante")

    @admin.display(boolean=True, description="Ficha completa")
    def completa(self, obj):
        return obj.ficha_completa
    search_fields = ("nombre", "nit")


@admin.register(ReglaTercero)
class ReglaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [ReglaRecurso]
    # Solo exportar: las reglas se crean y aprenden en el sistema
    def has_import_permission(self, request):
        return False

    list_display = ("tercero", "empresa", "cuenta", "concepto_retencion", "estado")
    list_filter = ("empresa", "estado")
    search_fields = ("tercero__nombre", "tercero__nit")
