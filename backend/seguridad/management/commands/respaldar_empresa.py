"""python manage.py respaldar_empresa <id_empresa> <archivo.json>"""
import json

from django.core.management.base import BaseCommand, CommandError

from empresas.models import Empresa
from seguridad import respaldo


class Command(BaseCommand):
    help = "Exporta toda la información de una empresa a un archivo JSON."

    def add_arguments(self, parser):
        parser.add_argument("empresa", type=int)
        parser.add_argument("archivo")

    def handle(self, *args, empresa, archivo, **kw):
        e = Empresa.objects.filter(pk=empresa).first()
        if e is None:
            raise CommandError("No existe esa empresa.")
        datos = respaldo.exportar(e)
        with open(archivo, "w", encoding="utf-8") as f:
            json.dump(datos, f, ensure_ascii=False, default=str)
        self.stdout.write(f"{e}: {len(datos['objetos'])} registros en {archivo}")
