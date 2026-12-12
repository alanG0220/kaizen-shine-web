"""
Ventas de clientes que facturan en otro POS: se suben los reportes diarios y se contabiliza un comprobante POS por día.

Formatos que se reconocen solos (por su contenido, no por el nombre del archivo):
- Gama: «Reporte Ventas por Punto» (Fecha, Punto, Venta Bruta, Descuento, Venta Neta, Impuesto, Total, Propina,
  Servicio Domicilio, Total Facturado). No trae formas de pago.
- SoftRestaurant (Sufres): «Reporte de ventas por día sin impuestos» (ventas por grupo, cortesías, descuentos,
  VENTABRUTA, IVA, TOTAL, PROPINA). No trae formas de pago.
- SIIGO POS: «Reporte de ventas» de una caja (una fila por factura con efectivo, tarjetas, pagos en línea, otros, crédito
  y devoluciones). No separa el impuesto: el impoconsumo del 8 % de los restaurantes se saca del total (precio con
  impuesto incluido).
- Intuipos: «Reporte matriz de caja x día» (días en columnas; base, descuentos, impuestos, propina y el detalle por
  forma de pago).

Asiento de cada día:
  Débito  formas de pago (cada una a su cuenta: caja, 1305 tarjetas/Rappi/DiDi, bancos) — o, si el reporte no las trae,
          la cuenta «por identificar» que el contador reclasifica después
  Débito  descuentos (solo si se configuró la cuenta; si no, los ingresos van netos)
  Crédito ingresos (base sin impuesto) · impoconsumo/IVA · propinas (cuenta 28) · recargo de domicilio
Cada día lleva el origen «ext.<sistema>:<punto>:<fecha>»: subir el mismo reporte dos veces no duplica nada.
"""
import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction

from empresas.models import CuentaPUC
from terceros.models import Tercero

from . import servicios as S
from .models import Clase, Comprobante, VentasExternas

CERO = Decimal("0")
CENTAVO = Decimal("0.01")


def _norm(v):
    from inventario.recetas import normalizar

    return normalizar(v).strip()


def _d(v):
    if v in (None, ""):
        return CERO
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v)).quantize(CENTAVO, ROUND_HALF_UP)
    t = str(v).replace("$", "").replace(" ", "").strip()
    if t.count(",") == 1 and t.count(".") >= 1 and t.rfind(",") > t.rfind("."):
        t = t.replace(".", "").replace(",", ".")  # 1.234,56
    else:
        t = t.replace(",", "")
    try:
        return Decimal(t).quantize(CENTAVO, ROUND_HALF_UP)
    except InvalidOperation:
        return CERO


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = str(v or "").strip()
    try:
        if t.isdigit() and len(t) == 8:
            return date(int(t[:4]), int(t[4:6]), int(t[6:]))
        return date.fromisoformat(t[:10])
    except ValueError:
        return None


@dataclass
class Dia:
    fecha: date
    neta: Decimal  # base sin impuesto, después de descuentos
    impuesto: Decimal
    propina: Decimal = CERO
    domicilio: Decimal = CERO
    descuentos: Decimal = CERO
    pagos: dict | None = None  # {forma: valor}; None cuando el reporte no las trae
    avisos: list = field(default_factory=list)

    @property
    def total(self):
        return self.neta + self.impuesto

    @property
    def facturado(self):
        return self.total + self.propina + self.domicilio


@dataclass
class Reporte:
    sistema: str
    punto: str = ""
    nit: str = ""
    razon_social: str = ""
    dias: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    impuesto_incluido: bool = False  # el reporte trae totales con impuesto, sin separarlo


# --------------------------------------------------------------------------- lectura
class FormatoNoSoportado(Exception):
    pass


def _filas(archivo):
    """Lee la primera hoja. Varios POS exportan un .xlsx con extensión .xls: se mira el contenido, no el nombre."""
    import io

    import openpyxl

    datos = archivo.read() if hasattr(archivo, "read") else open(archivo, "rb").read()
    if not datos.startswith(b"PK"):
        raise FormatoNoSoportado("El archivo es un Excel 97-2003 (.xls): ábralo en Excel y guárdelo como .xlsx.")
    wb = openpyxl.load_workbook(io.BytesIO(datos), read_only=True, data_only=True)
    return [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]


def leer(archivo):
    filas = _filas(archivo)
    texto = " ".join(_norm(c) for f in filas[:20] for c in f if c not in (None, ""))
    if "NRO. DE COMPROBANTE" in texto and "EFECTIVO" in texto and "TARJETAS" in texto:
        return _siigo_pos(filas)
    if "MATRIZ DE CAJA" in texto:
        return _intuipos(filas)
    if "VENTA NETA" in texto and "TOTAL FACTURADO" in texto:
        return _gama(filas)
    if "VENTABRUTA" in texto:
        return _soft(filas)
    r = Reporte(sistema="")
    r.errores.append("No reconozco el reporte. Se reciben, en Excel (.xlsx), los reportes de ventas por punto, de ventas por "
                     "día sin impuestos, la matriz de caja por día o el reporte de ventas por caja de SIIGO POS.")
    return r


def _solo_nit(t):
    dig = "".join(ch for ch in str(t).split("-")[0] if ch.isdigit())
    return dig[:9] if len(dig) == 10 else dig  # «9019476351» = NIT + DV pegado


def _gama(filas):
    r = Reporte(sistema=VentasExternas.Sistema.GAMA)
    idx = None
    for i, f in enumerate(filas):
        t = [_norm(c) for c in f]
        if t and t[0] == "RAZON SOCIAL":
            r.razon_social = str(f[1] or "")
        if t and t[0] == "NIT":
            r.nit = _solo_nit(f[1])
        if "FECHA" in t and "VENTA NETA" in t:
            idx = {n: j for j, n in enumerate(t)}
            inicio = i + 1
            break
    if idx is None:
        r.errores.append("No encontré la fila de títulos (Fecha, Punto, Venta Neta…).")
        return r
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        fecha = _fecha(f[idx["FECHA"]])
        if fecha is None:
            continue
        g = lambda k: _d(f[idx[k]]) if k in idx else CERO  # noqa: E731
        r.punto = r.punto or str(f[idx.get("PUNTO", 1)] or "")
        dia = Dia(fecha=fecha, neta=g("VENTA NETA"), impuesto=g("IMPUESTO"), propina=g("PROPINA"),
                  domicilio=g("SERVICIO DOMICILIO"), descuentos=g("DESCUENTO"))
        if g("TOTAL") and dia.total != g("TOTAL"):
            r.errores.append(f"Fila {n} ({fecha}): venta neta + impuesto = {dia.total} y el reporte dice {g('TOTAL')}.")
        if g("TOTAL FACTURADO") and dia.facturado != g("TOTAL FACTURADO"):
            r.errores.append(f"Fila {n} ({fecha}): el total facturado no cuadra con total + propina + domicilio.")
        r.dias.append(dia)
    return r


def _soft(filas):
    r = Reporte(sistema=VentasExternas.Sistema.SOFT)
    r.punto = str((filas[1] or [""])[0] or "") if len(filas) > 1 else ""
    for f in filas[:6]:
        celda = str(f[0] or "")
        if "RFC:" in celda.upper():
            izquierda, _, derecha = celda.partition("RFC:")
            r.razon_social, r.nit = izquierda.strip(), _solo_nit(derecha)
    idx = None
    for i, f in enumerate(filas):
        t = [_norm(c).replace(" ", "") for c in f]
        if "VENTABRUTA" in t and "FECHA" in t:
            idx, inicio = {n: j for j, n in enumerate(t)}, i + 1
            break
    if idx is None:
        r.errores.append("No encontré la fila de títulos (FECHA, VENTABRUTA, IVA, TOTAL, PROPINA).")
        return r
    grupos = [k for k in idx if k not in ("FECHA", "CORTESIAS", "DESCUENTOS", "VENTABRUTA", "IVA", "TOTAL", "PROPINA")
              and not k.startswith(("NUMERO", "CUENTAS", "PROMEDIO")) and k]
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        fecha = _fecha(f[idx["FECHA"]])
        if fecha is None:
            continue
        g = lambda k: _d(f[idx[k]]) if k in idx else CERO  # noqa: E731
        total, impuesto = g("TOTAL"), g("IVA")
        dia = Dia(fecha=fecha, neta=total - impuesto, impuesto=impuesto, propina=g("PROPINA"), descuentos=g("DESCUENTOS"))
        if abs(dia.neta - g("VENTABRUTA")) > 1:
            r.errores.append(f"Fila {n} ({fecha}): VENTABRUTA + IVA no da el TOTAL.")
        por_grupos = sum((g(k) for k in grupos), CERO) - g("CORTESIAS") - g("DESCUENTOS")
        if abs(por_grupos - g("VENTABRUTA")) > 1:
            dia.avisos.append(f"La suma de los grupos ({por_grupos}) difiere de VENTABRUTA en {g('VENTABRUTA') - por_grupos}; "
                              "se contabiliza VENTABRUTA.")
        if g("CORTESIAS"):
            dia.avisos.append(f"Cortesías por {g('CORTESIAS')} a precio de venta: no son ingreso; su costo va por inventario.")
        r.dias.append(dia)
    return r


PAGOS_SIIGO = ("EFECTIVO", "TARJETAS", "PAGOS EN LINEA", "OTROS", "CREDITO")


def _fecha_hora(v):
    if isinstance(v, (datetime, date)):
        return _fecha(v)
    t = str(v or "").strip().split(" ")[0]
    try:
        return datetime.strptime(t, "%d/%m/%Y").date()
    except ValueError:
        return _fecha(t)


def _siigo_pos(filas):
    r = Reporte(sistema=VentasExternas.Sistema.SIIGO, impuesto_incluido=True)
    idx = None
    for i, f in enumerate(filas[:15]):
        t = [_norm(c) for c in f]
        if t and t[0].startswith("CAJA:"):
            r.punto = str(f[0]).split(":", 1)[1].strip()
        if "NRO. DE COMPROBANTE" in t:
            idx, inicio = {n: j for j, n in enumerate(t)}, i + 1
            break
    for f in filas[1:6]:
        c = str(f[0] or "").strip() if f else ""
        if c.replace("-", "").isdigit() and not r.nit:
            r.nit = _solo_nit(c)
        elif c and not r.razon_social and c.upper() != "REPORTE DE VENTAS" and not c[:1].isdigit():
            r.razon_social = c
    if idx is None:
        r.errores.append("No encontré la fila de títulos (Turno, Fecha y hora, Nro. de comprobante…).")
        return r
    por_dia, total_general, anuladas = {}, None, 0
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        f = list(f) + [None] * (len(idx) - len(f))
        primera = _norm(f[0])
        if primera == "TOTAL GENERAL":
            total_general = _d(f[idx["TOTAL"]])
            continue
        fecha = _fecha_hora(f[idx["FECHA Y HORA"]]) if "FECHA Y HORA" in idx else None
        if fecha is None:
            continue
        estado = _norm(f[idx["ESTADO"]]) if "ESTADO" in idx else ""
        if estado.startswith("ANUL"):
            anuladas += 1
            continue
        g = lambda k: _d(f[idx[k]]) if k in idx else CERO  # noqa: E731
        d = por_dia.setdefault(fecha, {"total": CERO, "devol": CERO, "pagos": {}, "facturas": 0})
        pagos = {k: g(k) for k in PAGOS_SIIGO if g(k)}
        if sum(pagos.values(), CERO) - g("DEVOLUCIONES POS") != g("TOTAL"):
            r.errores.append(f"Fila {n} ({f[idx['NRO. DE COMPROBANTE']]}): las formas de pago no dan el total.")
        for k, v in pagos.items():
            nombre = k.capitalize().replace("linea", "línea").replace("Credito", "Crédito")
            d["pagos"][nombre] = d["pagos"].get(nombre, CERO) + v
        if g("DEVOLUCIONES POS"):
            d["pagos"]["Devoluciones POS"] = d["pagos"].get("Devoluciones POS", CERO) - g("DEVOLUCIONES POS")
        d["total"] += g("TOTAL")
        d["facturas"] += 1
    for fecha in sorted(por_dia):
        d = por_dia[fecha]
        dia = Dia(fecha=fecha, neta=d["total"], impuesto=CERO, pagos=d["pagos"])
        dia.avisos.append(f"{d['facturas']} facturas.")
        r.dias.append(dia)
    suma = sum((d["total"] for d in por_dia.values()), CERO)
    if total_general is not None and suma != total_general:
        r.errores.append(f"La suma de las facturas ({suma}) no da el total general del reporte ({total_general}).")
    if anuladas and r.dias:
        r.dias[0].avisos.append(f"Se omitieron {anuladas} facturas anuladas.")
    return r


def tarifa_incluida(empresa, conf):
    """% de impuesto incluido en el precio: el de la configuración o, si está vacío, 8 % (impoconsumo) cuando la empresa
    es restaurante (CIIU 56xx) o ya registra ingresos de restaurante (4140)."""
    if conf.tarifa_incluida is not None:
        return Decimal(conf.tarifa_incluida), "configurada"
    from .models import Movimiento

    ciiu = str((empresa.datos_rut or {}).get("ciiu_principal") or "").strip()
    restaurante = ciiu.startswith("56") or Movimiento.objects.filter(
        comprobante__empresa=empresa, cuenta__codigo__startswith="4140").exists()
    return (Decimal("8") if restaurante else CERO), "deducida"


def separar_impuesto(empresa, conf, rep):
    """Reportes con el impuesto incluido en el total: separa la base y el impuesto de cada día."""
    if not rep.impuesto_incluido:
        return None
    tarifa, origen = tarifa_incluida(empresa, conf)
    if not tarifa:
        return ("El reporte no separa el impuesto: los ingresos se registran por el total, sin impuesto. Si las ventas "
                "llevan impoconsumo o IVA incluido, escriba la tarifa en la configuración (8 para impoconsumo).")
    for d in rep.dias:
        base = (d.neta * 100 / (100 + tarifa)).quantize(Decimal("1"), ROUND_HALF_UP)
        d.neta, d.impuesto = base, d.neta - base
    extra = " (deducida: la empresa registra ventas de restaurante; cámbiela en la configuración si no aplica)" if origen == "deducida" else ""
    return f"Impuesto del {tarifa.normalize()} % incluido en el precio, separado del total de cada día{extra}."


def _intuipos(filas):
    r = Reporte(sistema=VentasExternas.Sistema.INTU)
    for f in filas[:15]:
        t = [_norm(c) for c in f]
        if t and t[0] == "EMPRESA:":
            r.razon_social = next((str(c) for c in f[1:] if c), "")
        if t and t[0] == "PUNTO DE VENTA:":
            r.punto = next((str(c) for c in f[1:] if c), "")
    cab = next((i for i, f in enumerate(filas) if len(f) > 2 and _norm(f[2]) == "DIA ->"), None)
    if cab is None:
        r.errores.append("No encontré la fila «Dia ->» con las fechas.")
        return r
    columnas = {j: _fecha(c) for j, c in enumerate(filas[cab]) if j > 2 and _fecha(c)}
    renglones, pagos, en_pagos = {}, {}, False
    for f in filas[cab + 1:]:
        etiqueta = _norm(f[2]) if len(f) > 2 else ""
        if etiqueta == "TIPO DE PAGO":
            en_pagos = True
            continue
        if not etiqueta or etiqueta == "PAGOS":
            continue
        if etiqueta.startswith("TOTALES"):
            renglones["TOTALES PAGOS"] = f
            en_pagos = False
            continue
        (pagos if en_pagos else renglones)[str(f[2]).strip() if en_pagos else etiqueta] = f
    falta = [k for k in ("SUB-TOTAL", "IMPUESTOS", "TOTAL VENTAS", "TOTAL PAGOS", "PROPINA") if k not in renglones]
    if falta:
        r.errores.append(f"Faltan renglones en el reporte: {', '.join(falta)}.")
        return r
    for j, fecha in sorted(columnas.items(), key=lambda x: x[1]):
        v = lambda k: _d(renglones[k][j]) if k in renglones and j < len(renglones[k]) else CERO  # noqa: E731
        total, impuesto = v("TOTAL VENTAS"), v("IMPUESTOS")
        if not total and not v("TOTAL PAGOS"):
            continue
        dia = Dia(fecha=fecha, neta=total - impuesto, impuesto=impuesto, propina=v("PROPINA"),
                  domicilio=v("RECARGOS DOMICILIOS"), descuentos=v("DESCUENTOS"),
                  pagos={forma: _d(f[j]) for forma, f in pagos.items() if j < len(f) and _d(f[j])})
        if v("BONOS ( (+) X 3ROS)"):
            r.errores.append(f"{fecha}: el reporte trae bonos de terceros ({v('BONOS ( (+) X 3ROS)')}); falta definir su cuenta.")
        if sum(dia.pagos.values(), CERO) != v("TOTAL PAGOS"):
            r.errores.append(f"{fecha}: la suma de las formas de pago no da el total de pagos del reporte.")
        elif dia.facturado != v("TOTAL PAGOS"):
            r.errores.append(f"{fecha}: total ventas + propina + domicilios = {dia.facturado} y los pagos suman {v('TOTAL PAGOS')}.")
        r.dias.append(dia)
    return r


# --------------------------------------------------------------------------- contabilización
CAMPOS = ("cuenta_ingresos", "cuenta_descuentos", "cuenta_impuesto", "cuenta_propinas", "cuenta_domicilios",
          "cuenta_por_identificar")
SUGERIDAS = {"cuenta_ingresos": "414015", "cuenta_descuentos": "417505", "cuenta_impuesto": "240825", "cuenta_propinas": "281505",
             "cuenta_domicilios": "281505"}
POR_IDENTIFICAR = ("130505", "Ventas POS por identificar medio de pago")
# Formas de pago del reporte → cuenta. Lo que el proceso pide se crea solo (auxiliares y formas estándar), sin pedirlo:
#   ("formas", nombre)  forma de cobro estándar con su auxiliar 1305 (la misma de «Tarjetas y plataformas»)
#   ("aux", padre, nombre)  auxiliar que se crea si no existe
#   ("cuenta", codigo)  cuenta existente · ("banco",)  la única cuenta de bancos de la empresa, si hay una sola
FORMAS_SUGERIDAS = [
    (("EFECTIVO", "CONTADO", "CAJA"), ("cuenta", "110505")),
    (("TCREDITO", "TDEBITO", "TARJETA", "DATAFONO", "CREDITO", "DEBITO", "VISA", "MASTER", "AMEX"), ("formas", "Tarjetas (datáfono)")),
    (("RAPPI",), ("formas", "Rappi")),
    (("DIDI",), ("formas", "DiDi Food")),
    (("IFOOD", "UBER", "PEDIDOSYA", "DOMICILIOS.COM", "PLATAFORMA"), ("formas", "Otras plataformas")),
    (("NEQUI",), ("aux", "111005", "Nequi")),
    (("DAVIPLATA",), ("aux", "111005", "Daviplata")),
    (("BONO", "GIFT", "TARJETA REGALO"), ("aux", "280505", "Bonos de regalo")),
    (("QR", "TRANSFER", "CONSIGNACION", "PSE", "BANCO"), ("banco",)),
]


def _auxiliar(empresa, padre, nombre, creadas):
    """La auxiliar con ese nombre debajo del padre; si no existe, la crea (si el plan lo permite)."""
    from empresas.puc import ErrorPUC, crear_auxiliar

    c = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=padre, codigo__regex=r"^\d{8}$", nombre__iexact=nombre,
                                 activa=True).first()
    if c:
        return c
    try:
        c = crear_auxiliar(empresa, padre, nombre)
    except ErrorPUC:
        return None
    creadas.append(f"{c.codigo} {c.nombre}")
    return c


def configuracion(empresa, sistema, creadas=None):
    from .activos import cuenta_de_movimiento

    creadas = [] if creadas is None else creadas
    c, creada = VentasExternas.objects.get_or_create(empresa=empresa, sistema=sistema)
    if creada:
        for campo, codigo in SUGERIDAS.items():
            setattr(c, campo, cuenta_de_movimiento(empresa, codigo))
        c.cuenta_por_identificar = _auxiliar(empresa, *POR_IDENTIFICAR, creadas) or cuenta_de_movimiento(empresa, "110505")
        c.save()
    return c


def sugerir_forma(empresa, nombre, creadas=None):
    """Cuenta para una forma de pago del reporte; crea la auxiliar o la forma estándar que haga falta."""
    from empresas.models import FormaPago

    from . import recaudos
    from .activos import cuenta_de_movimiento

    creadas = [] if creadas is None else creadas
    n = _norm(nombre)
    for claves, regla in FORMAS_SUGERIDAS:
        if not any(k in n for k in claves):
            continue
        if regla[0] == "cuenta":
            return cuenta_de_movimiento(empresa, regla[1])
        if regla[0] == "aux":
            return _auxiliar(empresa, regla[1], regla[2], creadas)
        if regla[0] == "formas":
            f = FormaPago.objects.filter(empresa=empresa, nombre=regla[1]).select_related("cuenta").first()
            if f is None:
                r = recaudos.preparar(empresa, [regla[1]])
                creadas.extend(f"Forma de cobro {x}" for x in r.get("creadas", []))
                f = FormaPago.objects.filter(empresa=empresa, nombre=regla[1]).select_related("cuenta").first()
            return f.cuenta if f else None
        if regla[0] == "banco":
            bancos = list(CuentaPUC.objects.filter(empresa=empresa, codigo__startswith="111005", movimiento=True, activa=True)
                          .exclude(nombre__in=["Nequi", "Daviplata"])[:2])
            return bancos[0] if len(bancos) == 1 else None
    return None


def _origen(sistema, punto, fecha):
    h = hashlib.sha1(_norm(punto).encode()).hexdigest()[:6]
    return f"ext.{sistema.lower()}:{h}:{fecha:%Y%m%d}"


def _cuenta(empresa, pk):
    return CuentaPUC.objects.filter(empresa=empresa, pk=pk, movimiento=True, activa=True).first() if pk else None


def _lineas(empresa, conf, rep, dia, tercero):
    falta, lineas = [], []
    desc = f"Ventas {conf.get_sistema_display()} · {rep.punto} · {dia.fecha:%d/%m/%Y}"

    def l(campo_o_cuenta, nombre, debito=CERO, credito=CERO):
        if not (debito or credito):
            return
        if debito < 0:  # devoluciones del POS: salen de la forma de pago
            debito, credito = CERO, credito - debito
        cuenta = getattr(conf, campo_o_cuenta) if isinstance(campo_o_cuenta, str) else campo_o_cuenta
        if cuenta is None:
            falta.append(nombre)
            return
        lineas.append(S.Linea(cuenta=cuenta, debito=debito, credito=credito, descripcion=f"{desc} · {nombre}", tercero=tercero,
                              documento=f"{dia.fecha:%Y%m%d}"))

    if dia.pagos is None:
        l("cuenta_por_identificar", "Ventas por identificar forma de pago", debito=dia.facturado)
    else:
        for forma, valor in dia.pagos.items():
            l(_cuenta(empresa, conf.formas.get(forma)), f"Forma de pago «{forma}»", debito=valor)
    con_descuentos = bool(conf.cuenta_descuentos_id and dia.descuentos)
    l("cuenta_descuentos", "Descuentos", debito=dia.descuentos if con_descuentos else CERO)
    l("cuenta_ingresos", "Ingresos", credito=dia.neta + (dia.descuentos if con_descuentos else CERO))
    l("cuenta_impuesto", "Impoconsumo/IVA", credito=dia.impuesto)
    l("cuenta_propinas", "Propinas (para terceros)", credito=dia.propina)
    l("cuenta_domicilios", "Recargo de domicilio", credito=dia.domicilio)
    return lineas, falta, desc


def importar(empresa, archivo, registrar=False, usuario=None):
    rep = leer(archivo)
    res = {"sistema": rep.sistema, "sistema_nombre": VentasExternas.Sistema(rep.sistema).label if rep.sistema else "",
           "punto": rep.punto, "razon_social": rep.razon_social, "nit": rep.nit, "dias": [], "formas": [],
           "errores": list(rep.errores), "avisos": [], "creadas": [], "registrados": 0, "ya_registrados": 0, "totales": {}}
    if not rep.sistema:
        return res
    if rep.nit and rep.nit != empresa.nit:
        res["errores"].insert(0, f"El reporte es del NIT {rep.nit} ({rep.razon_social}) y la empresa activa es {empresa.nit}. "
                                 "Cambie de empresa antes de cargarlo.")
    creadas = []
    conf = configuracion(empresa, rep.sistema, creadas)
    res["configuracion"] = conf.id
    nota_impuesto = separar_impuesto(empresa, conf, rep)
    nombres = sorted({f for d in rep.dias for f in (d.pagos or {})})
    sugerir_formas(empresa, conf, nombres, creadas)
    res["creadas"] = creadas
    for n in nombres:
        cuenta = _cuenta(empresa, conf.formas.get(n))
        res["formas"].append({"nombre": n, "cuenta": f"{cuenta.codigo} {cuenta.nombre}" if cuenta else "",
                              "total": sum(((d.pagos or {}).get(n, CERO) for d in rep.dias), CERO)})
    if not rep.dias and not res["errores"]:
        res["errores"].append("El reporte no trae días con ventas.")
    tercero, _ = Tercero.objects.get_or_create(nit="222222222222", defaults={"nombre": "Consumidor final", "tipo_persona": "2"})
    faltan = set()
    for d in rep.dias:
        origen = _origen(rep.sistema, rep.punto, d.fecha)
        ya = Comprobante.objects.filter(empresa=empresa, origen=origen, estado=Comprobante.Estado.CONTABILIZADO).first()
        lineas, falta, _ = _lineas(empresa, conf, rep, d, tercero)
        faltan.update(falta)
        tarifa = (d.impuesto / d.neta * 100).quantize(CENTAVO) if d.neta else CERO
        res["dias"].append({"fecha": d.fecha, "neta": d.neta, "descuentos": d.descuentos, "impuesto": d.impuesto, "tarifa": tarifa,
                            "propina": d.propina, "domicilio": d.domicilio, "facturado": d.facturado, "pagos": d.pagos,
                            "avisos": d.avisos, "estado": "ya registrado" if ya else "nuevo",
                            "comprobante": f"{ya.clase}-{ya.numero}" if ya else ""})
        res["ya_registrados"] += bool(ya)
    for k in ("neta", "descuentos", "impuesto", "propina", "domicilio", "facturado"):
        res["totales"][k] = sum((getattr(d, k) for d in rep.dias), CERO)
    tarifas = sorted({x["tarifa"] for x in res["dias"]})
    if tarifas and (tarifas[-1] - tarifas[0]) > Decimal("0.5"):
        res["avisos"].append(f"La tarifa del impuesto varía entre {tarifas[0]} % y {tarifas[-1]} %: puede haber productos con "
                             "otra tarifa (p. ej. IVA en lo para llevar). El impuesto se registra en una sola cuenta.")
    if nota_impuesto:
        res["avisos"].append(nota_impuesto)
    if rep.dias and all(d.pagos is None for d in rep.dias):
        res["avisos"].append("Este reporte no trae formas de pago: el total de cada día queda en la cuenta «por identificar» "
                             "hasta reclasificarlo con el reporte de medios de pago del POS.")
    if faltan:
        res["errores"].append("Faltan cuentas en la configuración: " + ", ".join(sorted(faltan)) + ". "
                              "Asígnelas abajo (las de bancos y QR dependen de la cuenta donde llega el dinero).")
    if registrar and not res["errores"]:
        _registrar(empresa, conf, rep, tercero, usuario, res)
    return res


@transaction.atomic
def _registrar(empresa, conf, rep, tercero, usuario, res):
    try:
        for d, fila in zip(rep.dias, res["dias"]):
            if fila["estado"] != "nuevo":
                continue
            lineas, _, desc = _lineas(empresa, conf, rep, d, tercero)
            c = S.contabilizar(empresa, d.fecha, Clase.POS, lineas, desc, origen=_origen(rep.sistema, rep.punto, d.fecha),
                               usuario=usuario)
            fila.update(estado="registrado", comprobante=f"{c.clase}-{c.numero}")
            res["registrados"] += 1
    except S.ErrorContable as e:
        transaction.set_rollback(True)
        res["registrados"] = 0
        for fila in res["dias"]:
            if fila["estado"] == "registrado":
                fila.update(estado="nuevo", comprobante="")
        res["errores"].append(f"No se registró nada: {e}")


def config_json(conf):
    def c(x):
        return {"id": x.id, "codigo": x.codigo, "nombre": x.nombre} if x else None

    return {"id": conf.id, "sistema": conf.sistema, "sistema_nombre": conf.get_sistema_display(),
            **{k: c(getattr(conf, k)) for k in CAMPOS}, "formas": conf.formas,
            "tarifa_incluida": conf.tarifa_incluida, "impuesto_incluido": conf.sistema == VentasExternas.Sistema.SIIGO}


def guardar_config(empresa, conf, datos):
    for k in CAMPOS:
        if k in datos:
            if datos[k] in (None, ""):
                if k not in ("cuenta_descuentos", "cuenta_domicilios"):
                    raise S.ErrorContable("Esa cuenta es obligatoria.")
                setattr(conf, k, None)
                continue
            cuenta = _cuenta(empresa, datos[k])
            if cuenta is None:
                raise S.ErrorContable("Elija una cuenta de movimiento activa del plan de cuentas.")
            if k == "cuenta_propinas" and not cuenta.codigo.startswith("28"):
                raise S.ErrorContable("La propina es de los trabajadores: va a una cuenta 28 (ingresos recibidos para terceros).")
            setattr(conf, k, cuenta)
    if "tarifa_incluida" in datos:
        v = datos["tarifa_incluida"]
        try:
            conf.tarifa_incluida = None if v in (None, "") else Decimal(str(v).replace(",", "."))
        except InvalidOperation:
            raise S.ErrorContable("La tarifa incluida va en porcentaje, por ejemplo 8.") from None
        if conf.tarifa_incluida is not None and not (0 <= conf.tarifa_incluida <= 30):
            raise S.ErrorContable("La tarifa incluida debe estar entre 0 y 30 %.")
    if "formas" in datos:
        formas = {}
        for nombre, pk in (datos["formas"] or {}).items():
            if pk in (None, ""):
                continue
            if _cuenta(empresa, pk) is None:
                raise S.ErrorContable(f"La cuenta de «{nombre}» no es una cuenta de movimiento activa.")
            formas[str(nombre)[:80]] = int(pk)
        conf.formas = formas
    conf.save()
    return conf


def sugerir_formas(empresa, conf, nombres, creadas=None):
    """Completa las formas que aún no tienen cuenta con la sugerida (no cambia las ya asignadas)."""
    cambio = False
    for n in nombres:
        if n not in conf.formas:
            c = sugerir_forma(empresa, n, creadas)
            if c:
                conf.formas[n] = c.id
                cambio = True
    if cambio:
        conf.save(update_fields=["formas"])

