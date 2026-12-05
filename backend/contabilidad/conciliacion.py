"""
Conciliación bancaria: se sube el extracto del banco y se cruza contra los movimientos contables de la cuenta.

1. Lectura: Excel o CSV de cualquier banco (Bancolombia, Davivienda, Bogotá, BBVA, Nequi…). Se busca la fila de títulos
   (fecha, descripción y valor, o débitos/créditos por separado); el CSV de Bancolombia sin títulos también se reconoce.
2. Cruce automático: misma cuenta, mismo valor y fecha cercana (±5 días); a igualdad, gana la referencia que coincide
   y la fecha más próxima. Cada movimiento contable se cruza una sola vez.
3. Lo que el banco cobró o abonó y no está en libros (4x1000, comisiones, cuota de manejo, intereses, retenciones)
   se registra en un comprobante NBA con las cuentas sugeridas.
4. Informe: saldo en libros vs. saldo del banco, con las partidas que explican la diferencia.
"""
import csv
import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from . import servicios as S
from .models import Clase, Comprobante, ExtractoBancario, LineaExtracto, Movimiento

CERO = Decimal("0")
CENTAVO = Decimal("0.01")
DIAS = 5

# Qué es cada cobro o abono del banco que no está en libros (palabras de la descripción → cuenta sugerida)
CLASES = [
    ("gmf", "Gravamen a los movimientos financieros (4x1000)", ("4X1000", "4 X 1000", "GMF", "GRAVAMEN", "IMPTO GOBIERNO", "IMPUESTO GOBIERNO"), "511595"),
    ("iva", "IVA de comisiones bancarias", ("IVA",), "530505"),
    ("comision", "Comisiones bancarias", ("COMISION", "COMIS", "CUOTA MANEJO", "CUOTA DE MANEJO", "SERVICIO PORTAL", "CHEQUERA",
                                         "TRANSFERENCIA INTERBANC", "COSTO TRANSF", "CARGO"), "530515"),
    ("retencion", "Retención en la fuente practicada por el banco", ("RETEFUENTE", "RETENCION", "RTE FTE", "RETE FUENTE"), "135515"),
    ("interes_abono", "Intereses ganados", ("INTERES", "RENDIMIENTO", "ABONO INTERESES"), "421005"),
    ("interes_cargo", "Intereses pagados", ("INTERES SOBREGIRO", "INTERESES SOBREGIRO", "INTERES MORA"), "530520"),
]


def _norm(v):
    from inventario.recetas import normalizar

    return normalizar(v).strip()


def _d(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(CENTAVO, ROUND_HALF_UP)
    t = str(v).strip().replace("$", "").replace(" ", "")
    negativo = t.startswith("(") and t.endswith(")") or t.endswith("-")
    t = t.strip("()-") if negativo else t
    if t.count(",") and t.count(".") and t.rfind(",") > t.rfind("."):
        t = t.replace(".", "").replace(",", ".")  # 1.234,56
    elif t.count(",") == 1 and t.count(".") == 0 and len(t.split(",")[1]) <= 2:
        t = t.replace(",", ".")  # 1234,56
    else:
        t = t.replace(",", "")
    try:
        n = Decimal(t).quantize(CENTAVO, ROUND_HALF_UP)
    except InvalidOperation:
        return None
    return -n if negativo else n


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y%m%d", "%d/%m/%y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


@dataclass
class Lectura:
    lineas: list = field(default_factory=list)  # [(fecha, descripcion, referencia, valor)]
    errores: list = field(default_factory=list)
    saldo_final: Decimal | None = None


TITULOS = {
    "fecha": ("FECHA", "FECHA MOVIMIENTO", "FECHA TRANSACCION", "FECHA OPERACION", "FECHA DE TRANSACCION"),
    "descripcion": ("DESCRIPCION", "CONCEPTO", "DETALLE", "TRANSACCION", "DESCRIPCION MOVIMIENTO", "MOVIMIENTO"),
    "referencia": ("REFERENCIA", "REFERENCIA 1", "DOCUMENTO", "NUMERO DOCUMENTO", "NRO DOCUMENTO", "OFICINA"),
    "valor": ("VALOR", "MONTO", "IMPORTE", "VALOR TRANSACCION"),
    "debito": ("DEBITO", "DEBITOS", "CARGO", "CARGOS", "RETIRO", "RETIROS", "SALIDAS", "VALOR DEBITO"),
    "credito": ("CREDITO", "CREDITOS", "ABONO", "ABONOS", "CONSIGNACION", "CONSIGNACIONES", "ENTRADAS", "DEPOSITOS", "VALOR CREDITO"),
    "saldo": ("SALDO", "SALDO FINAL", "SALDO DISPONIBLE", "NUEVO SALDO"),
}


def _filas(archivo, nombre):
    datos = archivo.read() if hasattr(archivo, "read") else open(archivo, "rb").read()
    if datos.startswith(b"PK"):
        import openpyxl

        wb = openpyxl.load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
        return [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    if datos.startswith(b"\xd0\xcf\x11\xe0"):
        raise ValueError("El extracto es un Excel 97-2003 (.xls): ábralo en Excel y guárdelo como .xlsx o .csv.")
    texto = None
    for cod in ("utf-8-sig", "latin-1"):
        try:
            texto = datos.decode(cod)
            break
        except UnicodeDecodeError:
            continue
    muestra = texto[:2000]
    sep = max((";", ",", "\t", "|"), key=muestra.count)
    return [f for f in csv.reader(io.StringIO(texto), delimiter=sep)]


def leer(archivo, nombre=""):
    r = Lectura()
    try:
        filas = _filas(archivo, nombre)
    except ValueError as e:
        r.errores.append(str(e))
        return r
    idx, inicio = None, 0
    for i, f in enumerate(filas[:40]):
        t = [_norm(c).replace(".", "") for c in f]
        cand = {}
        for clave, nombres in TITULOS.items():
            for j, x in enumerate(t):
                if x in nombres and j not in cand.values():
                    cand.setdefault(clave, j)
        if "fecha" in cand and ("valor" in cand or {"debito", "credito"} & cand.keys()):
            idx, inicio = cand, i + 1
            break
    if idx is None:
        return _sin_titulos(filas, r)
    ultimo_saldo = None
    for f in filas[inicio:]:
        f = list(f) + [None] * 10
        fecha = _fecha(f[idx["fecha"]])
        if fecha is None:
            continue
        if "valor" in idx:
            valor = _d(f[idx["valor"]])
        else:
            deb = _d(f[idx["debito"]]) if "debito" in idx else None
            cre = _d(f[idx["credito"]]) if "credito" in idx else None
            valor = (cre or CERO) - abs(deb or CERO)
        if not valor:
            continue
        desc = str(f[idx["descripcion"]] or "").strip() if "descripcion" in idx else ""
        ref = str(f[idx["referencia"]] or "").strip() if "referencia" in idx else ""
        r.lineas.append((fecha, " ".join(desc.split())[:300], ref[:80], valor))
        if "saldo" in idx and _d(f[idx["saldo"]]) is not None:
            ultimo_saldo = _d(f[idx["saldo"]])
    r.saldo_final = ultimo_saldo
    if not r.lineas:
        r.errores.append("No encontré movimientos con fecha y valor en el extracto.")
    return r


def _sin_titulos(filas, r):
    """CSV sin títulos (como el de Bancolombia): la fecha AAAAMMDD, el valor con signo y la descripción más larga."""
    for f in filas:
        celdas = [str(c).strip() for c in f]
        fecha = next((_fecha(c) for c in celdas if re.fullmatch(r"\d{8}|\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}", c)), None)
        numeros = [(_d(c), c) for c in celdas if re.fullmatch(r"-?[\d.,]+", c) and not re.fullmatch(r"\d{8}", c)]
        valores = [n for n, c in numeros if n not in (None, CERO) and ("." in c or "," in c or c.startswith("-"))]
        textos = [c for c in celdas if re.search(r"[A-Za-z]{3}", c)]
        if fecha and valores and textos:
            r.lineas.append((fecha, max(textos, key=len)[:300], "", valores[0]))
    if not r.lineas:
        r.errores.append("No reconozco el extracto: debe tener columnas de fecha, descripción y valor (o débitos y créditos).")
    return r


# --------------------------------------------------------------------------- cruce
def _inicio(extracto):
    """Desde cuándo se buscan partidas en libros: el primer extracto conciliado de la cuenta (lo anterior a la primera
    conciliación se da por conciliado). Así un cheque del mes pasado que el banco paga este mes sí aparece."""
    primero = ExtractoBancario.objects.filter(cuenta=extracto.cuenta).order_by("desde").values_list("desde", flat=True).first()
    return min(primero or extracto.desde, extracto.desde) - timedelta(days=DIAS)


def _sin_cruzar(extracto, hasta):
    return (Movimiento.objects.filter(cuenta=extracto.cuenta, comprobante__estado=Comprobante.Estado.CONTABILIZADO,
                                      comprobante__fecha__range=(_inicio(extracto), hasta), conciliacion__isnull=True)
            .select_related("comprobante"))


def cruzar(extracto):
    """Cruce automático de las líneas pendientes. Devuelve cuántas se cruzaron."""
    libres = list(_sin_cruzar(extracto, extracto.hasta + timedelta(days=DIAS)))
    usados, n = set(), 0
    for linea in extracto.lineas.filter(movimiento__isnull=True):
        # una partida que viene de meses anteriores (cheque en tránsito) se cruza aunque el banco la pague semanas después
        cands = [m for m in libres if m.id not in usados and (m.debito - m.credito) == linea.valor
                 and (abs((m.comprobante.fecha - linea.fecha).days) <= DIAS
                      or extracto.desde > m.comprobante.fecha <= linea.fecha)]
        if not cands:
            continue
        ref = _norm(linea.referencia)

        def puntaje(m):
            coincide = bool(ref) and (ref in _norm(m.documento) or ref in _norm(m.descripcion))
            return (not coincide, abs((m.comprobante.fecha - linea.fecha).days), m.id)

        m = min(cands, key=puntaje)
        usados.add(m.id)
        linea.movimiento, linea.automatica = m, True
        linea.save(update_fields=["movimiento", "automatica"])
        n += 1
    return n


def clasificar(descripcion, valor):
    n = _norm(descripcion)
    for clave, nombre, palabras, codigo in CLASES:
        if clave == "interes_abono" and valor < 0:
            continue
        if clave == "interes_cargo" and valor > 0:
            continue
        if clave == "iva" and not ("COMISION" in n or "CUOTA" in n or n.startswith("IVA")):
            continue
        if any(p in n for p in palabras):
            return clave, nombre, codigo
    return None


@transaction.atomic
def importar(empresa, cuenta, archivo, nombre, desde, hasta, saldo_final=None, usuario=None):
    if not cuenta.codigo.startswith(("1110", "1120")) or not cuenta.movimiento:
        raise S.ErrorContable("Elija la cuenta de bancos (1110 o 1120) que se concilia, de movimiento.")
    lec = leer(archivo, nombre)
    if lec.errores:
        raise S.ErrorContable(" ".join(lec.errores))
    lineas = [x for x in lec.lineas if desde <= x[0] <= hasta]
    fuera = len(lec.lineas) - len(lineas)
    if not lineas:
        raise S.ErrorContable(f"Ningún movimiento del extracto cae entre {desde} y {hasta}.")
    saldo = saldo_final if saldo_final is not None else lec.saldo_final
    if saldo is None:
        raise S.ErrorContable("El extracto no trae el saldo final: escríbalo tal como aparece en el extracto del banco.")
    if ExtractoBancario.objects.filter(cuenta=cuenta, desde=desde, hasta=hasta).exists():
        raise S.ErrorContable("Ya hay un extracto de esa cuenta para ese periodo. Bórrelo primero si quiere subirlo de nuevo.")
    ext = ExtractoBancario.objects.create(empresa=empresa, cuenta=cuenta, desde=desde, hasta=hasta, saldo_final=saldo,
                                          archivo=nombre[:200], creado_por=usuario)
    LineaExtracto.objects.bulk_create([LineaExtracto(extracto=ext, fecha=f, descripcion=d, referencia=r, valor=v)
                                       for f, d, r, v in lineas])
    cruzadas = cruzar(ext)
    from cobros.servicios import conciliar as conciliar_cobros

    mensualidades = conciliar_cobros(ext)  # extracto de Kaizen BG: identifica quién pagó la mensualidad
    return ext, {"lineas": len(lineas), "cruzadas": cruzadas, "fuera_del_periodo": fuera, "mensualidades_pagadas": mensualidades}


def saldo_libros(cuenta, hasta):
    r = Movimiento.objects.filter(cuenta=cuenta, comprobante__estado=Comprobante.Estado.CONTABILIZADO,
                                  comprobante__fecha__lte=hasta).aggregate(d=Sum("debito"), c=Sum("credito"))
    return (r["d"] or CERO) - (r["c"] or CERO)


def informe(extracto):
    """Saldo en libros + lo del banco que falta en libros − lo de libros que el banco no ha pagado = saldo del banco."""
    from .activos import cuenta_de_movimiento

    e = extracto
    lineas = list(e.lineas.select_related("movimiento__comprobante"))
    en_libros = list(_sin_cruzar(e, e.hasta))
    libros = saldo_libros(e.cuenta, e.hasta)
    pend_banco = [l for l in lineas if not l.movimiento_id]
    suma_banco = sum((l.valor for l in pend_banco), CERO)
    suma_libros = sum(((m.debito - m.credito) for m in en_libros), CERO)
    calculado = libros + suma_banco - suma_libros
    sugeridas = []
    for l in pend_banco:
        c = clasificar(l.descripcion, l.valor)
        cuenta = cuenta_de_movimiento(e.empresa, c[2]) if c else None
        sugeridas.append({"id": l.id, "fecha": l.fecha, "descripcion": l.descripcion, "referencia": l.referencia, "valor": l.valor,
                          "clase": c[1] if c else "", "cuenta": {"id": cuenta.id, "codigo": cuenta.codigo, "nombre": cuenta.nombre}
                          if cuenta else None})
    return {
        "id": e.id, "cuenta": f"{e.cuenta.codigo} {e.cuenta.nombre}", "cuenta_id": e.cuenta_id, "desde": e.desde, "hasta": e.hasta,
        "estado": e.estado, "estado_nombre": e.get_estado_display(), "archivo": e.archivo,
        "saldo_banco": e.saldo_final, "saldo_libros": libros,
        "pendientes_banco": sugeridas, "suma_pendientes_banco": suma_banco,
        "pendientes_libros": [{"id": m.id, "fecha": m.comprobante.fecha, "comprobante": f"{m.comprobante.clase}-{m.comprobante.numero}",
                               "descripcion": m.descripcion or m.comprobante.descripcion, "documento": m.documento,
                               "valor": m.debito - m.credito} for m in en_libros],
        "suma_pendientes_libros": suma_libros,
        "conciliadas": [{"id": l.id, "fecha": l.fecha, "descripcion": l.descripcion, "valor": l.valor, "automatica": l.automatica,
                         "comprobante": f"{l.movimiento.comprobante.clase}-{l.movimiento.comprobante.numero}"} for l in lineas if l.movimiento_id],
        "saldo_calculado": calculado, "diferencia": e.saldo_final - calculado,
    }


@transaction.atomic
def registrar_notas(extracto, partidas, usuario=None):
    """
    Registra en libros lo que el banco cobró o abonó: un comprobante NBA con la cuenta de bancos y la contrapartida
    de cada línea. `partidas` = [{"linea": id, "cuenta": id}]. Las líneas quedan conciliadas con su movimiento.
    """
    from empresas.models import CuentaPUC

    if extracto.estado == ExtractoBancario.Estado.CERRADO:
        raise S.ErrorContable("El extracto ya está conciliado y cerrado.")
    lineas, contra = [], []
    for p in partidas:
        l = extracto.lineas.filter(pk=p.get("linea"), movimiento__isnull=True).first()
        c = CuentaPUC.objects.filter(empresa=extracto.empresa, pk=p.get("cuenta"), movimiento=True, activa=True).first()
        if l is None or c is None:
            raise S.ErrorContable("Cada partida necesita una línea pendiente del extracto y una cuenta de movimiento activa.")
        if c.id == extracto.cuenta_id:
            raise S.ErrorContable("La contrapartida no puede ser la misma cuenta del banco.")
        lineas.append(l)
        contra.append(c)
    if not lineas:
        raise S.ErrorContable("Elija las partidas del banco que va a registrar.")
    movs, desc = [], f"Notas bancarias {extracto.cuenta.codigo} {extracto.desde:%m/%Y}"
    for l, c in zip(lineas, contra):
        v = abs(l.valor)
        texto = f"{l.descripcion or 'Movimiento del banco'} ({l.fecha:%d/%m})"
        if l.valor > 0:
            movs += [S.Linea(cuenta=extracto.cuenta, debito=v, descripcion=texto, documento=l.referencia),
                     S.Linea(cuenta=c, credito=v, descripcion=texto)]
        else:
            movs += [S.Linea(cuenta=c, debito=v, descripcion=texto),
                     S.Linea(cuenta=extracto.cuenta, credito=v, descripcion=texto, documento=l.referencia)]
    comp = S.contabilizar(extracto.empresa, max(l.fecha for l in lineas), Clase.BANCOS, movs, desc, usuario=usuario)
    bancos = list(comp.movimientos.filter(cuenta=extracto.cuenta).order_by("orden"))
    for l, m in zip(lineas, bancos):
        l.movimiento, l.automatica = m, False
        l.save(update_fields=["movimiento", "automatica"])
    return comp


def cruzar_manual(extracto, linea_id, movimiento_id):
    if extracto.estado == ExtractoBancario.Estado.CERRADO:
        raise S.ErrorContable("El extracto ya está cerrado.")
    l = extracto.lineas.filter(pk=linea_id).first()
    if l is None:
        raise S.ErrorContable("Línea no encontrada.")
    if movimiento_id in (None, ""):
        l.movimiento, l.automatica = None, False
        l.save(update_fields=["movimiento", "automatica"])
        return l
    m = Movimiento.objects.filter(pk=movimiento_id, cuenta=extracto.cuenta, comprobante__estado=Comprobante.Estado.CONTABILIZADO).first()
    if m is None:
        raise S.ErrorContable("El movimiento no es de esta cuenta de bancos.")
    if LineaExtracto.objects.filter(movimiento=m).exclude(pk=l.pk).exists():
        raise S.ErrorContable("Ese movimiento ya está cruzado con otra línea del banco.")
    if (m.debito - m.credito) != l.valor:
        raise S.ErrorContable(f"Los valores no coinciden: banco {l.valor}, libros {m.debito - m.credito}.")
    l.movimiento, l.automatica = m, False
    l.save(update_fields=["movimiento", "automatica"])
    return l


def cerrar(extracto):
    inf = informe(extracto)
    if inf["diferencia"] != 0:
        raise S.ErrorContable(f"No cuadra: queda una diferencia de {inf['diferencia']} sin explicar.")
    extracto.estado, extracto.cerrado = ExtractoBancario.Estado.CERRADO, timezone.now()
    extracto.save(update_fields=["estado", "cerrado"])
    return inf
