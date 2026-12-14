"""
Migración de World Office con el «Libro Auxiliar» (PDF que imprime WO), comprobante por comprobante.

A diferencia de la migración con el balance de prueba (solo saldos al corte), aquí se recrean los comprobantes
originales de WO con su fecha, cuenta, tercero, nota y valores. Así Kaizen tiene la información mes a mes desde el
primer día y cada comprobante se puede cruzar con World Office por su documento original (FV VA-4, RC ENE25-8…).

El PDF trae, por cuenta auxiliar:
    135505 ANTICIPO DE IMPUESTOS DE RENTA Y COMPLEMENTARIOS
    31/12/2024 SALDO INICIAL 385.883.000,00 0,00 385.883.000,00
     DIRECCION DE IMPUESTOS Y A 01/01/2025 CAUSAC RENTA 2024 (VS) NC 9 0,00 345.249.000,00 40.634.000,00
    Total para 135505 ANTICIPO … 877.385.000,00 385.883.000,00 491.502.000,00
y al final «Total Movimientos Débito y Crédito». Con los totales se comprueba que la lectura esté completa.

- Saldos iniciales: la línea SALDO INICIAL de cada cuenta va a un comprobante de saldos iniciales al día anterior
  al inicio del libro. Ese saldo viene sin tercero; si se adjunta el balance de prueba por tercero a esa fecha,
  el saldo inicial se toma de él por tercero (debe sumar lo mismo por cuenta).
- Movimientos: se agrupan por documento WO y fecha. Cada grupo debe cuadrar, por eso el libro debe traer TODAS las
  cuentas; un libro de unas pocas cuentas sirve para la vista previa pero no se registra.
- Terceros: WO imprime el nombre (a veces cortado) sin NIT; se buscan en el listado de terceros de WO y en el
  catálogo de Kaizen, igual que en la migración con el balance.
Primero vista previa; nada se registra hasta confirmar.
"""
import re
from collections import OrderedDict, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from decimal import Decimal

from django.db import transaction

from empresas.models import CuentaPUC
from terceros.models import Tercero

from .migracion_wo import _buscar, _lineas_pdf, _num, leer_balance, leer_terceros, normalizar
from .models import Clase, Comprobante
from .servicios import ErrorContable, Linea, contabilizar_lote

CERO = Decimal("0")
_N = r"-?\d{1,3}(?:\.\d{3})*,\d{2}"
_FECHA = r"\d{2}/\d{2}/\d{4}"
_ENCABEZADO = re.compile(rf"Libro Auxiliar entre el ({_FECHA}) y el ({_FECHA})", re.I)
_NIT = re.compile(r"^NIT\s+(\d+)(?:-(\d))?\s*$")
_SALDO_INICIAL = re.compile(rf"^(?P<fecha>{_FECHA})\s+SALDO INICIAL\s+(?P<d>{_N})\s+(?P<c>{_N})\s+(?P<s>{_N})$", re.I)
_MOV = re.compile(rf"^(?P<tercero>.*?)\s*(?P<fecha>{_FECHA})\s+(?P<resto>.*?)\s+(?P<d>{_N})\s+(?P<c>{_N})\s+(?P<s>{_N})$")
_TOTAL = re.compile(rf"^#?Total para\s+(?P<cuenta>\d+)\b.*?\s(?P<d>{_N})\s+(?P<c>{_N})\s+(?P<s>{_N})$", re.I)
_GRAN_TOTAL = re.compile(rf"Total Movimientos D[ée]bito y Cr[ée]dito\s+(?P<d>{_N})\s+(?P<c>{_N})", re.I)
_CUENTA = re.compile(r"^(?P<codigo>\d{4,10})\s+(?P<nombre>\D.*)$")
_IGNORAR = re.compile(r"^(Tercero Fecha Nota|Fecha y Hora de Impresi)", re.I)
# «NOTA (VS) FV VA 4»: la marca entre paréntesis separa la nota del documento
_DOC = re.compile(r"^(?P<nota>.*?)\s*[(\[](?P<marca>[^()\[\]]{1,6})[)\]]\s+(?P<doc>\S+(?:\s+\S+)*?)\s+(?P<num>\d+)$")
CLASE_WO = {"FV": Clase.FACTURACION, "RC": Clase.RECIBO, "CE": Clase.EGRESO, "FC": Clase.COMPRA, "FCO": Clase.COMPRA}


@dataclass
class Movimiento:
    cuenta: str
    tercero: str
    fecha: object
    nota: str
    documento: str  # «FV VA», «rc ENE25», «NC»
    numero: str
    debito: Decimal
    credito: Decimal


@dataclass
class Auxiliar:
    empresa: str = ""
    nit: str = ""
    desde: object = None
    hasta: object = None
    cuentas: dict = field(default_factory=OrderedDict)
    iniciales: dict = field(default_factory=dict)  # cuenta → (débito, crédito)
    movimientos: list = field(default_factory=list)
    totales: dict = field(default_factory=dict)  # cuenta → (débitos, créditos) del PDF
    total_debitos: Decimal = None
    total_creditos: Decimal = None
    no_leidas: list = field(default_factory=list)


def _lineas(contenido):
    """Texto del PDF línea por línea. pdfium (viene con pdfplumber) es unas 15 veces más rápido en libros de cientos de páginas."""
    try:
        import pypdfium2

        doc = pypdfium2.PdfDocument(contenido)
        salida = []
        for i in range(len(doc)):
            salida += doc[i].get_textpage().get_text_range().splitlines()
        return [l.strip() if l.lstrip().startswith("#") else " ".join(l.replace("#", " ").split()) for l in salida]
    except Exception:  # noqa: BLE001 — si pdfium no está o no abre el archivo, el lector de siempre
        return _lineas_pdf(contenido)


def _f(texto):
    return datetime.strptime(texto, "%d/%m/%Y").date()


def leer_auxiliar(contenido):
    a, cuenta, anterior = Auxiliar(), None, ""
    for l in _lineas(contenido):
        l = l.lstrip("#").strip()
        if not l or _IGNORAR.match(l):
            continue
        m = _ENCABEZADO.search(l)
        if m:
            a.desde, a.hasta = _f(m.group(1)), _f(m.group(2))
            anterior = ""
            continue
        m = _NIT.match(l)
        if m:
            a.nit = m.group(1)
            if anterior and not a.empresa:  # la razón social va justo antes del NIT
                a.empresa = anterior
                if a.no_leidas and a.no_leidas[-1] == anterior:
                    a.no_leidas.pop()
            continue
        anterior = l
        if a.empresa and l == a.empresa:
            continue
        m = _GRAN_TOTAL.search(l)
        if m:
            a.total_debitos, a.total_creditos = _num(m.group("d")), _num(m.group("c"))
            continue
        m = _TOTAL.match(l)
        if m:
            a.totales[m.group("cuenta")] = (_num(m.group("d")), _num(m.group("c")))
            continue
        m = _SALDO_INICIAL.match(l)
        if m and cuenta:
            d, c = _num(m.group("d")), _num(m.group("c"))
            prev = a.iniciales.get(cuenta, (CERO, CERO))
            a.iniciales[cuenta] = (prev[0] + d, prev[1] + c)
            continue
        m = _MOV.match(l)
        if m and cuenta:
            doc = _DOC.match(m.group("resto"))
            if doc:
                nota, documento, numero = doc.group("nota"), " ".join(doc.group("doc").split()), doc.group("num")
            else:  # sin marca: las dos últimas palabras son el documento y su número
                partes = m.group("resto").rsplit(" ", 2)
                nota, documento, numero = (partes[0], partes[1], partes[2]) if len(partes) == 3 else (m.group("resto"), "", "")
            a.movimientos.append(Movimiento(cuenta, " ".join(m.group("tercero").split()), _f(m.group("fecha")), nota.strip(),
                                            documento, numero, _num(m.group("d")), _num(m.group("c"))))
            continue
        m = _CUENTA.match(l)
        if m:
            cuenta = m.group("codigo")
            a.cuentas[cuenta] = " ".join(m.group("nombre").split())
            continue
        a.no_leidas.append(l)
    return a


def _clase(grupo, nota):
    """El cierre de WO que cancela ingresos y gastos va como cierre del ejercicio (los estados de resultados lo excluyen)."""
    if "CIERRE" in normalizar(nota):
        return Clase.CIERRE if any(m.cuenta[:1] in "4567" for m in grupo) else Clase.MANUAL
    documento = grupo[0].documento
    return CLASE_WO.get(documento.split()[0].upper() if documento else "", Clase.MANUAL)


def _clave_doc(documento, numero):
    return f"{documento.upper()}-{numero}" if numero else documento.upper()


def migrar_auxiliar(empresa, archivo_terceros, contenido_auxiliar, contenido_balance=None, *, registrar=False, usuario=None):
    """Vista previa (registrar=False) o registro del saldo inicial y de cada comprobante original de WO."""
    a = leer_auxiliar(contenido_auxiliar)
    errores, avisos = [], []
    if not a.desde or not a.cuentas:
        raise ErrorContable("No se reconoce el PDF. Debe ser el «Libro Auxiliar» que imprime World Office.")
    if a.nit and a.nit != empresa.nit:
        errores.append(f"El libro auxiliar es del NIT {a.nit} y la empresa activa es {empresa.nit}.")

    # 1. La lectura debe cuadrar con los totales que imprime WO
    sumas = defaultdict(lambda: [CERO, CERO])
    for c, (d, cr) in a.iniciales.items():
        sumas[c][0] += d
        sumas[c][1] += cr
    for m in a.movimientos:
        sumas[m.cuenta][0] += m.debito
        sumas[m.cuenta][1] += m.credito
    for c, (d, cr) in a.totales.items():
        if (sumas[c][0], sumas[c][1]) != (d, cr):
            errores.append(f"La cuenta {c} no cuadra con el total del PDF (débitos {sumas[c][0]:,.2f} vs {d:,.2f}, "
                           f"créditos {sumas[c][1]:,.2f} vs {cr:,.2f}).")
    if a.total_debitos is not None:  # el total general de WO no incluye los saldos iniciales
        td, tc = sum((m.debito for m in a.movimientos), CERO), sum((m.credito for m in a.movimientos), CERO)
        if (td, tc) != (a.total_debitos, a.total_creditos):
            errores.append(f"La lectura no cuadra con el total del PDF: débitos {td:,.2f} vs {a.total_debitos:,.2f}, "
                           f"créditos {tc:,.2f} vs {a.total_creditos:,.2f}. Revise que el PDF esté completo.")
    if a.no_leidas:
        avisos.append(f"{len(a.no_leidas)} líneas del PDF no se pudieron leer; la primera: «{a.no_leidas[0][:120]}».")

    # 2. Terceros por nombre (WO no imprime el NIT en el auxiliar)
    terceros = leer_terceros(archivo_terceros) if archivo_terceros else []
    por_nombre = {}
    for t in terceros:
        por_nombre.setdefault(normalizar(t["nombre"]), t)
    for t in Tercero.objects.all().only("nit", "nombre"):
        por_nombre.setdefault(normalizar(t.nombre), {"nit": t.nit, "nombre": t.nombre})
    nit_de, sin_tercero = {}, defaultdict(int)
    for m in a.movimientos:
        if m.tercero and m.tercero not in nit_de:
            t = _buscar(por_nombre, m.tercero)
            nit_de[m.tercero] = t["nit"] if t else None
        if m.tercero and not nit_de[m.tercero]:
            sin_tercero[m.tercero] += 1
    for nombre, n in sorted(sin_tercero.items(), key=lambda x: -x[1])[:30]:
        avisos.append(f"«{nombre}» ({n} movimientos) no está en el listado de terceros: esas líneas quedarían sin tercero.")
    if len(sin_tercero) > 30:
        avisos.append(f"… y {len(sin_tercero) - 30} terceros más sin identificar. Adjunte el listado de terceros de WO.")

    # 3. Saldo inicial al día anterior al inicio del libro
    fecha_inicial = a.desde - timedelta(days=1)
    iniciales = []  # (cuenta, nit, nombre, débito, crédito)
    if contenido_balance:
        b = leer_balance(contenido_balance)
        por_cuenta = defaultdict(lambda: CERO)
        for s in b.saldos:
            if not s.final:
                continue
            t = _buscar(por_nombre, s.tercero) if s.tercero else None
            if s.tercero and t is None:
                errores.append(f"Balance inicial: «{s.tercero}» no está en el listado de terceros.")
            d, cr = (s.final, CERO) if s.final > 0 else (CERO, -s.final)
            iniciales.append((s.cuenta, t["nit"] if t else None, s.tercero, d, cr))
            por_cuenta[s.cuenta] += s.final
        for c, (d, cr) in a.iniciales.items():
            if por_cuenta.get(c, CERO) != d - cr:
                errores.append(f"El balance por tercero no coincide con el saldo inicial del auxiliar en la cuenta {c} "
                               f"({por_cuenta.get(c, CERO):,.2f} vs {d - cr:,.2f}).")
    else:
        iniciales = [(c, None, "", d, cr) for c, (d, cr) in a.iniciales.items() if d != cr]
        if iniciales:
            avisos.append("El saldo inicial va por cuenta, sin tercero. Para tener la cartera y los proveedores por tercero, "
                          f"adjunte también el balance de prueba por tercero al {fecha_inicial:%d/%m/%Y}.")
    dif_inicial = sum((l[3] - l[4] for l in iniciales), CERO)
    if dif_inicial:
        errores.append(f"El saldo inicial no cuadra por {dif_inicial:,.2f}: el libro auxiliar debe traer todas las cuentas.")

    # 4. Comprobantes originales: por documento WO y fecha
    grupos = OrderedDict()
    for m in sorted(a.movimientos, key=lambda x: x.fecha):
        grupos.setdefault((_clave_doc(m.documento, m.numero), m.fecha), []).append(m)
    descuadrados = [(k, sum((x.debito - x.credito for x in g), CERO)) for k, g in grupos.items()
                    if sum((x.debito - x.credito for x in g), CERO)]
    if descuadrados:
        ejemplos = ", ".join(f"{k[0]} del {k[1]:%d/%m/%Y} ({v:,.2f})" for k, v in descuadrados[:5])
        errores.append(f"{len(descuadrados)} de {len(grupos)} comprobantes no cuadran ({ejemplos}). El libro auxiliar debe "
                       "traer todas las cuentas del periodo.")
    hijas = _con_auxiliares(set(CuentaPUC.objects.filter(empresa=empresa).values_list("codigo", flat=True)), a.cuentas)
    if hijas:
        avisos.append("Estas cuentas de WO tienen auxiliares en Kaizen y no aceptan movimiento directo; sus movimientos van a "
                      "una auxiliar «… (World Office)» terminada en 99: " + ", ".join(sorted(hijas)) + ".")
    previa = Comprobante.objects.filter(empresa=empresa, origen__startswith="migracion.wo:",
                                        estado=Comprobante.Estado.CONTABILIZADO).first()
    if previa:
        errores.append(f"Ya hay saldos migrados de World Office ({previa.clase}-{previa.numero} del {previa.fecha:%d/%m/%Y}). "
                       "Anúlelos en Comprobantes antes de volver a migrar, para no duplicar.")

    por_mes = defaultdict(lambda: {"comprobantes": 0, "debitos": CERO})
    for (doc, f), g in grupos.items():
        x = por_mes[f"{f:%Y-%m}"]
        x["comprobantes"] += 1
        x["debitos"] += sum((m.debito for m in g), CERO)
    por_tipo = defaultdict(int)
    for (doc, f), g in grupos.items():
        por_tipo[g[0].documento.split()[0].upper() if g[0].documento else "SIN DOCUMENTO"] += 1
    resumen = {
        "empresa": a.empresa, "nit": a.nit, "periodo": f"{a.desde:%d/%m/%Y} a {a.hasta:%d/%m/%Y}",
        "cuentas": len(a.cuentas), "movimientos": len(a.movimientos), "comprobantes": len(grupos),
        "saldo_inicial_al": fecha_inicial, "lineas_saldo_inicial": len(iniciales),
        "terceros_sin_identificar": len(sin_tercero), "por_mes": [{"mes": k, **v} for k, v in sorted(por_mes.items())],
        "por_tipo": dict(sorted(por_tipo.items())), "errores": errores, "avisos": avisos, "registrado": None,
    }
    if not registrar:
        return resumen
    if errores:
        raise ErrorContable("No se registró nada. " + " ".join(errores[:6]))

    with transaction.atomic():
        _crear_terceros(terceros)
        cuentas = _crear_cuentas(empresa, a.cuentas)
        nits = {t.nit: t for t in Tercero.objects.filter(nit__in={n for n in nit_de.values() if n} | {l[1] for l in iniciales if l[1]})}
        lote = []
        if iniciales:
            lote.append((fecha_inicial, Clase.SALDOS_INICIALES,
                         [Linea(cuenta=cuentas[c], debito=d, credito=cr, tercero=nits.get(nit),
                                descripcion=f"Saldo WO{(' · ' + nombre) if nombre else ''}"[:200],
                                documento="SALDO INICIAL" if nit else "", vence=fecha_inicial if nit else None)
                          for c, nit, nombre, d, cr in iniciales],
                         f"Saldos iniciales desde World Office al {fecha_inicial:%d/%m/%Y}", f"migracion.wo:aux:ini:{fecha_inicial:%Y%m%d}"))
        for (doc, f), g in grupos.items():
            if not any(m.debito or m.credito for m in g):
                continue  # WO imprime documentos en cero (anulados): no hay nada que registrar
            nota = next((m.nota for m in g if m.nota), "")
            lote.append((f, _clase(g, nota),
                         [Linea(cuenta=cuentas[m.cuenta], debito=m.debito, credito=m.credito,
                                tercero=nits.get(nit_de.get(m.tercero)), descripcion=(m.nota or nota)[:200], documento=doc[:40])
                          for m in g],
                         f"WO {doc} · {nota}"[:300], f"migracion.wo:aux:{doc}:{f:%Y%m%d}"[:60]))
        creados = len(contabilizar_lote(empresa, lote, usuario=usuario))
    resumen["registrado"] = {"comprobantes": creados}
    return resumen


def _crear_terceros(terceros):
    existentes = {t.nit: t for t in Tercero.objects.filter(nit__in=[t["nit"] for t in terceros])}
    for t in terceros:
        if t["nit"] in existentes:
            continue
        Tercero.objects.create(nit=t["nit"], nombre=t["nombre"][:250], dv=t["dv"], direccion=t["direccion"][:200],
                               telefono=t["telefono"][:50], municipio=t["municipio"],
                               tipo_persona="1" if t["tipo_documento"] == "NIT" else "2")


def _con_auxiliares(codigos_kaizen, codigos_wo):
    """Cuentas de WO que en Kaizen ya tienen auxiliares (p. ej. 251010 dividida por fondo): no aceptan movimiento directo."""
    return {c for c in codigos_wo if c in codigos_kaizen
            and any(k != c and k.startswith(c) and not k.startswith(f"{c}99") for k in codigos_kaizen)}


def _crear_cuentas(empresa, auxiliares):
    """
    Crea las auxiliares del libro y, si faltan, sus cuentas mayores (con el nombre del PUC base).
    Devuelve {código de WO: cuenta de Kaizen donde se registra}; las que Kaizen ya divide van a «código + 99».
    """
    from empresas.models import CuentaPUCBase
    from empresas.puc import ajustar_movimiento

    existentes = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
    divididas = _con_auxiliares(set(existentes), auxiliares)
    base = dict(CuentaPUCBase.objects.values_list("codigo", "nombre"))
    destino = {}
    for codigo, nombre in auxiliares.items():
        for p in [codigo[:n] for n in (1, 2, 4, 6, 8) if n < len(codigo)]:
            if p not in existentes:
                existentes[p] = CuentaPUC.objects.create(empresa=empresa, codigo=p, nombre=(base.get(p) or f"Cuenta {p}")[:200],
                                                         movimiento=False)
        final = f"{codigo}99" if codigo in divididas else codigo
        c = existentes.get(final)
        if c is None:
            texto = f"{nombre} (World Office)" if codigo in divididas else nombre
            existentes[final] = CuentaPUC.objects.create(empresa=empresa, codigo=final, nombre=texto[:200], movimiento=True)
        elif not c.activa:
            c.activa = True
            c.save(update_fields=["activa"])
        destino[codigo] = final
    ajustar_movimiento(empresa)
    todas = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
    return {wo: todas[k] for wo, k in destino.items()}
