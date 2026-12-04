from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import ActivoFijo, Comprobante, Movimiento, Pendiente, Periodo


class MovimientoInline(admin.TabularInline):
    model = Movimiento
    extra = 0
    can_delete = False
    readonly_fields = ("cuenta", "tercero", "centro_costo", "descripcion", "debito", "credito")

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Comprobante)
class ComprobanteAdmin(SimpleHistoryAdmin):
    """Solo consulta: lo contabilizado se corrige anulando desde la app, nunca editando."""

    list_display = ("__str__", "empresa", "descripcion", "estado", "origen")
    list_filter = ("empresa", "clase", "estado")
    search_fields = ("descripcion", "origen")
    inlines = [MovimientoInline]

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Periodo, SimpleHistoryAdmin)
admin.site.register(Pendiente)


@admin.register(ActivoFijo)
class ActivoFijoAdmin(SimpleHistoryAdmin):
    list_display = ("codigo", "nombre", "empresa", "grupo", "costo", "vida_util_meses", "estado")
    list_filter = ("grupo", "estado")
    search_fields = ("codigo", "nombre", "empresa__razon_social")
    raw_id_fields = ("cuenta_activo", "cuenta_depreciacion", "cuenta_gasto", "proveedor", "comprobante_baja")
