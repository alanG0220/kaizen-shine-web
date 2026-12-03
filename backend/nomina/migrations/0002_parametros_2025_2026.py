from django.db import migrations

VALORES = [
    (2025, 1423500, 200000, 49799, "Decretos 1572 y 1573 de 2024; Resolución DIAN 193 de 2024"),
    (2026, 1750905, 249095, 52374, "Decretos 1469 y 1470 de 2025 (ratificados por el 0159 de 2026); Resolución DIAN 238 de 2025"),
]


def cargar(apps, schema_editor):
    P = apps.get_model("nomina", "ParametroAnual")
    for anio, smmlv, at, uvt, fuente in VALORES:
        P.objects.update_or_create(anio=anio, defaults=dict(salario_minimo=smmlv, auxilio_transporte=at, uvt=uvt, fuente=fuente))


class Migration(migrations.Migration):
    dependencies = [("nomina", "0001_inicial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
