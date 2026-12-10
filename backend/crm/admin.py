from django.contrib import admin

from .models import Actividad, Prospecto


class ActividadEnLinea(admin.TabularInline):
    model = Actividad
    extra = 0


@admin.register(Prospecto)
class ProspectoAdmin(admin.ModelAdmin):
    list_display = ["nombre", "etapa", "origen", "valor_mensual", "responsable", "fecha_proxima"]
    list_filter = ["etapa", "origen"]
    search_fields = ["nombre", "nit", "contacto"]
    inlines = [ActividadEnLinea]
