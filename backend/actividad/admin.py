from django.contrib import admin

from .models import Evento, SesionTrabajo


class SoloLectura(admin.ModelAdmin):
    """Los registros de actividad no se crean, editan ni borran a mano."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SesionTrabajo)
class SesionAdmin(SoloLectura):
    list_display = ("usuario", "inicio", "fin", "horas_conectado", "horas_activo", "motivo_fin", "ip")
    list_filter = ("usuario", "motivo_fin")
    date_hierarchy = "inicio"

    @admin.display(description="Conectado (h)")
    def horas_conectado(self, o):
        return round(o.segundos_conectado / 3600, 2)

    @admin.display(description="Activo (h)")
    def horas_activo(self, o):
        return round(o.segundos_activo / 3600, 2)


@admin.register(Evento)
class EventoAdmin(SoloLectura):
    list_display = ("momento", "usuario", "accion", "empresa", "documento", "cantidad", "duracion_seg")
    list_filter = ("accion", "usuario", "empresa")
    date_hierarchy = "momento"
