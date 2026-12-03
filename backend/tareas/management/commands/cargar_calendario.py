"""Carga festivos y vencimientos calculados de un año para todas las organizaciones: manage.py cargar_calendario 2027"""
from django.core.management.base import BaseCommand

from empresas.models import Organizacion
from tareas import calendario


class Command(BaseCommand):
    help = "Carga los festivos y los vencimientos calculados por reglas de un año."

    def add_arguments(self, parser):
        parser.add_argument("anio", type=int)

    def handle(self, *args, anio, **kw):
        for org in Organizacion.objects.filter(activa=True):
            r = calendario.cargar(org, anio)
            self.stdout.write(f"{org}: {r['vencimientos']} vencimientos nuevos, {r['festivos']} festivos, "
                              f"{len(r['diferentes'])} diferencias con lo ya cargado")
