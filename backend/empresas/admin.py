from django.contrib import admin
from import_export import resources
from import_export.admin import ImportExportMixin
from simple_history.admin import SimpleHistoryAdmin

from .models import Acceso, Bodega, CuentaPUC, Empresa, FormaPago, Impuesto, Organizacion, PerfilUsuario, Sede, TipoComprobante


class SedeInline(admin.TabularInline):
    model = Sede
    extra = 0


class ComprobanteInline(admin.TabularInline):
    model = TipoComprobante
    extra = 0


class AccesoInline(admin.TabularInline):
    model = Acceso
    extra = 0


class CuentaRecurso(resources.ModelResource):
    """Plan de cuentas. Columnas: empresa (id), codigo, nombre, movimiento (1/0)."""

    class Meta:
        model = CuentaPUC
        import_id_fields = ("empresa", "codigo")
        fields = ("empresa", "codigo", "nombre", "movimiento")


class EmpresaRecurso(resources.ModelResource):
    class Meta:
        model = Empresa
        import_id_fields = ("organizacion", "nit")
        fields = ("organizacion", "nit", "dv", "razon_social", "programa_contable", "agente_retencion",
                  "agente_retencion_iva", "gran_contribuyente", "autorretenedor", "regimen_simple", "municipios_ica", "activa")


@admin.register(Empresa)
class EmpresaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [EmpresaRecurso]
    list_display = ("razon_social", "nit", "organizacion", "programa_contable", "es_plantilla", "plantilla_publica", "activa")
    list_filter = ("organizacion", "programa_contable", "es_plantilla", "activa")
    search_fields = ("razon_social", "nit")
    inlines = [SedeInline, ComprobanteInline, AccesoInline]


@admin.register(Sede)
class SedeAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("nombre", "empresa", "centro_costo", "municipio")
    list_filter = ("empresa",)


@admin.register(Bodega)
class BodegaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("nombre", "sede", "codigo_programa")


@admin.register(CuentaPUC)
class CuentaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [CuentaRecurso]
    list_display = ("codigo", "nombre", "empresa", "movimiento")
    list_filter = ("empresa",)
    search_fields = ("codigo", "nombre")


@admin.register(Acceso)
class AccesoAdmin(SimpleHistoryAdmin):
    list_display = ("usuario", "empresa", "rol")
    list_filter = ("rol", "empresa")


@admin.register(TipoComprobante)
class ComprobanteAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("empresa", "clase", "codigo_programa", "nombre", "centro_costo_obligatorio", "por_defecto", "activo")
    list_filter = ("empresa", "clase")


@admin.register(Impuesto)
class ImpuestoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("empresa", "tipo", "nombre", "porcentaje", "cuenta", "concepto", "activo")
    list_filter = ("empresa", "tipo")


@admin.register(FormaPago)
class FormaPagoAdmin(admin.ModelAdmin):
    list_display = ("empresa", "nombre", "cuenta", "es_credito", "por_defecto")
    list_filter = ("empresa",)


@admin.register(Organizacion)
class OrganizacionAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "nit", "plan", "max_empresas", "max_usuarios", "activa")
    list_filter = ("plan", "activa")
    prepopulated_fields = {"slug": ("nombre",)}


@admin.register(PerfilUsuario)
class PerfilAdmin(SimpleHistoryAdmin):
    list_display = ("usuario", "organizacion", "tipo", "empresa_cliente", "admin_organizacion")
    list_filter = ("organizacion", "tipo", "admin_organizacion")
