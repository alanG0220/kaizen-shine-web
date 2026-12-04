"""
Carga de la carta del POS sin digitarla: desde un Excel o desde las recetas ya importadas.

Excel (primera hoja, una fila por producto; los encabezados se reconocen sin importar mayúsculas ni tildes):
    Categoría | Nombre | Precio | Código (opcional) | Impoconsumo % (opcional) | IVA % (opcional) | Tipo (opcional)
    | Receta (opcional) | Impuesto mesa / Impuesto para llevar / Impuesto domicilio (opcionales)
    | Precio <lista> (opcionales, una columna por lista de precios)
Tipo: «plato» (por defecto) o «producto» (reventa: vinos, bebidas, productos de vitrina).
Receta: nombre de la receta (o del producto) en Kaizen cuando el nombre en la carta es distinto (p. ej.
«Tablita para picar x 2» en la carta y «TABLITA X 2» en el libro de recetas). Sirve también para que dos líneas
de la carta vendan el mismo producto, como un vino en mesa y el mismo vino para llevar con otro precio.

Impuesto por canal: «Impoconsumo», «IVA» o «Ninguno». Así el mismo producto puede llevar impoconsumo en la mesa
e IVA para llevar. Sin esas columnas, cada ítem cobra la tarifa que tenga (impoconsumo o IVA) en todos los canales.
Listas de precios: cada columna «Precio <nombre>» (p. ej. «Precio para llevar») crea o actualiza esa lista; el punto de
venta elige qué lista usa en cada canal.

Cada fila se cruza con una receta (por la columna Receta o por nombre) o con un producto de la empresa (por código de WO o nombre).
Si no existe, un plato queda como receta en borrador para completar después y un producto se crea en el
catálogo como mercancía para la venta. Reimportar actualiza precio y categoría sin duplicar.
El precio de la carta pasa también a la receta, para que el margen se calcule con lo que cobra el POS.
"""
import io
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation

from django.core.exceptions import ValidationError
from django.db import transaction

from inventario.models import GrupoInventario, ProductoEmpresa, ProductoMaestro, Receta, UnidadMedida, catalogo_visible
from inventario.recetas import normalizar
from inventario.recetas_por_hoja import grupo_sugerido

from .models import CategoriaCarta, ItemCarta, ListaPrecios, PrecioLista

COLUMNAS = {
    "categoria": ("CATEGORIA", "CATEGORIA DE LA CARTA", "SECCION", "GRUPO"),
    "nombre": ("NOMBRE", "PRODUCTO", "PLATO", "ITEM", "DESCRIPCION"),
    "precio": ("PRECIO", "PRECIO DE VENTA", "PRECIO CARTA", "PVP", "VALOR"),
    "codigo": ("CODIGO", "COD", "SKU", "REFERENCIA"),
    "inc": ("IMPOCONSUMO", "IMPOCONSUMO %", "INC", "INC %", "ICO", "ICO %"),
    "iva": ("IVA", "IVA %"),
    "tipo": ("TIPO",),
    "receta": ("RECETA", "RECETA KAIZEN", "NOMBRE RECETA", "VINCULAR CON", "PRODUCTO KAIZEN"),
    "imp_mesa": ("IMPUESTO MESA", "IMPUESTO EN MESA"),
    "imp_llevar": ("IMPUESTO PARA LLEVAR", "IMPUESTO LLEVAR"),
    "imp_domicilio": ("IMPUESTO DOMICILIO", "IMPUESTO A DOMICILIO"),
}
REGLAS = {"IMPOCONSUMO": "INC", "INC": "INC", "ICO": "INC", "IVA": "IVA", "NINGUNO": "NIN", "SIN IMPUESTO": "NIN",
          "NO": "NIN", "EXCLUIDO": "NIN", "EXENTO": "NIN"}
PRECIOS_BASE = {n.rstrip(" %") for n in COLUMNAS["precio"]}


@dataclass
class Resultado:
    creados: list = field(default_factory=list)
    actualizados: list = field(default_factory=list)
    recetas_borrador: list = field(default_factory=list)
    productos_nuevos: list = field(default_factory=list)
    listas: list = field(default_factory=list)
    errores: list = field(default_factory=list)

    def dict(self):
        return asdict(self)


def _dec(v):
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace("$", "").replace(".", "").replace(",", ".")) if isinstance(v, str) else Decimal(str(v))
    except InvalidOperation:
        return None


def plantilla():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Carta"
    ws.append(["Categoría", "Nombre", "Precio", "Código", "Impoconsumo %", "IVA %", "Tipo", "Receta",
               "Impuesto mesa", "Impuesto para llevar", "Impuesto domicilio", "Precio para llevar"])
    ws.append(["Entradas", "Ceviche de la casa", 32000, "", 8, 0, "plato", "CEVICHE", "", "", "", ""])
    ws.append(["Vinos", "Vino tinto de la casa botella", 95000, "VT01", 8, 19, "producto", "",
               "Impoconsumo", "IVA", "Impoconsumo", 80000])
    for col, ancho in zip("ABCDEFGHIJKL", (18, 40, 12, 12, 14, 8, 10, 30, 14, 18, 18, 18)):
        ws.column_dimensions[col].width = ancho
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _filas(archivo):
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    for i, f in enumerate(filas[:15]):
        titulos = [normalizar(x).rstrip(" %") if x else "" for x in f]
        idx = {}
        for clave, nombres in COLUMNAS.items():
            for j, t in enumerate(titulos):
                if t in {n.rstrip(" %") for n in nombres}:
                    idx.setdefault(clave, j)
        if {"nombre", "precio"} <= idx.keys():
            listas = {j: " ".join(str(f[j]).split()[1:]).strip().capitalize() for j, t in enumerate(titulos)
                      if t.startswith("PRECIO ") and t not in PRECIOS_BASE and len(t.split()) > 1}
            return idx, filas[i + 1:], i + 2, listas
    raise ValueError("No encontré los encabezados. La hoja debe tener al menos las columnas «Nombre» y «Precio» "
                     "(y «Categoría»). Descargue la plantilla.")


def _categoria(empresa, nombre, cache):
    nombre = " ".join(str(nombre or "Sin categoría").split())[:80] or "Sin categoría"
    clave = normalizar(nombre)
    if clave not in cache:
        cat = next((c for c in CategoriaCarta.objects.filter(empresa=empresa) if normalizar(c.nombre) == clave), None)
        cache[clave] = cat or CategoriaCarta.objects.create(empresa=empresa, nombre=nombre,
                                                            orden=CategoriaCarta.objects.filter(empresa=empresa).count())
    return cache[clave]


@transaction.atomic
def importar_excel(archivo, empresa, inc_por_defecto=Decimal("8")):
    r = Resultado()
    try:
        idx, filas, primera, columnas_lista = _filas(archivo)
    except ValueError as e:
        r.errores.append(str(e))
        return r
    recetas = {normalizar(x.nombre): x for x in Receta.objects.filter(empresa=empresa).exclude(estado="INA")}
    productos = {}
    for p in ProductoEmpresa.objects.filter(empresa=empresa).select_related("producto"):
        productos.setdefault(normalizar(p.producto.nombre), p)
        if p.codigo_programa:
            productos.setdefault(normalizar(p.codigo_programa), p)
    items = {normalizar(i.nombre): i for i in ItemCarta.objects.filter(empresa=empresa)}
    listas = {}
    for j, nombre_lista in columnas_lista.items():
        lista = next((x for x in ListaPrecios.objects.filter(empresa=empresa) if normalizar(x.nombre) == normalizar(nombre_lista)),
                     None) or ListaPrecios.objects.create(empresa=empresa, nombre=nombre_lista[:80])
        listas[j] = lista
        r.listas.append(lista.nombre)
    cats, org = {}, empresa.organizacion
    catalogo = {normalizar(p.nombre): p for p in catalogo_visible(org)}
    grupos = {g.codigo: g for g in GrupoInventario.objects.filter(organizacion__isnull=True)}
    unidad = UnidadMedida.objects.get(codigo="94")
    for n, f in enumerate(filas, start=primera):
        f = list(f) + [None] * 10
        val = lambda k: f[idx[k]] if k in idx else None  # noqa: E731
        nombre = " ".join(str(val("nombre") or "").split())
        if not nombre:
            continue
        precio = _dec(val("precio"))
        if precio is None or precio < 0:
            r.errores.append(f"Fila {n} ({nombre}): precio no válido «{val('precio')}».")
            continue
        inc, iva = _dec(val("inc")), _dec(val("iva"))
        reglas = {}
        for clave, campo in (("imp_mesa", "impuesto_mesa"), ("imp_llevar", "impuesto_llevar"),
                             ("imp_domicilio", "impuesto_domicilio")):
            texto = normalizar(val(clave))
            if texto:
                if texto not in REGLAS:
                    r.errores.append(f"Fila {n} ({nombre}): impuesto «{val(clave)}» no reconocido "
                                     "(use Impoconsumo, IVA o Ninguno).")
                reglas[campo] = REGLAS.get(texto, "AUT")
        if iva and not reglas:
            inc = Decimal("0")
        elif inc is None:
            inc = inc_por_defecto if not reglas or "INC" in reglas.values() else Decimal("0")
        codigo = str(val("codigo") or "").strip()[:30]
        es_producto = normalizar(val("tipo")).startswith(("PRODUCTO", "REVENTA", "MERCANCIA"))
        receta, producto = None, None
        pedida = " ".join(str(val("receta") or "").split())
        if not es_producto:
            receta = recetas.get(normalizar(pedida or nombre))
            if pedida and receta is None:
                r.errores.append(f"Fila {n} ({nombre}): no existe la receta «{pedida}».")
                continue
        elif pedida:
            producto = productos.get(normalizar(pedida))
            if producto is None:
                r.errores.append(f"Fila {n} ({nombre}): no existe el producto «{pedida}» (debe estar en una fila anterior "
                                 "o en el inventario).")
                continue
        if receta is None and producto is None:
            producto = productos.get(normalizar(codigo)) if codigo else None
            producto = producto or productos.get(normalizar(nombre))
        if receta is None and producto is None:
            if es_producto:
                maestro = catalogo.get(normalizar(nombre)) or ProductoMaestro.objects.create(
                    organizacion=org, nombre=nombre.capitalize()[:150], unidad=unidad, sinonimos=normalizar(nombre),
                    grupo=grupos.get(grupo_sugerido(nombre)) or grupos["ABA"], tarifa_iva=iva or 0)
                producto, _ = ProductoEmpresa.objects.get_or_create(empresa=empresa, producto=maestro,
                                                                    defaults={"clase": "RV", "codigo_programa": codigo})
                productos[normalizar(nombre)] = producto
                if codigo:
                    productos[normalizar(codigo)] = producto
                r.productos_nuevos.append(nombre)
            else:
                receta = Receta.objects.create(empresa=empresa, nombre=nombre[:150], tipo=Receta.Tipo.PLATO,
                                               precio_carta=precio, tarifa_impoconsumo=inc)
                recetas[normalizar(nombre)] = receta
                r.recetas_borrador.append(nombre)
        if producto is not None:
            productos.setdefault(normalizar(nombre), producto)  # otra línea puede vincularse por el nombre en la carta
        if receta is not None and receta.precio_carta != precio:
            receta.precio_carta = precio  # la carta manda: el costeo de la receta usa el precio que cobra el POS
            receta.save(update_fields=["precio_carta"])
        datos = {"categoria": _categoria(empresa, val("categoria"), cats), "receta": receta, "producto": producto,
                 "nombre": nombre[:150], "codigo": codigo, "precio": precio, "tarifa_inc": inc, "tarifa_iva": iva or 0,
                 "impuesto_mesa": "AUT", "impuesto_llevar": "AUT", "impuesto_domicilio": "AUT", **reglas}
        item = items.get(normalizar(nombre))
        if item is None:
            item = ItemCarta(empresa=empresa, **datos)
            r.creados.append(nombre)
        else:
            for k, v in datos.items():
                setattr(item, k, v)
            r.actualizados.append(nombre)
        try:
            item.full_clean()
        except ValidationError as e:
            r.errores.append(f"Fila {n} ({nombre}): {' '.join(e.messages)}")
            continue
        item.save()
        items[normalizar(nombre)] = item
        for j, lista in listas.items():
            valor = _dec(f[j])
            if valor is None:
                continue
            if valor < 0:
                r.errores.append(f"Fila {n} ({nombre}): precio de «{lista.nombre}» no válido.")
                continue
            PrecioLista.objects.update_or_create(lista=lista, item=item, defaults={"precio": valor})
    if r.errores:
        transaction.set_rollback(True)
        r.creados, r.actualizados, r.recetas_borrador, r.productos_nuevos = [], [], [], []
    return r


@transaction.atomic
def desde_recetas(empresa, categoria="Platos", inc_por_defecto=Decimal("8")):
    """Lleva a la carta los platos con precio de carta que aún no están en ella."""
    r = Resultado()
    cat = _categoria(empresa, categoria, {})
    en_carta = set(ItemCarta.objects.filter(empresa=empresa, receta__isnull=False).values_list("receta_id", flat=True))
    for rec in Receta.objects.filter(empresa=empresa, tipo=Receta.Tipo.PLATO).exclude(estado="INA").order_by("nombre"):
        if rec.pk in en_carta:
            continue
        if not rec.precio_carta:
            r.errores.append(f"{rec.nombre}: no tiene precio de carta.")
            continue
        inc = rec.tarifa_impoconsumo if rec.tarifa_impoconsumo is not None else inc_por_defecto
        ItemCarta.objects.create(empresa=empresa, categoria=cat, receta=rec, nombre=rec.nombre[:150],
                                 precio=rec.precio_carta, tarifa_inc=inc)
        r.creados.append(rec.nombre)
    return r
