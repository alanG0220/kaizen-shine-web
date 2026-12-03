"""
Envía a cada cliente el aviso de sus obligaciones que vencen en los próximos días.
Pensado para una tarea programada diaria en Render (cron), ej.:  python manage.py enviar_avisos_vencimiento --dias 7
"""
from django.core.management.base import BaseCommand

from empresas.models import Organizacion
from tareas import avisos


class Command(BaseCommand):
    help = "Envía los avisos de vencimiento pendientes a los clientes de todas las organizaciones activas."

    def add_arguments(self, parser):
        parser.add_argument("--dias", type=int, default=7)

    def handle(self, *args, dias, **kw):
        for org in Organizacion.objects.filter(activa=True):
            r = avisos.enviar(org, dias=dias)
            if r["enviados"] or r["sin_correo"] or r["fallidos"]:
                self.stdout.write(f"{org}: {r['enviados']} correos ({r['tareas_avisadas']} tareas); "
                                  f"sin correo: {len(r['sin_correo'])}; fallidos: {len(r['fallidos'])}")
