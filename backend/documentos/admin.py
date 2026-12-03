from django.contrib import admin
from import_export.admin import ExportMixin
from simple_history.admin import SimpleHistoryAdmin

from .models import Documento, LineaDocumento, SincronizacionDIAN


class LineaInline(admin.TabularInline):
    model = LineaDocumento
    extra = 0


@admin.register(Documento)
class DocumentoAdmin(ExportMixin, SimpleHistoryAdmin):
    list_display = ("prefijo", "numero", "fecha", "tercero", "empresa", "total", "estado", "tiene_xml", "en_listado_dian")
    list_filter = ("empresa", "estado", "tipo", "tiene_xml", "en_listado_dian")
    search_fields = ("cufe", "numero", "tercero__nombre", "tercero__nit")
    date_hierarchy = "fecha"
    inlines = [LineaInline]


@admin.register(SincronizacionDIAN)
class SincronizacionAdmin(admin.ModelAdmin):
    list_display = ("empresa", "desde", "hasta", "estado", "listados", "nuevos", "pendientes_sin_xml", "usuario", "iniciada")
    list_filter = ("estado", "empresa")
    readonly_fields = [f.name for f in SincronizacionDIAN._meta.fields]

    def has_add_permission(self, request):
        return False
