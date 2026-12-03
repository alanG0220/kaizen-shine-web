from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import Comentario, Festivo, FichaCliente, Integrante, Obligacion, Responsabilidad, Tarea, Vencimiento


class ObligacionInline(admin.TabularInline):
    model = Obligacion
    extra = 0


@admin.register(Responsabilidad)
class ResponsabilidadAdmin(admin.ModelAdmin):
    list_display = ("nombre", "organizacion", "orden", "color")
    list_filter = ("organizacion",)
    inlines = [ObligacionInline]


@admin.register(Integrante)
class IntegranteAdmin(admin.ModelAdmin):
    list_display = ("nombre", "rol", "organizacion", "usuario", "activo")
    list_filter = ("organizacion", "rol", "activo")


@admin.register(Vencimiento)
class VencimientoAdmin(admin.ModelAdmin):
    list_display = ("obligacion", "periodo", "clave", "fecha", "fuente")
    list_filter = ("obligacion__responsabilidad", "periodo")


@admin.register(Festivo)
class FestivoAdmin(admin.ModelAdmin):
    list_display = ("fecha", "nombre")


@admin.register(FichaCliente)
class FichaAdmin(SimpleHistoryAdmin):
    list_display = ("empresa", "analista", "revisor", "regimen", "cobro", "honorario_mensual")
    list_filter = ("empresa__organizacion", "analista", "revisor")
    filter_horizontal = ("obligaciones",)


class ComentarioInline(admin.TabularInline):
    model = Comentario
    extra = 0
    readonly_fields = ("autor", "creado")


@admin.register(Tarea)
class TareaAdmin(SimpleHistoryAdmin):
    list_display = ("empresa", "obligacion", "periodo", "analista", "fecha_limite", "estado", "entregado")
    list_filter = ("organizacion", "obligacion__responsabilidad", "estado", "analista", "periodo")
    search_fields = ("empresa__razon_social", "empresa__nit")
    inlines = [ComentarioInline]
