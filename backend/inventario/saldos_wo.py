"""
Saldos iniciales de inventario desde World Office («Saldo de productos y valoración de inventarios», Excel).

Cada fila trae código, nombre, unidad, categoría, cantidad y costo unitario a la fecha del informe. Se activa
el producto en la empresa (lo reconoce por el código de WO o por el nombre; si no existe lo crea en el
catálogo con su grupo), y se registra en el kárdex una entrada de saldo inicial a ese costo. Primero se ve
la vista previa; reimportar la misma fecha no duplica.
"""
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .models import GrupoInventario, MovimientoInventario, ProductoEmpresa, ProductoMaestro, UnidadMedida, catalogo_visible
from .produccion import entrada, existencia
from .recetas import ErrorCosteo, convertir, normalizar
from .recetas_por_hoja import grupo_sugerido

UNIDADES_WO = {"UNIDAD": "94", "UND": "94", "GRAMO": "GRM", "GRAMOS": "GRM", "MILILITRO": "MLT", "KILO": "KGM",
               "KILOGRAMO": "KGM", "LITRO": "LTR", "LIBRA": "LBR", "BOTELLA": "BO"}
# Categoría de WO → (grupo de inventario, clase del producto en la empresa)
CATEGORIAS = {"TINTOS": ("VIN", "RV"), "BLANCOS": ("VIN", "RV"), "ROSADOS": ("VIN", "RV"), "ESPECIALES": ("VIN", "RV"),
              "BURBUJAS": ("VIN", "RV"), "VINOS": ("VIN", "RV"), "DESTILADOS": ("LIC", "RV"), "LICORES": ("LIC", "RV"),
              "CERVEZAS": ("CER", "RV"), "BEBIDAS FRIAS": ("AGU", "RV"), "BEBIDAS": ("AGU", "RV"),
              "PRODUCTOS VITRINA": ("ABA", "RV"), "EMPAQUES": ("EMP", "EM"), "DESECHABLES": ("EMP", "EM"), "ASEO": ("ASE", "MP")}


def _grupo_y_clase(categoria, nombre):
    c = normalizar(categoria)
    for clave, valor in CATEGORIAS.items():
        if c.startswith(clave):
            return valor
    return grupo_sugerido(nombre), "MP"  # ALIMENTOS y lo demás: materia prima


def _dec(v):
    try:
        return Decimal(str(v)) if v not in (None, "") else None
    except InvalidOperation:
        return None


@dataclass
class Resultado:
    fecha: str = ""
    empresa: str = ""
    nit: str = ""
    filas: int = 0
    productos_nuevos: list = field(default_factory=list)
    productos_reconocidos: int = 0
    valor_total: Decimal = Decimal("0")
    por_clase: dict = field(default_factory=dict)
    registrados: int = 0
    omitidos: list = field(default_factory=list)
    errores: list = field(default_factory=list)


def leer(archivo):
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    inicio = next((i for i, f in enumerate(filas[:15]) if f and normalizar(f[0]) == "CODIGO PRODUCTO"), None)
    if inicio is None:
        raise ValueError("El Excel no es el informe «Saldo de productos y valoración de inventarios» de World Office.")
    cabecera = {"empresa": str(filas[1][0] or "") if len(filas) > 1 else "", "nit": re.sub(r"\D", "", str(filas[2][0] or ""))
                if len(filas) > 2 else "", "fecha": str(filas[3][0] or "") if len(filas) > 3 else ""}
    datos = []
    for n, f in enumerate(filas[inicio + 1:], start=inicio + 2):
        f = (f + [None] * 8)[:8]
        codigo, nombre, _ref, unidad, categoria, cantidad, unitario, total = f
        if normalizar(codigo).startswith("TOTAL"):
            break  # después del total general solo viene el pie del informe
        if not codigo or not nombre:
            continue
        datos.append({"fila": n, "codigo": str(codigo).strip(), "nombre": " ".join(str(nombre).split()),
                      "unidad": normalizar(unidad), "categoria": str(categoria or "").strip(), "cantidad": _dec(cantidad),
                      "unitario": _dec(unitario), "total": _dec(total)})
    return cabecera, datos


def importar(archivo, empresa, *, registrar=False, referencia="SALDO INICIAL WO"):
    r = Resultado()
    try:
        cab, datos = leer(archivo)
    except ValueError as e:
        r.errores.append(str(e))
        return r
    r.fecha, r.empresa, r.nit, r.filas = cab["fecha"], cab["empresa"], cab["nit"], len(datos)
    if r.nit and r.nit != empresa.nit:
        r.errores.append(f"El informe es del NIT {r.nit} y la empresa activa es {empresa.nit}.")
    if registrar and MovimientoInventario.objects.filter(empresa=empresa, origen=MovimientoInventario.Origen.INICIAL,
                                                         referencia=referencia).exists():
        r.errores.append("Esta empresa ya tiene cargados los saldos iniciales de World Office. Para corregir, use un ajuste por conteo.")
    org = empresa.organizacion
    unidades = {u.codigo: u for u in UnidadMedida.objects.all()}
    grupos = {g.codigo: g for g in GrupoInventario.objects.filter(organizacion__isnull=True)}
    grupos.update({g.codigo: g for g in GrupoInventario.objects.filter(organizacion=org)})
    por_codigo = {p.codigo_programa: p for p in ProductoEmpresa.objects.filter(empresa=empresa).exclude(codigo_programa="")
                  .select_related("producto__unidad")}
    catalogo = {}
    for p in catalogo_visible(org).select_related("unidad"):
        for alias in [p.nombre, *p.sinonimos.splitlines()]:
            catalogo.setdefault(normalizar(alias), p)

    with transaction.atomic():
        for d in datos:
            u = unidades.get(UNIDADES_WO.get(d["unidad"], ""))
            if u is None:
                r.errores.append(f"Fila {d['fila']} ({d['nombre']}): unidad «{d['unidad']}» no reconocida.")
                continue
            if d["cantidad"] is None or d["unitario"] is None:
                r.errores.append(f"Fila {d['fila']} ({d['nombre']}): falta la cantidad o el valor unitario.")
                continue
            grupo, clase = _grupo_y_clase(d["categoria"], d["nombre"])
            pe = por_codigo.get(d["codigo"])
            maestro = pe.producto if pe else catalogo.get(normalizar(d["nombre"]))
            if maestro is not None and maestro.unidad.magnitud != u.magnitud:
                maestro, pe = None, None  # otra unidad: producto propio con la unidad de WO
            if maestro is None:
                r.productos_nuevos.append(f"{d['codigo']} {d['nombre']}")
                if registrar:
                    maestro = ProductoMaestro.objects.create(organizacion=org, nombre=d["nombre"].capitalize()[:150],
                                                             grupo=grupos.get(grupo) or grupos["ABA"], unidad=u,
                                                             sinonimos=normalizar(d["nombre"]))
                    catalogo[normalizar(d["nombre"])] = maestro
            else:
                r.productos_reconocidos += 1
            valor = (d["cantidad"] * d["unitario"]).quantize(Decimal("1"))
            if d["cantidad"] <= 0:
                r.omitidos.append(f"{d['codigo']} {d['nombre']}: cantidad {d['cantidad']} (sin saldo para cargar)")
                continue
            r.valor_total += valor
            nombre_clase = dict(ProductoEmpresa.Clase.choices)[clase]
            r.por_clase[nombre_clase] = r.por_clase.get(nombre_clase, Decimal("0")) + valor
            if not registrar or maestro is None:
                continue
            if pe is None:
                pe, _ = ProductoEmpresa.objects.get_or_create(empresa=empresa, producto=maestro,
                                                              defaults={"clase": clase, "codigo_programa": d["codigo"][:30]})
            if not pe.codigo_programa:
                pe.codigo_programa = d["codigo"][:30]
                pe.save(update_fields=["codigo_programa"])
            try:  # cantidad y costo en la unidad del producto del catálogo
                cantidad = convertir(d["cantidad"], u, maestro.unidad)
                unitario = d["unitario"] / convertir(1, u, maestro.unidad)
            except ErrorCosteo as e:
                r.errores.append(f"{d['nombre']}: {e}")
                continue
            if existencia(pe) != 0:
                r.omitidos.append(f"{d['codigo']} {d['nombre']}: ya tiene movimientos en el kárdex")
                continue
            entrada(pe, cantidad, unitario, MovimientoInventario.Origen.INICIAL, referencia=referencia)
            r.registrados += 1
        if registrar and r.errores:
            transaction.set_rollback(True)
            r.registrados = 0
    return r
