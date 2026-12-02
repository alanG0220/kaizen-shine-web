from django.contrib import admin
from import_export import fields, resources
from import_export.admin import ImportExportMixin
from import_export.widgets import ForeignKeyWidget
from simple_history.admin import SimpleHistoryAdmin

from .models import AsientoInventario, ComponenteOrden, IngredienteReceta, MovimientoInventario, OrdenProduccion, Receta, GrupoInventario, ProductoEmpresa, ProductoMaestro, UnidadMedida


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
        fields = ("codigo", "nombre", "prefijo", "digitos", "es_materia_prima", "cuenta_inventario_sugerida",
                  "cuenta_costo_sugerida", "orden")

    def get_queryset(self):
        return super().get_queryset().filter(organizacion__isnull=True)


@admin.register(UnidadMedida)
class UnidadAdmin(admin.ModelAdmin):
    list_display = ("codigo", "nombre", "magnitud", "factor_base")
    list_editable = ("factor_base",)


@admin.register(GrupoInventario)
class GrupoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [GrupoRecurso]
    readonly_fields = ("ultimo_consecutivo",)
    list_display = ("codigo", "nombre", "prefijo", "ultimo_consecutivo", "padre", "es_materia_prima", "cuenta_inventario_sugerida", "cuenta_costo_sugerida", "organizacion")
    list_filter = ("organizacion", "es_materia_prima")


@admin.register(ProductoMaestro)
class ProductoAdmin(ImportExportMixin, SimpleHistoryAdmin):
    resource_classes = [ProductoRecurso]
    list_display = ("codigo", "nombre", "grupo", "unidad", "tarifa_iva", "organizacion", "activo")
    list_filter = ("grupo", "organizacion", "activo")
    search_fields = ("codigo", "nombre", "sinonimos")


@admin.register(ProductoEmpresa)
class ProductoEmpresaAdmin(ImportExportMixin, SimpleHistoryAdmin):
    list_display = ("producto", "empresa", "codigo_programa", "costo_promedio", "costo_actualizado", "activo")
    list_filter = ("empresa", "activo", "producto__grupo")
    search_fields = ("producto__nombre", "codigo_programa")
    autocomplete_fields = ("producto",)


class IngredienteInline(admin.TabularInline):
    model = IngredienteReceta
    fk_name = "receta"
    extra = 3
    fields = ("orden", "producto", "subreceta", "unidad", "cantidad_bruta", "cantidad_neta")
    raw_id_fields = ("producto", "subreceta")


@admin.register(Receta)
class RecetaAdmin(SimpleHistoryAdmin):
    list_display = ("codigo", "nombre", "empresa", "tipo", "sede", "estado", "costo_porcion", "costo_pct_carta")
    list_filter = ("empresa", "tipo", "estado")
    search_fields = ("codigo", "nombre")
    readonly_fields = ("codigo", "ficha_de_costo")
    inlines = [IngredienteInline]
    fieldsets = (
        (None, {"fields": ("empresa", "codigo", "tipo", "nombre", "sede", "estado")}),
        ("Descripción", {"fields": ("descripcion", "descripcion_ingles", "descripcion_otro_idioma", "imagen")}),
        ("Características", {"fields": ("domiciliable", "vegetariano", "vegano", "alergenos")}),
        ("Rendimiento y precio", {"fields": ("porciones", "rinde_cantidad", "rinde_unidad", "porcentaje_adicionales",
                                             "porcentaje_cif", "factor_margen", "precio_carta",
                                             "precio_incluye_impoconsumo", "tarifa_impoconsumo")}),
        ("Procedimiento y aprobación", {"fields": ("procedimiento", "fecha_solicitud", "fecha_entrega",
                                                   "desarrollado_por", "aprobado_por")}),
        ("Costo", {"fields": ("ficha_de_costo",)}),
    )

    def _costeo(self, obj):
        from .recetas import ErrorCosteo, costear

        if not obj.pk:
            return None
        try:
            return costear(obj)
        except ErrorCosteo as e:
            return str(e)

    @admin.display(description="Costo por porción")
    def costo_porcion(self, obj):
        c = self._costeo(obj)
        return f"${c.costo_porcion:,.0f}" if c and not isinstance(c, str) else "—"

    @admin.display(description="% costo carta")
    def costo_pct_carta(self, obj):
        c = self._costeo(obj)
        return f"{c.costo_pct_carta}%" if c and not isinstance(c, str) and c.costo_pct_carta is not None else "—"

    @admin.display(description="Ficha de costo")
    def ficha_de_costo(self, obj):
        from django.utils.html import format_html, format_html_join

        c = self._costeo(obj)
        if c is None:
            return "Guarde la receta para ver su costo."
        if isinstance(c, str):
            return c
        filas = format_html_join("", "<tr><td>{}</td><td>{} {}</td><td>{}</td><td>${}</td></tr>", (
            (l.ingrediente, l.bruto, l.unidad, l.rendimiento, f"{l.costo:,.0f}") for l in c.lineas))
        return format_html(
            "<table><tr><th>Ingrediente</th><th>Peso bruto</th><th>Rendimiento</th><th>Costo</th></tr>{}</table>"
            "<p>Subtotal ${} · Adicionales ${} · CIF ${} · <b>Total ${}</b> · Por porción ${}<br>"
            "Precio sugerido ${} (costo {}%) · Precio carta {} (costo {}%)</p><p>{}</p>",
            filas, f"{c.subtotal:,.0f}", f"{c.adicionales:,.0f}", f"{c.cif:,.0f}", f"{c.total:,.0f}",
            f"{c.costo_porcion:,.0f}", f"{c.precio_sugerido:,.0f}", c.costo_pct_sugerido,
            f"${c.precio_carta:,.0f}" if c.precio_carta else "—", c.costo_pct_carta or "—", " · ".join(c.avisos))


class ComponenteInline(admin.TabularInline):
    model = ComponenteOrden
    extra = 0
    readonly_fields = ("producto", "cantidad_estandar", "cantidad", "costo_estandar", "costo")
    can_delete = False


class AsientoInventarioInline(admin.TabularInline):
    model = AsientoInventario
    extra = 0
    readonly_fields = ("etapa", "cuenta", "descripcion", "debito", "credito")
    can_delete = False


@admin.register(OrdenProduccion)
class OrdenProduccionAdmin(SimpleHistoryAdmin):
    list_display = ("numero", "empresa", "tipo", "producto_resultado", "cantidad_planeada", "cantidad_real",
                    "costo_estandar", "costo_total", "estado")
    list_filter = ("empresa", "tipo", "estado")
    readonly_fields = ("numero", "costo_estandar", "costo_total", "costo_unitario", "iniciada", "terminada")
    inlines = [ComponenteInline, AsientoInventarioInline]


@admin.register(MovimientoInventario)
class KardexAdmin(admin.ModelAdmin):
    list_display = ("fecha", "empresa", "producto", "origen", "cantidad", "costo_unitario", "costo_total", "referencia")
    list_filter = ("empresa", "origen")
    search_fields = ("producto__producto__nombre", "referencia")
