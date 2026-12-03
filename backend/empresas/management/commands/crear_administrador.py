"""
Crea el primer administrador de la plataforma sin Shell (Render Free no tiene Shell).

Lee ADMIN_INICIAL_USUARIO, ADMIN_INICIAL_CORREO y ADMIN_INICIAL_CLAVE del entorno. Si faltan, no hace nada.
Si el usuario ya existe, no lo toca (nunca cambia una contraseña). Se ejecuta en cada build: después del
primer deploy hay que borrar ADMIN_INICIAL_CLAVE del panel de Render.
"""
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Crea el administrador inicial desde variables de entorno (solo si no existe)."

    def handle(self, *args, **opciones):
        usuario = os.environ.get("ADMIN_INICIAL_USUARIO", "").strip()
        clave = os.environ.get("ADMIN_INICIAL_CLAVE", "")
        correo = os.environ.get("ADMIN_INICIAL_CORREO", "").strip()
        if not usuario or not clave:
            self.stdout.write("Administrador inicial: sin variables ADMIN_INICIAL_*; no se hace nada.")
            return
        User = get_user_model()
        if User.objects.filter(username=usuario).exists():
            self.stdout.write(f"Administrador inicial: «{usuario}» ya existe; no se modifica. "
                              "Borre ADMIN_INICIAL_CLAVE del panel de Render.")
            return
        try:
            validate_password(clave, User(username=usuario, email=correo))
        except ValidationError as e:  # el mensaje no incluye la clave
            raise CommandError("ADMIN_INICIAL_CLAVE no cumple las reglas: " + " ".join(e.messages))
        User.objects.create_superuser(username=usuario, email=correo, password=clave)
        self.stdout.write(self.style.SUCCESS(
            f"Administrador inicial «{usuario}» creado. Al entrar se le pedirá activar el segundo factor. "
            "Ahora borre ADMIN_INICIAL_CLAVE del panel de Render."))
