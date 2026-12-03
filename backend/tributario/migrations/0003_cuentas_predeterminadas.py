"""
Cuenta PUC predeterminada por tarifa legal (mejora sobre SIIGO, que deja escoger
cualquier cuenta y permite tarifas manuales): cada concepto trae su subcuenta del
PUC (Decreto 2650 de 1993) y el ReteIVA/ReteICA su cuenta.
"""
from django.db import migrations, models

CUENTAS = {
    "COMPRAS_GENERALES": "236540",  # Retención en la fuente – compras
    "SERVICIOS_GENERALES": "236525",  # servicios
    "SERVICIOS_HOTELES_RESTAURANTES": "236525",
    "HONORARIOS": "236515",  # honorarios
}


def cargar(apps, schema_editor):
    C = apps.get_model("tributario", "ConceptoRetencion")
    for codigo, cuenta in CUENTAS.items():
        C.objects.filter(codigo=codigo).update(cuenta_puc=cuenta)


def cuenta_puc():
    return models.CharField("Cuenta PUC", max_length=8, default="2365",
                            help_text="Subcuenta del PUC (Decreto 2650/93) donde debe quedar esta retención, ej. 236540 compras.")


def cuenta_reteiva():
    return models.CharField("Cuenta PUC de ReteIVA", max_length=8, blank=True, default="2367",
                            help_text="Cuenta (o grupo) del PUC donde debe quedar el ReteIVA. Predeterminada.")


def cuenta_reteica():
    return models.CharField("Cuenta PUC de ReteICA", max_length=8, blank=True, default="2368",
                            help_text="Cuenta (o grupo) del PUC donde debe quedar el ReteICA. Predeterminada.")


class Migration(migrations.Migration):
    dependencies = [("tributario", "0002_tarifas_2026_borrador")]
    operations = [
        migrations.AddField("conceptoretencion", "cuenta_puc", cuenta_puc()),
        migrations.AddField("historicalconceptoretencion", "cuenta_puc", cuenta_puc()),
        migrations.AddField("tablatarifas", "cuenta_reteiva", cuenta_reteiva()),
        migrations.AddField("historicaltablatarifas", "cuenta_reteiva", cuenta_reteiva()),
        migrations.AddField("tablatarifas", "cuenta_reteica", cuenta_reteica()),
        migrations.AddField("historicaltablatarifas", "cuenta_reteica", cuenta_reteica()),
        migrations.RunPython(cargar, migrations.RunPython.noop),
    ]
