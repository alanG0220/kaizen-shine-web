from django.contrib import admin

from .models import SegundoFactor


@admin.register(SegundoFactor)
class SegundoFactorAdmin(admin.ModelAdmin):
    """Para restablecer el segundo factor de un usuario que perdió el celular: borrar su registro."""

    list_display = ("usuario", "activo", "activado", "bloqueado_hasta")
    list_filter = ("activo",)
    search_fields = ("usuario__username",)
    exclude = ("secreto_cifrado", "codigos_respaldo", "ultimo_paso")
    readonly_fields = ("usuario", "activo", "activado", "fallidos", "bloqueado_hasta")
