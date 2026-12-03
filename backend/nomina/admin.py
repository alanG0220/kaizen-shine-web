from django.contrib import admin
from simple_history.admin import SimpleHistoryAdmin

from .models import ConfiguracionNomina, CuentaNomina, Empleado, Liquidacion, LineaLiquidacion, Novedad, ParametroAnual, Periodo


@admin.register(ParametroAnual)
class ParametroAnualAdmin(SimpleHistoryAdmin):
    list_display = ("anio", "salario_minimo", "auxilio_transporte", "uvt", "fuente")


@admin.register(Empleado)
class EmpleadoAdmin(SimpleHistoryAdmin):
    list_display = ("nombre", "documento", "empresa", "cargo", "salario", "activo")
    list_filter = ("empresa", "activo", "contrato")
    search_fields = ("documento", "nombres", "apellidos")


class NovedadInline(admin.TabularInline):
    model = Novedad
    extra = 0


@admin.register(Periodo)
class PeriodoAdmin(SimpleHistoryAdmin):
    list_display = ("__str__", "empresa", "tipo", "estado")
    list_filter = ("empresa", "estado")
    inlines = [NovedadInline]


class LineaInline(admin.TabularInline):
    model = LineaLiquidacion
    extra = 0


@admin.register(Liquidacion)
class LiquidacionAdmin(admin.ModelAdmin):
    list_display = ("empleado", "periodo", "devengado", "deducido", "neto")
    inlines = [LineaInline]


admin.site.register(ConfiguracionNomina, SimpleHistoryAdmin)
admin.site.register(CuentaNomina)
