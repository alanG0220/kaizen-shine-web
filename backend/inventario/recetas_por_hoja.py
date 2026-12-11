"""
Importación del formato de recetas «una hoja por receta» (FORMATO DE RECETAS ESTÁNDAR).

El libro trae:
- Hoja BASE INGREDIENTES: código, ingrediente, unidad (gr / ml / ud), costo por unidad, formato y precio de
  compra, proveedor.
- Una hoja por plato o subreceta («SUB-…»): precio de venta al público, impuestos %, y la tabla de ingredientes
  (nombre, cantidad, unidad) debajo del encabezado «Gramos/ml».

Mejoras sobre el Excel:
- Las subrecetas se costean con sus propios ingredientes (en el Excel quedan como un precio fijo de compra).
- Cada ingrediente se clasifica en un grupo de inventario con código automático (CAR001, FRU001…); el grupo
  se puede corregir después.
- Se vuelve a importar sin duplicar: actualiza costos e ingredientes de las recetas con el mismo nombre.
- Cada subreceta queda con su producto en proceso (grupo Preparaciones, en gramos) para producirla por orden.
"""
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from .models import GrupoInventario, IngredienteReceta, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida, catalogo_visible
from .recetas import ErrorCosteo, convertir, normalizar

UNIDADES = {"GR": "GRM", "GRS": "GRM", "GMS": "GRM", "G": "GRM", "GRAMOS": "GRM", "ML": "MLT", "CC": "MLT",
            "UD": "94", "UND": "94", "UNIDAD": "94", "UN": "94", "KG": "KGM", "LT": "LTR"}
HOJAS_NO_RECETA = {"PORTADA", "COSTOS", "GASTOS", "BASE INGREDIENTES", "ADICIONES", "KARDEX RECETAS",
                   "KARDEX SUB RECETAS", "CONSOLIDADO"}

# Grupo de inventario sugerido por palabras del nombre (se revisa después en Productos).
PALABRAS_GRUPO = [
    ("PES", ("CORVINA", "PESCADO", "CAMARON", "LANGOSTINO", "PULPO", "CALAMAR", "ATUN", "SALMON", "MARISCO", "TILAPIA",
             "MOJARRA", "ROBALO", "PARGO", "ANCHOA", "JAIBA", "CANGREJO", "MEJILLON")),
    ("POL", ("POLLO", "PECHUGA", "GALLINA", "PAVO", "HUEVO")),
    ("CAR", ("CARNE", "RES", "LOMO", "CERDO", "TOCINETA", "TOCINO", "CHORIZO", "MORTADELA", "JAMON", "PROSCIUTTO",
             "SALAME", "SALAMI", "PEPERONI", "PEPPERONI", "COSTILLA", "PUNTA DE ANCA", "SOLOMILLO", "CORDERO", "BONDIOLA",
             "SALCHICHA", "CHICHARRON")),
    ("LAC", ("QUESO", "LECHE", "CREMA DE LECHE", "MANTEQUILLA", "YOGUR", "KUMIS", "BRIE", "MOZARELLA", "MOZZARELLA",
             "PARMESANO", "MANCHEGO", "LABNE", "SUERO COSTENO")),
    ("VIN", ("VINO", "CP VINO")),
    ("CER", ("CERVEZA",)),
    ("LIC", ("RON", "AGUARDIENTE", "WHISKY", "VODKA", "GINEBRA", "TEQUILA", "PISCO", "LICOR")),
    ("AGU", ("AGUA", "GASEOSA", "SODA", "TONICA")),
    ("FRU", ("CEBOLLA", "TOMATE", "CILANTRO", "LIMON", "PLATANO", "PAPA", "LECHUGA", "AJO", "ALBAHACA", "PEPINO", "AJI",
             "ROCOTO", "GERMINADO", "AGUACATE", "CHAMPINON", "HONGO", "NAME", "PIMENTON", "ZANAHORIA", "MANGO", "FRESA",
             "MARACUYA", "PEREJIL", "HIERBABUENA", "MENTA", "JENGIBRE", "YUCA", "MAIZ", "PINA", "BANANO", "NARANJA",
             "AREPA", "RUGULA", "RUCULA", "ESPINACA", "APIO", "REPOLLO", "BERENJENA", "CALABACIN", "UVA", "MANZANA",
             "PERA", "TOMILLO", "ROMERO", "ORELLANA", "FRUTOS ROJOS", "CEBOLLIN")),
    ("EMP", ("EMPAQUE", "CAJA", "BOLSA", "VASO", "PITILLO", "SERVILLETA", "CONTENEDOR", "TAPA")),
    ("ASE", ("JABON", "DETERGENTE", "CLORO", "DESENGRASANTE", "LIMPIDO")),
]


@dataclass
class Resultado:
    productos_creados: list = field(default_factory=list)
    productos_existentes: list = field(default_factory=list)
    recetas_creadas: list = field(default_factory=list)
    recetas_actualizadas: list = field(default_factory=list)
    avisos: list = field(default_factory=list)
    errores: list = field(default_factory=list)


def _decimal(v):
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def grupo_sugerido(nombre):
    n = f" {normalizar(nombre)} "
    for codigo, palabras in PALABRAS_GRUPO:
        if any(f" {p} " in n or n.strip().startswith(p) for p in palabras):
            return codigo
    return "ABA"


def _producto_preparacion(rec, empresa, org, gramo, grupos):
    """Producto en proceso (1410) que entra a la bodega al producir una subreceta: así aparece en
    Producción › Nueva orden. Se maneja en gramos, como el rinde de la preparación."""
    grupo = grupos.get("PRE")
    if grupo is None:
        grupo, _ = GrupoInventario.objects.get_or_create(
            organizacion=org, codigo="PRE",
            defaults={"nombre": "Preparaciones", "prefijo": "PRE", "es_materia_prima": True,
                      "cuenta_inventario_sugerida": "1410", "orden": 90})
        grupos["PRE"] = grupo
    nombre = rec.nombre.strip()
    for quitar in ("SUB-", "SUB -", "SUB "):
        if nombre.upper().startswith(quitar):
            nombre = nombre[len(quitar):].strip()
    nombre = nombre.capitalize()[:150]
    maestro = ProductoMaestro.objects.filter(organizacion=org, grupo=grupo, nombre=nombre).first()
    if maestro is None:
        maestro = ProductoMaestro.objects.create(organizacion=org, nombre=nombre, grupo=grupo, unidad=gramo,
                                                 sinonimos=normalizar(rec.nombre))
    pe, _ = ProductoEmpresa.objects.get_or_create(empresa=empresa, producto=maestro,
                                                  defaults={"clase": ProductoEmpresa.Clase.EN_PROCESO, "activo": True})
    return pe


def _clave_receta(nombre):
    """'SUB-LECHE DE TIGRE' y 'SUB - LECHE TIGRE' apuntan a la misma subreceta."""
    n = normalizar(nombre).replace("SUB -", "SUB-").replace("SUB- ", "SUB-")
    return " ".join(p for p in n.replace("-", " ").split() if p not in ("DE", "DEL", "LA", "EL", "Y"))


def leer_libro(libro):
    """(ingredientes_base, recetas) leídos del libro, sin tocar la base de datos."""
    base = []
    if "BASE INGREDIENTES" in libro.sheetnames:
        for fila in libro["BASE INGREDIENTES"].iter_rows(min_row=1, max_col=8, values_only=True):
            codigo, nombre, unidad, costo, _fmt, cantidad_compra, precio_compra, proveedor = (list(fila) + [None] * 8)[:8]
            if not nombre or normalizar(nombre) in ("INGREDIENTE", "INGREDIENTES") or normalizar(unidad) == "UD.MEDIDA":
                continue
            base.append({"codigo": str(codigo or "").strip(), "nombre": " ".join(str(nombre).split()),
                         "unidad": normalizar(unidad), "costo": _decimal(costo), "cantidad_compra": _decimal(cantidad_compra),
                         "precio_compra": _decimal(precio_compra), "proveedor": " ".join(str(proveedor or "").split())})
    recetas = []
    for hoja in libro.sheetnames:
        if normalizar(hoja) in HOJAS_NO_RECETA:
            continue
        ws = libro[hoja]
        nombre, precio, impuesto, lineas, en_tabla = None, None, Decimal("0"), [], False
        for fila in ws.iter_rows(min_row=1, max_row=min(ws.max_row, 120), max_col=9, values_only=True):
            fila = (list(fila) + [None] * 9)[:9]
            etiqueta = normalizar(fila[4])
            if etiqueta == "PRECIO DE VENTA AL PUBLICO":
                precio = _decimal(fila[6])
            elif etiqueta == "IMPUESTOS %":
                impuesto = _decimal(fila[6]) or Decimal("0")
            elif nombre is None and precio is None and isinstance(fila[4], str) and fila[4].strip() and not en_tabla \
                    and fila[5] is None:
                nombre = " ".join(fila[4].split())  # título de la ficha (antes del precio)
            if normalizar(fila[6]) == "GRAMOS/ML":
                en_tabla = True
                continue
            if not en_tabla:
                continue
            if normalizar(fila[8]) == "COSTE TOTAL" or normalizar(fila[7]) == "COSTE TOTAL":
                break  # fin de la tabla (debajo hay cuadros de comparación que no son receta)
            ingrediente = fila[5] if isinstance(fila[5], str) and fila[5].strip() else fila[4]
            if not (isinstance(ingrediente, str) and ingrediente.strip()):
                continue
            cantidad, unidad = _decimal(fila[6]), normalizar(fila[7])
            lineas.append({"nombre": " ".join(ingrediente.split()), "cantidad": cantidad, "unidad": unidad})
        # El nombre es el de la hoja (único en el libro); el título de la ficha a veces quedó copiado de otro plato.
        recetas.append({"hoja": hoja, "nombre": " ".join(hoja.split()), "titulo": nombre, "precio": precio,
                        "impuesto": impuesto, "lineas": lineas, "preparacion": normalizar(hoja).startswith("SUB")})
    return base, recetas


@transaction.atomic
def importar(archivo, empresa) -> Resultado:
    import openpyxl

    r = Resultado()
    import io

    contenido = archivo.read()
    libro = openpyxl.load_workbook(io.BytesIO(contenido), data_only=True, read_only=False)
    base, recetas = leer_libro(libro)
    if not base and not recetas:
        r.errores.append("El libro no tiene la hoja BASE INGREDIENTES ni hojas de recetas reconocibles.")
        return r
    # Excel guarda el resultado de cada fórmula; si el archivo se generó con otro programa y nadie lo abrió y guardó en
    # Excel, las fórmulas llegan sin valor y las cantidades quedarían vacías. No se toca nada: se pide guardar en Excel.
    sin_valor = [f"{d['nombre']} · {l['nombre']}" for d in recetas for l in d["lineas"] if l["cantidad"] is None]
    if sin_valor:
        formulas = openpyxl.load_workbook(io.BytesIO(contenido), data_only=False, read_only=False)
        con_formula = any(isinstance(c, str) and c.startswith("=") for d in recetas if d["hoja"] in formulas.sheetnames
                          for fila in formulas[d["hoja"]].iter_rows(min_row=1, max_row=120, min_col=7, max_col=7, values_only=True)
                          for c in fila)
        if con_formula or len(sin_valor) > 5:
            r.errores.append(
                f"{len(sin_valor)} ingredientes llegaron sin cantidad (ej. {', '.join(sin_valor[:3])}). El Excel tiene fórmulas sin "
                "calcular: ábralo en Excel, guárdelo y vuelva a subirlo. No se cambió ninguna receta.")
            return r
    org = empresa.organizacion
    unidades = {u.codigo: u for u in UnidadMedida.objects.all()}
    grupos = {g.codigo: g for g in GrupoInventario.objects.filter(organizacion__isnull=True)}
    grupos.update({g.codigo: g for g in GrupoInventario.objects.filter(organizacion=org)})
    catalogo = {}
    for p in catalogo_visible(org):
        for alias in [p.nombre, *p.sinonimos.splitlines()]:
            catalogo.setdefault(normalizar(alias), p)
    hoy = timezone.localdate()

    # 1) Ingredientes base → productos del catálogo activados en la empresa con su costo
    productos = {}
    for b in base:
        u = unidades.get(UNIDADES.get(b["unidad"], ""))
        if u is None:
            r.errores.append(f"{b['nombre']}: unidad «{b['unidad']}» no reconocida.")
            continue
        maestro = catalogo.get(normalizar(b["nombre"]))
        if maestro is not None and maestro.unidad.magnitud != u.magnitud:
            r.avisos.append(f"{b['nombre']}: el catálogo general lo maneja en {maestro.unidad.nombre.lower()} ({maestro.codigo}); "
                            f"se creó como producto propio en {u.nombre.lower()}, como viene en el formato.")
            maestro = None
        if maestro is None:
            maestro = ProductoMaestro.objects.create(organizacion=org, nombre=b["nombre"].capitalize(),
                                                     grupo=grupos.get(grupo_sugerido(b["nombre"])) or grupos["ABA"],
                                                     unidad=u, sinonimos=normalizar(b["nombre"]))
            catalogo[normalizar(b["nombre"])] = maestro
            r.productos_creados.append(f"{maestro.codigo} {maestro.nombre}")
        else:
            r.productos_existentes.append(f"{maestro.codigo} {maestro.nombre}")
        datos = {"activo": True, "proveedor_habitual": b["proveedor"][:150], "codigo_programa": b["codigo"][:30]}
        if b["cantidad_compra"] and b["precio_compra"] is not None:
            datos["presentacion_compra"] = f"{b['cantidad_compra'].normalize():f} {b['unidad'].lower()}"[:80]
        costo = b["costo"]
        if costo is None and b["cantidad_compra"] and b["precio_compra"] is not None:
            costo = b["precio_compra"] / b["cantidad_compra"]
        if costo is not None:
            try:
                datos["costo_promedio"] = (convertir(1, maestro.unidad, u) * costo).quantize(Decimal("0.0001"))
                datos["costo_actualizado"] = hoy
            except ErrorCosteo:
                r.errores.append(f"{b['nombre']}: en el formato está en {u.nombre.lower()} pero el catálogo lo maneja en "
                                 f"{maestro.unidad.nombre.lower()} ({maestro.codigo}). Corrija la unidad para costearlo.")
        pe, _ = ProductoEmpresa.objects.update_or_create(empresa=empresa, producto=maestro, defaults=datos)
        productos[normalizar(b["nombre"])] = pe

    # 2) Recetas: primero se crean todas (las subrecetas pueden usarse antes de su hoja)
    existentes = {_clave_receta(x.nombre): x for x in Receta.objects.filter(empresa=empresa)}
    objetos, alias = {}, {}
    gramo = unidades["GRM"]
    for d in recetas:
        clave = _clave_receta(d["nombre"])
        rec = existentes.get(clave)
        valores = {"tipo": Receta.Tipo.PREPARACION if d["preparacion"] else Receta.Tipo.PLATO,
                   "precio_carta": d["precio"] if d["precio"] else None, "tarifa_impoconsumo": d["impuesto"],
                   "precio_incluye_impoconsumo": True, "porcentaje_adicionales": Decimal("10"),  # margen de seguridad del formato
                   "porcentaje_cif": Decimal("0")}
        if rec is None:
            rec = Receta(empresa=empresa, nombre=d["nombre"][:150], **valores)
            r.recetas_creadas.append(d["nombre"])
        else:
            for k, v in valores.items():
                setattr(rec, k, v)
            r.recetas_actualizadas.append(d["nombre"])
        if d["preparacion"]:  # rinde = suma de lo que entra en gramos/ml (se ajusta luego con el rendimiento real)
            total = sum((l["cantidad"] or 0) for l in d["lineas"] if UNIDADES.get(l["unidad"]) in ("GRM", "MLT"))
            rec.rinde_cantidad, rec.rinde_unidad = (Decimal(total) or Decimal("1")), gramo
        rec.save()
        if d["preparacion"] and not rec.producto_resultado_id:
            rec.producto_resultado = _producto_preparacion(rec, empresa, org, gramo, grupos)
            rec.save(update_fields=["producto_resultado"])
            r.productos_creados.append(f"{rec.producto_resultado.producto.codigo} {rec.producto_resultado.producto.nombre}")
        objetos[clave] = (rec, d)
        if d["titulo"]:
            alias.setdefault(_clave_receta(d["titulo"]), (rec, d))

    for clave, (rec, d) in objetos.items():
        if d["titulo"] and _clave_receta(d["titulo"]) != clave and _clave_receta(d["titulo"]) in objetos:
            r.avisos.append(f"{d['nombre']}: el título de la ficha dice «{d['titulo']}», que es otro plato. Revise la hoja.")
        rec.ingredientes.all().delete()
        if not d["lineas"]:
            r.avisos.append(f"{d['nombre']}: la hoja no tiene ingredientes; quedó en borrador para completarla.")
        for orden, l in enumerate(d["lineas"]):
            u = unidades.get(UNIDADES.get(l["unidad"], ""))
            if u is None or not l["cantidad"]:
                r.errores.append(f"{d['nombre']} · {l['nombre']}: cantidad o unidad «{l['unidad']}» no válida.")
                continue
            sub = objetos.get(_clave_receta(l["nombre"])) or alias.get(_clave_receta(l["nombre"]))
            producto = productos.get(normalizar(l["nombre"]))
            if sub is not None and sub[0].pk != rec.pk and sub[1]["lineas"]:
                if u.magnitud != gramo.magnitud and UNIDADES.get(l["unidad"]) == "MLT":
                    u = gramo  # las salsas se pesan igual en ml o g para el costeo del formato
                IngredienteReceta.objects.create(receta=rec, subreceta=sub[0], unidad=u, cantidad_bruta=l["cantidad"], orden=orden)
            elif producto is not None:
                IngredienteReceta.objects.create(receta=rec, producto=producto, unidad=u, cantidad_bruta=l["cantidad"], orden=orden)
            elif sub is not None:
                r.avisos.append(f"{d['nombre']} · {l['nombre']}: la subreceta no tiene ingredientes ni precio en la base.")
            else:
                r.errores.append(f"{d['nombre']} · {l['nombre']}: no está en BASE INGREDIENTES ni es una subreceta.")
    return r
