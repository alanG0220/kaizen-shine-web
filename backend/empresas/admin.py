from django.contrib import admin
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


@admin.register(Empresa)
class EmpresaAdmin(SimpleHistoryAdmin):
    list_display = ("razon_social", "nit", "organizacion", "programa_contable", "es_plantilla", "plantilla_publica", "activa")
    list_filter = ("organizacion", "programa_contable", "es_plantilla", "activa")
    search_fields = ("razon_social", "nit")
    inlines = [SedeInline, ComprobanteInline, AccesoInline]


@admin.register(Sede)
class SedeAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "empresa", "centro_costo", "municipio")
    list_filter = ("empresa",)


@admin.register(Bodega)
class BodegaAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "sede", "codigo_programa")


@admin.register(CuentaPUC)
class CuentaAdmin(SimpleHistoryAdmin):
    list_display = ("codigo", "nombre", "empresa", "movimiento")
    list_filter = ("empresa",)
    search_fields = ("codigo", "nombre")


@admin.register(Acceso)
class AccesoAdmin(SimpleHistoryAdmin):
    list_display = ("usuario", "empresa", "rol")
    list_filter = ("rol", "empresa")


@admin.register(TipoComprobante)
class ComprobanteAdmin(SimpleHistoryAdmin):
    list_display = ("empresa", "clase", "codigo_programa", "nombre", "centro_costo_obligatorio", "por_defecto", "activo")
    list_filter = ("empresa", "clase")


@admin.register(Impuesto)
class ImpuestoAdmin(SimpleHistoryAdmin):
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
