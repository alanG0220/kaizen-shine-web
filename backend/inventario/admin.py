from django.contrib import admin
from import_export import fields, resources
from import_export.admin import ImportExportMixin
from import_export.widgets import ForeignKeyWidget
from simple_history.admin import SimpleHistoryAdmin

from .models import GrupoInventario, ProductoEmpresa, ProductoMaestro, UnidadMedida


class ProductoRecurso(resources.ModelResource):
    """Catálogo global. Columnas: codigo, nombre, grupo (código), unidad (código DIAN), tarifa_iva, sinonimos (separados por |)."""

    grupo = fields.Field(attribute="grupo", column_name="grupo", widget=ForeignKeyWidget(GrupoInventario, "codigo"))
    unidad = fields.Field(attribute="unidad", column_name="unidad", widget=ForeignKeyWidget(UnidadMedida, "codigo"))

    class Meta:
        model = ProductoMaestro
        import_id_fields = ("codigo",)
        fields = ("codigo", "nombre", "grupo", "unidad", "tarifa_iva", "sinonimos", "activo")

    def get_queryset(self):
        return super().get_queryset().filter(organizacion__isnull=True)

    def dehydrate_sinonimos(self, obj):
        return " | ".join(obj.sinonimos.splitlines())

    def before_import_row(self, row, **kwargs):
        if row.get("sinonimos"):
            row["sinonimos"] = "\n".join(x.strip() for x in str(row["sinonimos"]).split("|") if x.strip())


class GrupoRecurso(resources.ModelResource):
    class Meta:
        model = GrupoInventario
        import_id_fields = ("codigo",)
        fields = ("codigo", "nombre", "es_materia_prima", "cuenta_inventario_sugerida", "cuenta_costo_sugerida", "orden")

    def get_queryset(self):
        return super().get_queryset().filter(organizacion__isnull=True)


@admin.register(UnidadMedida)
class UnidadAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre")


@admin.register(GrupoInventario)
class GrupoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [GrupoRecurso]
    list_display = ("codigo", "nombre", "padre", "es_materia_prima", "cuenta_inventario_sugerida", "cuenta_costo_sugerida", "organizacion")
    list_filter = ("organizacion", "es_materia_prima")


@admin.register(ProductoMaestro)
class ProductoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [ProductoRecurso]
    list_display = ("codigo", "nombre", "grupo", "unidad", "tarifa_iva", "organizacion", "activo")
    list_filter = ("grupo", "organizacion", "activo")
    search_fields = ("codigo", "nombre", "sinonimos")


@admin.register(ProductoEmpresa)
class ProductoEmpresaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("producto", "empresa", "codigo_programa", "unidad_compra", "factor_conversion", "activo")
    list_filter = ("empresa", "activo", "producto__grupo")
    search_fields = ("producto__nombre", "codigo_programa")
    autocomplete_fields = ("producto",)
