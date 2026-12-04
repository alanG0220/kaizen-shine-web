"""
Restablece el segundo factor de un usuario que no tiene acceso a su app de autenticación ni a sus
códigos de respaldo, sin Shell (Render Free): RESTABLECER_SEGUNDO_FACTOR=<usuario> en el panel de Render.

Borra su registro de segundo factor; al volver a entrar, la app le pide activarlo con un QR nuevo.
Después del deploy hay que borrar la variable. Sin la variable no hace nada.
"""
import os

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from seguridad.models import SegundoFactor


class Command(BaseCommand):
    help = "Restablece el segundo factor del usuario indicado en RESTABLECER_SEGUNDO_FACTOR."

    def handle(self, *args, **opciones):
        usuario = os.environ.get("RESTABLECER_SEGUNDO_FACTOR", "").strip()
        if not usuario:
            self.stdout.write("Segundo factor: sin RESTABLECER_SEGUNDO_FACTOR; no se hace nada.")
            return
        u = get_user_model().objects.filter(username=usuario).first()
        if u is None:
            self.stdout.write(self.style.WARNING(f"Segundo factor: no existe el usuario «{usuario}»."))
            return
        borrados, _ = SegundoFactor.objects.filter(usuario=u).delete()
        self.stdout.write(self.style.SUCCESS(
            f"Segundo factor de «{usuario}» restablecido ({'tenía' if borrados else 'no tenía'} uno). "
            "Al entrar, la app le pedirá activarlo de nuevo. Ahora borre RESTABLECER_SEGUNDO_FACTOR del panel."))
