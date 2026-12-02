"""
Carga inicial 2026 en estado BORRADOR: el sistema no la usa hasta que un contador la valide.

Fuentes públicas consultadas el 2 dic 2026 (verificar contra la norma antes de validar):
- UVT 2026 = $52.374 (Resolución DIAN 000238 del 15 dic 2025).
- Decreto 0572 de 2025 (bases: compras 10 UVT, servicios 2 UVT) vigente desde 1 jun 2025;
  suspendido provisionalmente por el Consejo de Estado desde el 8 may 2026 (vuelven las bases del
  Decreto 1625 de 2016: compras 27 UVT, servicios 4 UVT); restablecido desde el 1 jul 2026.
- ReteIVA 15 % del IVA.
- Bogotá: restaurantes y hoteles 13,8 por mil (antes del Acuerdo 1084 de 2026, que cambia tarifas
  en fechas distintas por actividad: cargar como nueva versión cuando se valide).
"""
from datetime import date

from django.db import migrations

MUNICIPIOS = [
    ("11001", "Bogotá D.C.", "Bogotá D.C."), ("05001", "Medellín", "Antioquia"), ("76001", "Cali", "Valle del Cauca"),
    ("08001", "Barranquilla", "Atlántico"), ("13001", "Cartagena", "Bolívar"), ("68001", "Bucaramanga", "Santander"),
    ("25175", "Chía", "Cundinamarca"), ("25754", "Soacha", "Cundinamarca"), ("25214", "Cota", "Cundinamarca"),
    ("25473", "Mosquera", "Cundinamarca"), ("25286", "Funza", "Cundinamarca"), ("25899", "Zipaquirá", "Cundinamarca"),
    ("66001", "Pereira", "Risaralda"), ("17001", "Manizales", "Caldas"), ("50001", "Villavicencio", "Meta"),
    ("73001", "Ibagué", "Tolima"), ("47001", "Santa Marta", "Magdalena"), ("54001", "Cúcuta", "Norte de Santander"),
]

NOTA = "Propuesta cargada por Claude desde fuentes públicas. Un contador debe verificarla contra la norma antes de validarla."


def conceptos(base_compras, base_servicios):
    return [
        ("COMPRAS_GENERALES", "Compras generales", "COM", base_compras, "2.50", "3.50", ""),
        ("SERVICIOS_GENERALES", "Servicios generales", "SER", base_servicios, "4.00", "6.00", ""),
        ("SERVICIOS_HOTELES_RESTAURANTES", "Servicios de hoteles y restaurantes", "SER", base_servicios, "3.50", "3.50",
         "Verificar tarifa y base vigentes"),
        ("HONORARIOS", "Honorarios y comisiones", "HON", "0", "11.00", "10.00",
         "Personas naturales: 10 % u 11 % según contratos y declaración; personas jurídicas 11 %"),
    ]


TABLAS = [
    ("Retención 2026 – Decreto 0572 de 2025", date(2026, 1, 1), date(2026, 5, 7),
     "Resolución DIAN 000238 de 2025 (UVT); Decreto 0572 de 2025", conceptos("10", "2")),
    ("Retención 2026 – suspensión del Decreto 0572 (Consejo de Estado)", date(2026, 5, 8), date(2026, 6, 30),
     "Resolución DIAN 000238 de 2025 (UVT); Decreto 1625 de 2016 por suspensión provisional del Decreto 0572",
     conceptos("27", "4")),
    ("Retención 2026 – Decreto 0572 restablecido", date(2026, 7, 1), None,
     "Resolución DIAN 000238 de 2025 (UVT); Decreto 0572 de 2025 (levantada la suspensión)", conceptos("10", "2")),
]


def cargar(apps, schema_editor):
    M = apps.get_model("tributario", "Municipio")
    T = apps.get_model("tributario", "TablaTarifas")
    C = apps.get_model("tributario", "ConceptoRetencion")
    I = apps.get_model("tributario", "TarifaICA")
    for cod, nom, dep in MUNICIPIOS:
        M.objects.update_or_create(codigo_dane=cod, defaults={"nombre": nom, "departamento": dep})
    for nombre, desde, hasta, norma, conc in TABLAS:
        t = T.objects.create(nombre=nombre, alcance="NAL", vigente_desde=desde, vigente_hasta=hasta, norma=norma,
                             uvt=52374, reteiva_porcentaje="15.00", estado="BOR", notas=NOTA)
        for codigo, n, tipo, base, td, tnd, nota in conc:
            C.objects.create(tabla=t, codigo=codigo, nombre=n, tipo=tipo, base_minima_uvt=base,
                             tarifa_declarante=td, tarifa_no_declarante=tnd, nota=nota)
    bog = M.objects.get(codigo_dane="11001")
    t = T.objects.create(
        nombre="ICA Bogotá 2026 (antes del Acuerdo 1084)", alcance="MUN", municipio=bog, vigente_desde=date(2026, 1, 1),
        norma="Acuerdo 65 de 2002 y modificaciones. Verificar cambios del Acuerdo 1084 de 2026 por actividad.",
        reteica_base_compras_uvt="27", reteica_base_servicios_uvt="4",
        tarifa_residual_comercio="11.04", tarifa_residual_servicios="9.66", estado="BOR",
        notas=NOTA + " Bases y tarifas residuales de ReteICA por verificar con la Secretaría de Hacienda.",
    )
    I.objects.create(tabla=t, codigo_actividad="5611", descripcion="Expendio a la mesa de comidas preparadas (restaurantes)",
                     tipo="SER", tarifa_por_mil="13.80")


class Migration(migrations.Migration):
    dependencies = [("tributario", "0001_initial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
