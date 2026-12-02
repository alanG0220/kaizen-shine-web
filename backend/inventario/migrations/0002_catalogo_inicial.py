"""
Catálogo global inicial para restaurantes (lo mantiene Kaizen y cada empresa activa lo que usa).

Grupos basados en los informes de costo de Wiki: ASEO y EMPAQUES no son materia prima.
Cuentas sugeridas (PUC Decreto 2650): inventario 1405 Materias primas, costo 6140 Hoteles y restaurantes.
Son SUGERENCIAS: el contador las confirma por empresa.
La tarifa de IVA es solo referencia; el IVA real se toma siempre del XML.
"""
from django.db import migrations

UNIDADES = [
    ("94", "Unidad"), ("KGM", "Kilogramo"), ("GRM", "Gramo"), ("LBR", "Libra"),
    ("LTR", "Litro"), ("MLT", "Mililitro"), ("DZN", "Docena"),
]

# código, nombre, materia prima, cuenta inventario, cuenta costo
GRUPOS = [
    ("PROT", "Proteínas", True, "1405", "6140"),
    ("FRUV", "Frutas y verduras", True, "1405", "6140"),
    ("ABAR", "Abarrotes", True, "1405", "6140"),
    ("LACT", "Lácteos y huevos", True, "1405", "6140"),
    ("PANA", "Panadería y harinas", True, "1405", "6140"),
    ("SALS", "Salsas, condimentos y especias", True, "1405", "6140"),
    ("CONG", "Congelados", True, "1405", "6140"),
    ("BEBI", "Bebidas", True, "1405", "6140"),
    ("ASEO", "Aseo", False, "", ""),
    ("EMPA", "Empaques y desechables", False, "", ""),
]

# código, nombre, grupo, unidad, IVA referencia, sinónimos
PRODUCTOS = [
    ("PROT001", "Pechuga de pollo", "PROT", "KGM", 0, "PECHUGA\nPECHUGA POLLO\nPECHUGA DESHUESADA"),
    ("PROT002", "Pollo entero", "PROT", "KGM", 0, "POLLO ENTERO\nPOLLO BLANCO"),
    ("PROT003", "Muslo de pollo", "PROT", "KGM", 0, "PERNIL\nMUSLO\nCONTRAMUSLO"),
    ("PROT004", "Carne de res molida", "PROT", "KGM", 0, "CARNE MOLIDA\nMOLIDA RES"),
    ("PROT005", "Lomo de res", "PROT", "KGM", 0, "LOMO RES\nSOLOMITO"),
    ("PROT006", "Carne de res pulpa", "PROT", "KGM", 0, "PULPA RES\nCARNE PULPA\nBOLA NEGRA\nMUSLO RES"),
    ("PROT007", "Lomo de cerdo", "PROT", "KGM", 0, "LOMO CERDO\nCARNE CERDO"),
    ("PROT008", "Tocineta", "PROT", "KGM", 0, "TOCINETA\nBACON"),
    ("PROT009", "Chorizo", "PROT", "KGM", 0, "CHORIZO"),
    ("PROT010", "Filete de pescado", "PROT", "KGM", 0, "FILETE\nTILAPIA\nBASA\nMERLUZA"),
    ("PROT011", "Camarón", "PROT", "KGM", 0, "CAMARON"),
    ("FRUV001", "Cebolla cabezona blanca", "FRUV", "KGM", 0, "CEBOLLA CABEZONA\nCEB. CABEZONA\nCEBOLLA BLANCA"),
    ("FRUV002", "Cebolla cabezona roja", "FRUV", "KGM", 0, "CEBOLLA ROJA\nCEBOLLA MORADA"),
    ("FRUV003", "Cebolla larga", "FRUV", "KGM", 0, "CEBOLLA LARGA\nCEBOLLA JUNCA\nCEBOLLA RAMA"),
    ("FRUV004", "Tomate chonto", "FRUV", "KGM", 0, "TOMATE\nTOMATE CHONTO"),
    ("FRUV005", "Tomate cherry", "FRUV", "KGM", 0, "CHERRY"),
    ("FRUV006", "Papa pastusa", "FRUV", "KGM", 0, "PAPA PASTUSA\nPAPA PARDA"),
    ("FRUV007", "Papa criolla", "FRUV", "KGM", 0, "PAPA CRIOLLA"),
    ("FRUV008", "Plátano verde", "FRUV", "KGM", 0, "PLATANO VERDE\nPLATANO HARTON"),
    ("FRUV009", "Plátano maduro", "FRUV", "KGM", 0, "PLATANO MADURO"),
    ("FRUV010", "Yuca", "FRUV", "KGM", 0, "YUCA"),
    ("FRUV011", "Ajo", "FRUV", "KGM", 0, "AJO"),
    ("FRUV012", "Pimentón", "FRUV", "KGM", 0, "PIMENTON"),
    ("FRUV013", "Zanahoria", "FRUV", "KGM", 0, "ZANAHORIA"),
    ("FRUV014", "Lechuga", "FRUV", "94", 0, "LECHUGA\nLECHUGA BATAVIA\nLECHUGA CRESPA"),
    ("FRUV015", "Aguacate", "FRUV", "KGM", 0, "AGUACATE\nAGUACATE HASS"),
    ("FRUV016", "Limón", "FRUV", "KGM", 0, "LIMON\nLIMON TAHITI"),
    ("FRUV017", "Cilantro", "FRUV", "KGM", 0, "CILANTRO"),
    ("FRUV018", "Champiñón", "FRUV", "KGM", 0, "CHAMPINON\nCHAMPIÑON"),
    ("FRUV019", "Maracuyá", "FRUV", "KGM", 0, "MARACUYA"),
    ("FRUV020", "Mora", "FRUV", "KGM", 0, "MORA"),
    ("ABAR001", "Arroz", "ABAR", "KGM", 0, "ARROZ"),
    ("ABAR002", "Aceite vegetal", "ABAR", "LTR", 0, "ACEITE\nACEITE VEGETAL\nACEITE SOYA"),
    ("ABAR003", "Azúcar", "ABAR", "KGM", 0, "AZUCAR"),
    ("ABAR004", "Sal", "ABAR", "KGM", 0, "SAL\nSAL REFINADA"),
    ("ABAR005", "Fríjol", "ABAR", "KGM", 0, "FRIJOL\nFRIJOL CARGAMANTO"),
    ("ABAR006", "Pasta", "ABAR", "KGM", 0, "PASTA\nSPAGHETTI\nPENNE"),
    ("LACT001", "Huevo", "LACT", "94", 0, "HUEVO\nHUEVOS AA\nHUEVO AA"),
    ("LACT002", "Leche entera", "LACT", "LTR", 0, "LECHE\nLECHE ENTERA"),
    ("LACT003", "Queso mozzarella", "LACT", "KGM", 0, "MOZZARELLA\nQUESO MOZARELLA"),
    ("LACT004", "Queso campesino", "LACT", "KGM", 0, "QUESO CAMPESINO\nQUESO BLANCO"),
    ("LACT005", "Crema de leche", "LACT", "LTR", 0, "CREMA DE LECHE\nCREMA LECHE"),
    ("LACT006", "Mantequilla", "LACT", "KGM", 0, "MANTEQUILLA"),
    ("PANA001", "Harina de trigo", "PANA", "KGM", 0, "HARINA\nHARINA TRIGO"),
    ("PANA002", "Pan de hamburguesa", "PANA", "94", 0, "PAN HAMBURGUESA\nPAN BRIOCHE"),
    ("PANA003", "Arepa", "PANA", "94", 0, "AREPA"),
    ("SALS001", "Salsa de tomate", "SALS", "KGM", 0, "SALSA TOMATE\nKETCHUP"),
    ("SALS002", "Mayonesa", "SALS", "KGM", 0, "MAYONESA"),
    ("SALS003", "Pimienta", "SALS", "GRM", 0, "PIMIENTA"),
    ("SALS004", "Comino", "SALS", "GRM", 0, "COMINO"),
    ("CONG001", "Papa a la francesa congelada", "CONG", "KGM", 0, "PAPA FRANCESA\nPAPA PRECOCIDA\nPAPA CONGELADA"),
    ("BEBI001", "Gaseosa", "BEBI", "94", 19, "GASEOSA\nCOCA COLA\nPOSTOBON"),
    ("BEBI002", "Agua embotellada", "BEBI", "94", 19, "AGUA\nAGUA CRISTAL\nAGUA BRISA"),
    ("BEBI003", "Cerveza", "BEBI", "94", 19, "CERVEZA"),
    ("ASEO001", "Detergente", "ASEO", "KGM", 19, "DETERGENTE\nJABON POLVO"),
    ("ASEO002", "Jabón líquido lavaloza", "ASEO", "LTR", 19, "LAVALOZA\nJABON LOZA"),
    ("ASEO003", "Desinfectante", "ASEO", "LTR", 19, "DESINFECTANTE\nHIPOCLORITO\nBLANQUEADOR"),
    ("ASEO004", "Toalla de cocina", "ASEO", "94", 19, "TOALLA COCINA\nTOALLA PAPEL"),
    ("ASEO005", "Bolsa de basura", "ASEO", "94", 19, "BOLSA BASURA"),
    ("EMPA001", "Contenedor desechable", "EMPA", "94", 19, "CONTENEDOR\nCOMIDA LLEVAR\nDOMICILIO"),
    ("EMPA002", "Vaso desechable", "EMPA", "94", 19, "VASO DESECHABLE\nVASO"),
    ("EMPA003", "Película plástica", "EMPA", "94", 19, "PELICULA\nVINIPEL\nPELICULA EXTENSIBLE"),
    ("EMPA004", "Servilleta", "EMPA", "94", 19, "SERVILLETA"),
    ("EMPA005", "Bolsa de papel", "EMPA", "94", 19, "BOLSA PAPEL\nBOLSA KRAFT"),
]


def cargar(apps, schema_editor):
    U = apps.get_model("inventario", "UnidadMedida")
    G = apps.get_model("inventario", "GrupoInventario")
    P = apps.get_model("inventario", "ProductoMaestro")
    unidades = {c: U.objects.update_or_create(codigo=c, defaults={"nombre": n})[0] for c, n in UNIDADES}
    grupos = {}
    for i, (c, n, mp, ci, cc) in enumerate(GRUPOS, start=1):
        grupos[c], _ = G.objects.update_or_create(
            organizacion=None, codigo=c,
            defaults={"nombre": n, "es_materia_prima": mp, "cuenta_inventario_sugerida": ci,
                      "cuenta_costo_sugerida": cc, "orden": i},
        )
    for c, n, g, u, iva, sin in PRODUCTOS:
        P.objects.update_or_create(
            organizacion=None, codigo=c,
            defaults={"nombre": n, "grupo": grupos[g], "unidad": unidades[u], "tarifa_iva": iva, "sinonimos": sin},
        )


class Migration(migrations.Migration):
    dependencies = [("inventario", "0001_initial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
