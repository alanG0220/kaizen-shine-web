"""
Recuerda a cada cliente la información que no ha entregado según su manual operativo (documentos con frecuencia).
Tarea programada diaria en Render, ej.:  python manage.py recordar_entregas
"""
from django.core.management.base import BaseCommand

from empresas.models import Organizacion
from tareas import rutina


class Command(BaseCommand):
    help = "Envía los recordatorios de información pendiente a los clientes de todas las organizaciones activas."

    def handle(self, *args, **kw):
        for org in Organizacion.objects.filter(activa=True):
            r = rutina.recordar(org)
            if r["enviados"] or r["sin_correo"] or r["fallidos"]:
                self.stdout.write(f"{org}: {r['enviados']} correos ({r['documentos']} documentos); "
                                  f"sin correo: {len(r['sin_correo'])}; fallidos: {len(r['fallidos'])}")
