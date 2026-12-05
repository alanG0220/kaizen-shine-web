"""python manage.py respaldos_automaticos — respaldo cifrado de todas las empresas activas (lo corre el programador
de tareas cada noche)."""
from django.core.management.base import BaseCommand, CommandError

from seguridad.automaticos import respaldar_todas


class Command(BaseCommand):
    help = "Guarda el respaldo cifrado de cada empresa activa y borra los que ya no se conservan."

    def handle(self, *args, **kw):
        r = respaldar_todas()
        for x in r["respaldos"]:
            self.stdout.write(f"{x['empresa']}: {x['registros']} registros → {x['archivo']}")
        if r["errores"]:
            raise CommandError("; ".join(r["errores"]))
