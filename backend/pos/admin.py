from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import (
    CategoriaCarta, Comanda, GrupoSeleccion, Impresora, ItemCarta, Mesa, MovimientoCaja, OpcionSeleccion, PuntoVenta,
    RutaImpresion, SeleccionItem, Turno, Venta, Zona, IntegracionDomicilios,
)


class PlataformaInline(admin.TabularInline):
    model = IntegracionDomicilios
    extra = 0
    readonly_fields = ("ultima_sincronizacion",)


class ZonaInline(admin.TabularInline):
    model = Zona
    extra = 0


class MesaInline(admin.TabularInline):
    model = Mesa
    extra = 0


class ImpresoraInline(admin.TabularInline):
    model = Impresora
    extra = 0


class RutaInline(admin.TabularInline):
    model = RutaImpresion
    extra = 0


@admin.register(PuntoVenta)
class PuntoVentaAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "empresa", "sede", "facturacion", "maneja_inventario", "es_restaurante", "propina_sugerida")
    list_filter = ("empresa", "facturacion", "es_restaurante")
    inlines = [ImpresoraInline, RutaInline, ZonaInline, MesaInline, PlataformaInline]


@admin.register(CategoriaCarta)
class CategoriaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "empresa", "orden")
    list_filter = ("empresa",)


class SeleccionItemInline(admin.TabularInline):
    model = SeleccionItem
    extra = 0


@admin.register(ItemCarta)
class ItemCartaAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "codigo", "categoria", "precio", "tarifa_inc", "tarifa_iva", "favorito", "activo")
    list_filter = ("empresa", "categoria", "activo")
    search_fields = ("nombre", "codigo")
    raw_id_fields = ("receta", "producto")
    inlines = [SeleccionItemInline]


class OpcionInline(admin.TabularInline):
    model = OpcionSeleccion
    extra = 1
    raw_id_fields = ("producto", "receta")


@admin.register(GrupoSeleccion)
class GrupoSeleccionAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "empresa", "obligatorio", "minimo", "maximo")
    list_filter = ("empresa",)
    inlines = [OpcionInline]


class MovimientoCajaInline(admin.TabularInline):
    model = MovimientoCaja
    extra = 0
    readonly_fields = ("tipo", "valor", "motivo", "usuario", "creado")


@admin.register(Turno)
class TurnoAdmin(SimpleHistoryAdmin):
    list_display = ("id", "punto_venta", "cajero", "abierto", "cerrado", "estado", "efectivo_esperado",
                    "efectivo_contado", "diferencia")
    list_filter = ("estado", "punto_venta__empresa")
    readonly_fields = ("efectivo_esperado", "diferencia", "revisado_por", "revisado", "recibido_por", "recibido")
    inlines = [MovimientoCajaInline]


@admin.register(Venta)
class VentaAdmin(SimpleHistoryAdmin):
    list_display = ("numero", "punto_venta", "canal", "mesa", "total", "propina", "estado", "cerrada")
    list_filter = ("estado", "canal", "punto_venta__empresa")
    search_fields = ("numero", "cude")
    readonly_fields = [f.name for f in Venta._meta.fields]


@admin.register(Comanda)
class ComandaAdmin(admin.ModelAdmin):
    list_display = ("id", "venta", "impresora", "estado", "creada", "impresa")
    list_filter = ("estado", "impresora")
