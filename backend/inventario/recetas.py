"""
Costeo de recetas e importación del FORMATO DE RECETAS 2.0.

Mejoras sobre el Excel:
- En el Excel el costo de la línea es cantidad × costo promedio sin importar la unidad:
  si la receta pide 200 g de un producto que cuesta $20.000 el kilo, da $4.000.000.
  Aquí la cantidad se convierte a la unidad del producto (200 g = 0,2 kg → $4.000).
- Las preparaciones (salsas, fondos) se usan como ingredientes con su costo real.
- El % de costo se mide contra el precio de carta sin impoconsumo.
"""
import unicodedata
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.utils import timezone

from .models import GrupoInventario, IngredienteReceta, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida, catalogo_visible

CERO = Decimal("0")


class ErrorCosteo(Exception):
    pass


def convertir(cantidad, de: UnidadMedida, a: UnidadMedida):
    """Convierte entre unidades de la misma magnitud (g↔kg↔libra, ml↔litro↔botella, und↔docena)."""
    if de.pk == a.pk:
        return Decimal(cantidad)
    if de.magnitud != a.magnitud:
        raise ErrorCosteo(f"No se puede convertir {de.nombre} a {a.nombre}: son magnitudes distintas.")
    return Decimal(cantidad) * de.factor_base / a.factor_base


def _pesos(v):
    return Decimal(v).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


@dataclass
class LineaCosteo:
    ingrediente: str
    unidad: str
    bruto: Decimal
    neto: Decimal
    rendimiento: Decimal  # neto / bruto
    costo_unitario: Decimal  # por la unidad del producto o del rendimiento de la subreceta
    unidad_costo: str
    costo: Decimal


@dataclass
class Costeo:
    receta: str
    lineas: list = field(default_factory=list)
    subtotal: Decimal = CERO  # materia prima
    adicionales: Decimal = CERO
    cif: Decimal = CERO
    total: Decimal = CERO
    porciones: Decimal = Decimal("1")
    costo_porcion: Decimal = CERO
    precio_sugerido: Decimal = CERO  # por porción
    costo_pct_sugerido: Decimal = CERO  # materia prima / precio sugerido
    precio_carta: Decimal = None
    precio_carta_neto: Decimal = None  # sin impoconsumo
    costo_pct_carta: Decimal = None
    peso_total_g: Decimal = CERO
    peso_porcion_g: Decimal = CERO
    avisos: list = field(default_factory=list)


def costear(receta: Receta, _pila=()) -> Costeo:
    if receta.pk in _pila:
        raise ErrorCosteo(f"La receta {receta} se usa a sí misma a través de sus subrecetas.")
    c = Costeo(receta=str(receta), porciones=receta.porciones or Decimal("1"))
    for ing in receta.ingredientes.select_related("producto__producto__unidad", "subreceta__rinde_unidad", "unidad"):
        neto = ing.cantidad_neta if ing.cantidad_neta is not None else ing.cantidad_bruta
        rend = (neto / ing.cantidad_bruta) if ing.cantidad_bruta else CERO
        if ing.producto_id:
            p = ing.producto
            unidad_costo = p.producto.unidad
            unitario = p.costo_promedio
            nombre = p.producto.nombre
            if not unitario:
                c.avisos.append(f"{nombre} no tiene costo promedio en esta empresa.")
        else:
            sub = ing.subreceta
            if not (sub.rinde_cantidad and sub.rinde_unidad_id):
                raise ErrorCosteo(f"La preparación {sub} no dice cuánto rinde.")
            unidad_costo = sub.rinde_unidad
            unitario = costear(sub, _pila + (receta.pk,)).total / sub.rinde_cantidad
            nombre = f"{sub.nombre} (preparación)"
        cantidad = convertir(ing.cantidad_bruta, ing.unidad, unidad_costo)
        costo = cantidad * unitario
        c.lineas.append(LineaCosteo(nombre, ing.unidad.nombre, ing.cantidad_bruta, neto, rend.quantize(Decimal("0.0001")),
                                    unitario, unidad_costo.nombre, _pesos(costo)))
        c.subtotal += costo
        if ing.unidad.magnitud == UnidadMedida.Magnitud.MASA:
            c.peso_total_g += neto * ing.unidad.factor_base
    c.subtotal = _pesos(c.subtotal)
    c.adicionales = _pesos(c.subtotal * receta.porcentaje_adicionales / 100)
    c.cif = _pesos(c.subtotal * receta.porcentaje_cif / 100)
    c.total = c.subtotal + c.adicionales + c.cif
    c.costo_porcion = _pesos(c.total / c.porciones)
    c.precio_sugerido = _pesos(c.costo_porcion * receta.factor_margen)
    if c.precio_sugerido:
        c.costo_pct_sugerido = (c.subtotal / c.porciones / c.precio_sugerido * 100).quantize(Decimal("0.01"))
    c.peso_porcion_g = (c.peso_total_g / c.porciones).quantize(Decimal("0.1"))
    if receta.precio_carta:
        neto = receta.precio_carta
        if receta.precio_incluye_impoconsumo:
            neto = receta.precio_carta / (1 + receta.tarifa_impoconsumo / 100)
        c.precio_carta, c.precio_carta_neto = receta.precio_carta, _pesos(neto)
        c.costo_pct_carta = (c.subtotal / c.porciones / neto * 100).quantize(Decimal("0.01"))
    return c


# ====================================================================== importación del Excel
UNIDADES_FORMATO = {
    "KILO": "KGM", "KILOS": "KGM", "KG": "KGM", "LIBRA": "LBR", "LIBRAS": "LBR", "GRAMO": "GRM", "GRAMOS": "GRM",
    "GR": "GRM", "LITRO": "LTR", "LITROS": "LTR", "C.C.": "MLT", "CC": "MLT", "ML": "MLT", "UND": "94",
    "UNIDAD": "94", "UNIDADES": "94", "BOTELLA": "BO", "1/2 BOTELLA": "MBO", "MEDIA BOTELLA": "MBO",
    "COPA": "COPA", "TRAGO": "TRG", "DOCENA": "DZN",
}


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().split())


@dataclass
class ResultadoImportacion:
    creados: list = field(default_factory=list)
    existentes: list = field(default_factory=list)
    errores: list = field(default_factory=list)


@transaction.atomic
def importar_materias_primas(archivo, empresa) -> ResultadoImportacion:
    """
    Lee la hoja MATERIAS PRIMAS del formato (desde la fila 16: nombre, unidad, costo promedio,
    presentación, proveedor, usado en, grupo). Si el producto ya está en el catálogo (por
    nombre o sinónimo) lo reutiliza; si no, lo crea con código automático de su grupo.
    Lo activa en la empresa con su costo promedio.
    """
    import openpyxl

    r = ResultadoImportacion()
    libro = openpyxl.load_workbook(archivo, data_only=True, read_only=True)
    if "MATERIAS PRIMAS" not in libro.sheetnames:
        r.errores.append("El archivo no tiene la hoja MATERIAS PRIMAS.")
        return r
    org = empresa.organizacion
    grupos = {normalizar(g.nombre): g for g in GrupoInventario.objects.filter(organizacion__isnull=True)}
    grupos.update({normalizar(g.nombre): g for g in GrupoInventario.objects.filter(organizacion=org)})
    unidades = {u.codigo: u for u in UnidadMedida.objects.all()}
    existentes = {}
    for p in catalogo_visible(org):
        for alias in [p.nombre, *p.sinonimos.splitlines()]:
            existentes.setdefault(normalizar(alias), p)
    hoy = timezone.localdate()
    for n, fila in enumerate(libro["MATERIAS PRIMAS"].iter_rows(min_row=16, max_col=9, values_only=True), start=16):
        # A código, B nombre, C unidad, D costo promedio, E presentación, F valor por unidad, G proveedor, H usado en, I grupo
        _, nombre, unidad, costo, presentacion, _vr_unidad, proveedor, _usado, grupo = (list(fila) + [None] * 9)[:9]
        if not nombre or not str(nombre).strip():
            continue
        nombre = " ".join(str(nombre).split())
        g = grupos.get(normalizar(grupo))
        u = unidades.get(UNIDADES_FORMATO.get(normalizar(unidad), ""))
        if g is None:
            r.errores.append(f"Fila {n} ({nombre}): grupo «{grupo}» no existe.")
            continue
        if u is None:
            r.errores.append(f"Fila {n} ({nombre}): unidad «{unidad}» no reconocida.")
            continue
        maestro = existentes.get(normalizar(nombre))
        if maestro is None:
            maestro = ProductoMaestro.objects.create(organizacion=org, nombre=nombre.capitalize(), grupo=g, unidad=u,
                                                     sinonimos=normalizar(nombre))
            existentes[normalizar(nombre)] = maestro
            r.creados.append(f"{maestro.codigo} {maestro.nombre}")
        else:
            r.existentes.append(f"{maestro.codigo} {maestro.nombre}")
        datos = {"activo": True, "presentacion_compra": str(presentacion or "")[:80],
                 "proveedor_habitual": str(proveedor or "")[:150]}
        if costo not in (None, ""):
            try:
                # El costo del Excel está en la unidad de la fila; se lleva a la unidad del producto.
                datos["costo_promedio"] = convertir(1, maestro.unidad, u) * Decimal(str(costo))
                datos["costo_actualizado"] = hoy
            except (ErrorCosteo, ArithmeticError) as e:
                r.errores.append(f"Fila {n} ({nombre}): {e}")
        ProductoEmpresa.objects.update_or_create(empresa=empresa, producto=maestro, defaults=datos)
    return r
