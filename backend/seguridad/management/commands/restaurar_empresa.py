"""python manage.py restaurar_empresa <archivo.json> [--solo-verificar]"""
import json

from django.core.management.base import BaseCommand, CommandError

from seguridad import respaldo


class Command(BaseCommand):
    help = "Restaura una empresa desde su respaldo (solo si no existe en esta base)."

    def add_arguments(self, parser):
        parser.add_argument("archivo")
        parser.add_argument("--solo-verificar", action="store_true")

    def handle(self, *args, archivo, solo_verificar, **kw):
        with open(archivo, encoding="utf-8") as f:
            datos = json.load(f)
        faltan = respaldo.verificar(datos)
        if faltan:
            raise CommandError("No se puede restaurar. Faltan referencias:\n" + "\n".join(faltan))
        if solo_verificar:
            self.stdout.write(f"Respaldo completo: {len(datos['objetos'])} registros listos para restaurar.")
            return
        try:
            n = respaldo.restaurar(datos)
        except ValueError as e:
            raise CommandError(str(e)) from e
        self.stdout.write(f"Restaurados {n} registros de {datos['empresa']['razon_social']}.")
