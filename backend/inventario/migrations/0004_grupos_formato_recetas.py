"""
Grupos de inventario del FORMATO DE RECETAS 2.0 de Kaizen (reemplazan los provisionales)
y códigos automáticos por grupo: prefijo + consecutivo (Cárnicos → CAR001, CAR002…).

Se agregan Aseo y Empaques como grupos que NO son materia prima (no entran en el
costo de la receta). Los productos del catálogo se reasignan y se recodifican.
Unidades: se agregan las del formato (botella, media botella, copa, trago) y cada
unidad sabe convertirse a gramos, mililitros o unidades. La libra es de 500 g
(uso en Colombia). Botella, copa y trago son medidas estándar editables en el admin.
"""
from decimal import Decimal

from django.db import migrations

# prefijo, nombre, materia prima
GRUPOS = [
    ("CAR", "Cárnicos", True),
    ("POL", "Pollos y aves", True),
    ("PES", "Pescados y mariscos", True),
    ("LAC", "Lácteos", True),
    ("AGU", "Aguas y gaseosas", True),
    ("LIC", "Licores", True),
    ("VIN", "Vinos", True),
    ("CER", "Cervezas", True),
    ("ABA", "Abarrotes", True),
    ("FRU", "Frutas y verduras", True),
    ("ASE", "Aseo", False),
    ("EMP", "Empaques y desechables", False),
]

# grupo provisional → grupo nuevo (los productos que no están en EXCEPCIONES)
MAPA = {"FRUV": "FRU", "ABAR": "ABA", "LACT": "LAC", "PANA": "ABA", "SALS": "ABA", "CONG": "ABA",
        "BEBI": "AGU", "ASEO": "ASE", "EMPA": "EMP", "PROT": "CAR"}
EXCEPCIONES = {"PROT001": "POL", "PROT002": "POL", "PROT003": "POL", "PROT010": "PES", "PROT011": "PES",
               "BEBI003": "CER"}

# código, nombre, magnitud, factor a la unidad base
UNIDADES = [
    ("94", "Unidad", "UND", "1"), ("DZN", "Docena", "UND", "12"),
    ("KGM", "Kilogramo", "MAS", "1000"), ("GRM", "Gramo", "MAS", "1"), ("LBR", "Libra (500 g)", "MAS", "500"),
    ("LTR", "Litro", "VOL", "1000"), ("MLT", "Mililitro (c.c.)", "VOL", "1"),
    ("BO", "Botella (750 ml)", "VOL", "750"), ("MBO", "Media botella (375 ml)", "VOL", "375"),
    ("COPA", "Copa (150 ml)", "VOL", "150"), ("TRG", "Trago (30 ml)", "VOL", "30"),
]


def cargar(apps, schema_editor):
    U = apps.get_model("inventario", "UnidadMedida")
    G = apps.get_model("inventario", "GrupoInventario")
    P = apps.get_model("inventario", "ProductoMaestro")
    for codigo, nombre, magnitud, factor in UNIDADES:
        U.objects.update_or_create(codigo=codigo, defaults={"nombre": nombre, "magnitud": magnitud,
                                                            "factor_base": Decimal(factor)})
    nuevos = {}
    for orden, (prefijo, nombre, mp) in enumerate(GRUPOS, start=1):
        nuevos[prefijo], _ = G.objects.update_or_create(
            organizacion=None, codigo=prefijo,
            defaults={"nombre": nombre, "prefijo": prefijo, "es_materia_prima": mp, "orden": orden,
                      "cuenta_inventario_sugerida": "1405" if mp else "",
                      "cuenta_costo_sugerida": "6140" if mp else ""},
        )
    # Reasignar y recodificar los productos globales, en orden de su código anterior
    for p in P.objects.filter(organizacion=None).select_related("grupo").order_by("codigo"):
        destino = EXCEPCIONES.get(p.codigo) or MAPA.get(p.grupo.codigo, p.grupo.codigo)
        if destino not in nuevos:
            continue
        g = nuevos[destino]
        g.ultimo_consecutivo += 1
        g.save(update_fields=["ultimo_consecutivo"])
        p.grupo = g
        p.codigo = f"{g.prefijo}{g.ultimo_consecutivo:03d}"
        p.save(update_fields=["grupo", "codigo"])
    # Borrar los grupos provisionales que quedaron vacíos
    G.objects.filter(organizacion=None, codigo__in=list(MAPA)).filter(productos__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("inventario", "0003_grupos_kaizen_codigos_y_recetas")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
