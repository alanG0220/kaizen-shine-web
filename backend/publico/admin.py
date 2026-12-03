from django.contrib import admin
from import_export.admin import ExportMixin

from .models import SolicitudContacto


@admin.register(SolicitudContacto)
class SolicitudAdmin(ExportMixin, admin.ModelAdmin):
    list_display = ("creada", "nombre", "empresa", "correo", "telefono", "atendida", "correo_enviado")
    list_filter = ("atendida",)
    list_editable = ("atendida",)
    search_fields = ("nombre", "empresa", "correo")
    readonly_fields = ("autoriza_datos", "autorizado_en", "texto_autorizacion", "ip", "navegador", "creada", "correo_enviado")
