from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import GrupoInventario, ProductoEmpresa, ProductoMaestro, UnidadMedida


@admin.register(UnidadMedida)
class UnidadAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre")


@admin.register(GrupoInventario)
class GrupoAdmin(SimpleHistoryAdmin):
    list_display = ("codigo", "nombre", "padre", "es_materia_prima", "cuenta_inventario_sugerida", "cuenta_costo_sugerida", "organizacion")
    list_filter = ("organizacion", "es_materia_prima")


@admin.register(ProductoMaestro)
class ProductoAdmin(SimpleHistoryAdmin):
    list_display = ("codigo", "nombre", "grupo", "unidad", "tarifa_iva", "organizacion", "activo")
    list_filter = ("grupo", "organizacion", "activo")
    search_fields = ("codigo", "nombre", "sinonimos")


@admin.register(ProductoEmpresa)
class ProductoEmpresaAdmin(SimpleHistoryAdmin):
    list_display = ("producto", "empresa", "codigo_programa", "unidad_compra", "factor_conversion", "activo")
    list_filter = ("empresa", "activo", "producto__grupo")
    search_fields = ("producto__nombre", "codigo_programa")
    autocomplete_fields = ("producto",)
