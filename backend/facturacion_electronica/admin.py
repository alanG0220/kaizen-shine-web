from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import ConfiguracionEmisor, DocumentoElectronico, EventoRADIAN, ProveedorTecnologico, RequisitoHabilitacion, ResolucionNumeracion


@admin.register(ProveedorTecnologico)
class ProveedorTecnologicoAdmin(SimpleHistoryAdmin):
    list_display = ("razon_social", "nit", "ambiente", "software_id", "certificado_vence")


class ResolucionInline(admin.TabularInline):
    model = ResolucionNumeracion
    extra = 0
    exclude = ("clave_tecnica_cifrada",)


@admin.register(ConfiguracionEmisor)
class ConfiguracionEmisorAdmin(SimpleHistoryAdmin):
    list_display = ("empresa", "ambiente", "estado", "eventos_radian")
    list_filter = ("ambiente", "estado")
    inlines = [ResolucionInline]
    # Lo cifrado se carga desde la app; aquí nunca se muestra
    exclude = ("pin_cifrado", "certificado_cifrado", "clave_certificado_cifrada")


@admin.register(ResolucionNumeracion)
class ResolucionAdmin(SimpleHistoryAdmin):
    list_display = ("emisor", "tipo_documento", "prefijo", "desde", "hasta", "consecutivo_actual", "vigencia_hasta", "activa")
    list_filter = ("tipo_documento", "activa")
    exclude = ("clave_tecnica_cifrada",)


@admin.register(RequisitoHabilitacion)
class RequisitoAdmin(SimpleHistoryAdmin):
    list_display = ("orden", "requisito", "cumple", "actualizacion_anual", "responsable", "fecha_ultima_actualizacion")
    list_editable = ("cumple",)
    list_filter = ("cumple", "actualizacion_anual")


@admin.register(EventoRADIAN)
class EventoRADIANAdmin(SimpleHistoryAdmin):
    list_display = ("documento", "tipo", "estado", "lote", "cude", "creado_por", "enviado")
    list_filter = ("tipo", "estado")
    search_fields = ("documento__cufe", "documento__numero", "lote")


@admin.register(DocumentoElectronico)
class DocumentoElectronicoAdmin(admin.ModelAdmin):
    """Solo consulta: los documentos electrónicos no se editan ni se borran."""

    list_display = ("__str__", "empresa", "ambiente", "fecha", "total", "estado")
    list_filter = ("empresa", "tipo", "estado", "ambiente", "set_pruebas")
    search_fields = ("cufe", "numero", "adquirente_documento")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_add_permission(self, request):
        return False
