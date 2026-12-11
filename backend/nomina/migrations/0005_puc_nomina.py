"""Agrega al PUC base y a las empresas existentes la 7205 (mano de obra directa) con las subcuentas de nómina,
y las subcuentas 68 (ARL) y 70 (pensión) de 5105 y 5205, para que la nómina tenga su cuenta desde el PUC.
Además crea las auxiliares fijas de EPS, fondos de pensión y cesantías, ARL, cajas, ICBF y SENA (nomina/entidades.py)."""

from django.db import migrations

CODIGOS = ("237006", "510568", "510570", "520568", "520570", "7205")


def agregar(apps, schema_editor):
    from empresas.puc import cargar_catalogo
    from nomina.entidades import crear_auxiliares

    Base = apps.get_model("empresas", "CuentaPUCBase")
    Cuenta = apps.get_model("empresas", "CuentaPUC")
    cargar_catalogo(Base)
    nuevas = list(Base.objects.filter(codigo__in=CODIGOS) | Base.objects.filter(codigo__startswith="7205"))
    for empresa_id in Cuenta.objects.filter(codigo="72").values_list("empresa_id", flat=True).distinct():
        tiene = set(Cuenta.objects.filter(empresa_id=empresa_id, codigo__in=[b.codigo for b in nuevas])
                    .values_list("codigo", flat=True))
        Cuenta.objects.bulk_create([Cuenta(empresa_id=empresa_id, codigo=b.codigo, nombre=b.nombre, movimiento=len(b.codigo) == 6,
                                           activa=True) for b in nuevas if b.codigo not in tiene])
        Cuenta.objects.filter(empresa_id=empresa_id, codigo="7205").update(movimiento=False)
        crear_auxiliares(empresa_id, Cuenta)


class Migration(migrations.Migration):
    dependencies = [("nomina", "0004_area_empleado"), ("empresas", "0013_descuentos_y_devoluciones_en_ventas")]
    operations = [migrations.RunPython(agregar, migrations.RunPython.noop)]
