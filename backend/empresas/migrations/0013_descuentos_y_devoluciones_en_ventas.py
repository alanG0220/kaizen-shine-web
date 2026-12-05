"""Agrega 417505 «Descuentos en ventas» y 417510 «Devoluciones en ventas» al PUC base y a las empresas con plan.

El decreto 2650 deja la 4175 solo con 417599 (ajustes por inflación, inactiva), así que no había dónde registrar los
descuentos de la venta (POS y otros POS) ni las notas crédito de la factura electrónica. Las empresas nuevas las reciben
al aplicar el PUC.
"""
NUEVAS = {"417505": "Descuentos en ventas", "417510": "Devoluciones en ventas"}
from django.db import migrations


def agregar(apps, schema_editor):
    from empresas.puc import cargar_catalogo

    cargar_catalogo(apps.get_model("empresas", "CuentaPUCBase"))
    CuentaPUC = apps.get_model("empresas", "CuentaPUC")
    con_plan = CuentaPUC.objects.filter(codigo="4175").values_list("empresa_id", flat=True)
    for codigo, nombre in NUEVAS.items():
        ya = set(CuentaPUC.objects.filter(codigo=codigo).values_list("empresa_id", flat=True))
        CuentaPUC.objects.bulk_create([CuentaPUC(empresa_id=e, codigo=codigo, nombre=nombre, movimiento=True, activa=True)
                                       for e in set(con_plan) - ya])
    CuentaPUC.objects.filter(codigo="4175", movimiento=True).update(movimiento=False)


def quitar(apps, schema_editor):
    CuentaPUC = apps.get_model("empresas", "CuentaPUC")
    Movimiento = apps.get_model("contabilidad", "Movimiento")
    usadas = Movimiento.objects.filter(cuenta__codigo__in=NUEVAS).values_list("cuenta_id", flat=True)
    CuentaPUC.objects.filter(codigo__in=NUEVAS).exclude(pk__in=usadas).delete()
    apps.get_model("empresas", "CuentaPUCBase").objects.filter(codigo__in=NUEVAS).delete()


class Migration(migrations.Migration):
    dependencies = [("empresas", "0012_cargar_puc_comercial"), ("contabilidad", "0006_ventas_externas")]
    operations = [migrations.RunPython(agregar, quitar)]
