from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import ReglaTercero, Tercero


@admin.register(Tercero)
class TerceroAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "nit", "dv", "responsabilidades", "ciiu", "municipio")
    search_fields = ("nombre", "nit")


@admin.register(ReglaTercero)
class ReglaAdmin(SimpleHistoryAdmin):
    list_display = ("tercero", "empresa", "cuenta", "concepto_retencion", "estado")
    list_filter = ("empresa", "estado")
    search_fields = ("tercero__nombre", "tercero__nit")
