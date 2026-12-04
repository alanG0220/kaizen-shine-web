from django.contrib import admin
from import_export import fields, resources
from import_export.widgets import ForeignKeyWidget
from import_export.admin import ImportExportMixin
from simple_history.admin import SimpleHistoryAdmin

from .models import ModuloEmpresa, Acceso, Bodega, CuentaPUC, CuentaPUCBase, Empresa, FormaPago, Impuesto, Organizacion, PerfilUsuario, Sede, TipoComprobante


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


class ModuloInline(admin.TabularInline):
    """Venta por módulos: lo que el cliente contrató (POS, contabilidad, nómina…)."""

    model = ModuloEmpresa
    extra = 0
    fields = ("modulo", "activo", "desde", "hasta", "nota")


class ModuloRecurso(resources.ModelResource):
    """Activación masiva por Excel. Columnas: empresa (NIT), modulo (CONT/FACT/POS/NOM/COST), activo, desde, hasta, nota."""

    empresa = fields.Field(attribute="empresa", column_name="empresa", widget=ForeignKeyWidget(Empresa, "nit"))

    class Meta:
        model = ModuloEmpresa
        import_id_fields = ("empresa", "modulo")
        fields = ("empresa", "modulo", "activo", "desde", "hasta", "nota")


@admin.register(ModuloEmpresa)
class ModuloEmpresaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [ModuloRecurso]
    list_display = ("empresa", "modulo", "activo", "desde", "hasta", "nota")
    list_filter = ("modulo", "activo", "empresa__organizacion")
    search_fields = ("empresa__razon_social", "empresa__nit")


@admin.register(Empresa)
class EmpresaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [EmpresaRecurso]
    list_display = ("razon_social", "nit", "organizacion", "programa_contable", "es_plantilla", "plantilla_publica", "activa")
    list_filter = ("organizacion", "programa_contable", "es_plantilla", "activa")
    search_fields = ("razon_social", "nit")
    inlines = [ModuloInline, SedeInline, ComprobanteInline, AccesoInline]
    actions = ["crear_predeterminados", "auditar_impuestos"]

    @admin.action(description="Crear retenciones y tipos de documento predeterminados")
    def crear_predeterminados(self, request, queryset):
        from .impuestos import crear_predeterminados
        from .tipos_documento import crear_tipos

        for e in queryset:
            r, t = crear_predeterminados(e), crear_tipos(e)
            self.message_user(request, f"{e}: {len(r)} retenciones y {len(t)} tipos de documento creados.")

    @admin.action(description="Auditar impuestos (tarifas manuales y cuentas de otra tarifa)")
    def auditar_impuestos(self, request, queryset):
        from django.contrib import messages

        from .impuestos import auditar

        for e in queryset:
            hallazgos = auditar(e)
            if not hallazgos:
                self.message_user(request, f"{e}: sin hallazgos.")
            for h in hallazgos:
                self.message_user(request, f"{e} · {h.impuesto}: {h.problema} → {h.correccion}",
                                  messages.ERROR if h.gravedad == "error" else messages.WARNING)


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
    list_display = ("empresa", "tipo", "nombre", "porcentaje", "cuenta", "clave_legal", "predeterminado", "activo")
    list_filter = ("empresa", "tipo", "predeterminado")
    readonly_fields = ("clave_legal", "predeterminado")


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


@admin.register(CuentaPUCBase)
class CuentaPUCBaseAdmin(admin.ModelAdmin):
    """Catálogo común (Decreto 2650): se actualiza con empresas/datos/puc_comercial_2650.csv y una migración."""
    list_display = ("codigo", "nombre", "activa_por_defecto")
    search_fields = ("codigo", "nombre")
    list_filter = ("activa_por_defecto",)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
