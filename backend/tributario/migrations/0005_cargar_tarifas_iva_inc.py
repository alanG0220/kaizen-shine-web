"""Tarifas de IVA e impoconsumo en las tablas nacionales que existan (quedan en el estado de su tabla: el contador
las revisa al validarla) y la primera novedad normativa en seguimiento."""
from datetime import date
from decimal import Decimal

from django.db import migrations

TARIFAS = [
    ("IVA", "0", "Exento (0 %)", "E.T. arts. 477 y 481"),
    ("IVA", "5", "Tarifa diferencial", "E.T. art. 468-1"),
    ("IVA", "19", "Tarifa general", "E.T. art. 468"),
    ("INC", "4", "Telefonía, datos y servicios móviles", "E.T. art. 512-2"),
    ("INC", "8", "Restaurantes, bares y vehículos", "E.T. arts. 512-1, 512-3 y 512-9"),
    ("INC", "16", "Vehículos y otros bienes", "E.T. art. 512-3"),
]


def cargar(apps, schema_editor):
    Tabla = apps.get_model("tributario", "TablaTarifas")
    Tarifa = apps.get_model("tributario", "TarifaImpuesto")
    Novedad = apps.get_model("tributario", "NovedadNormativa")
    for t in Tabla.objects.filter(alcance="NAL"):
        for impuesto, tarifa, nombre, norma in TARIFAS:
            Tarifa.objects.get_or_create(tabla=t, impuesto=impuesto, tarifa=Decimal(tarifa),
                                         defaults={"nombre": nombre, "norma": norma})
    Novedad.objects.get_or_create(
        norma="Proyecto de Ley «de Rescate Económico» radicado el 29/10/2026",
        defaults={"titulo": "Reforma tributaria en trámite en el Congreso", "estado": "PRO",
                  "impuestos": "IVA, impuesto al consumo, renta, patrimonio",
                  "vigencia_desde": date(2027, 1, 1),
                  "resumen": "En trámite. Según los análisis publicados, los cambios en renta y patrimonio aplicarían desde "
                             "2027 y los cambios estructurales del IVA desde el 1 de enero de 2028. Revisar el texto "
                             "aprobado antes de crear la nueva versión de las tablas.",
                  "enlace": "https://www.forvismazars.com/co/es/acerca-de-nosotros/noticias-publicaciones-y-media/"
                            "nuestras-noticias-y-publicaciones/tax-legal/proyecto-de-ley-477-de-2026"})


class Migration(migrations.Migration):
    dependencies = [("tributario", "0004_tarifas_impuesto_y_novedades")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
