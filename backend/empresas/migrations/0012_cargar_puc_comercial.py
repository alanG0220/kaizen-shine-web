"""Carga el PUC comercial (Decreto 2650 de 1993) hasta subcuenta desde empresas/datos/puc_comercial_2650.csv."""

from django.db import migrations


def cargar(apps, schema_editor):
    from empresas.puc import cargar_catalogo

    cargar_catalogo(apps.get_model("empresas", "CuentaPUCBase"))


class Migration(migrations.Migration):
    dependencies = [("empresas", "0011_puc_comercial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
