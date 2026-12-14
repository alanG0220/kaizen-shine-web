"""
Reportes de ventas (modelo: el menú de reportes de ventas de SIIGO).

Las ventas salen de lo que Kaizen ya registra, línea por línea:
- POS de Kaizen: ventas cerradas (no anuladas), con su cliente (vacío = consumidor final), el mesero o cajero como
  vendedor y el punto de venta.
- Facturación electrónica de Kaizen: facturas de venta, exportación y contingencia (suman) y notas crédito (restan),
  leídas de su XML. El vendedor es el usuario que la emitió. No se cuentan el set de pruebas ni las rechazadas.
- Contabilidad: ingresos (clase 41) por tercero, para las empresas que facturan en otro programa (SIIGO, World Office).

Los valores van sin impuestos (base) y con impuestos (total). Las devoluciones (notas crédito) restan.
"""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import BytesIO

from django.utils import timezone

CERO = Decimal("0")
DOS = Decimal("0.01")
CONSUMIDOR_FINAL = ("222222222222", "Consumidor final")
MESES = ["Ene", "Feb", "Mar", "Abr", "May", "Jun", "Jul", "Ago", "Sep", "Oct", "Nov", "Dic"]
TIPOS_FE = {"01": 1, "02": 1, "03": 1, "91": -1, "92": 1}

REPORTES = {
    "cliente": "Ventas por cliente",
    "producto": "Ventas por producto",
    "vendedor": "Ventas por vendedor",
    "cliente_producto": "Ventas por cliente y producto",
    "vendedor_producto": "Ventas por vendedor y producto",
    "vendedor_cliente": "Ventas por vendedor y cliente",
    "mes_cliente": "Comparativo mensual por cliente",
    "mes_producto": "Comparativo mensual por producto",
    "mes_vendedor": "Comparativo mensual por vendedor",
    "documentos": "Listado de facturas y ventas",
    "forma_pago": "Ventas por forma de pago",
    "contable": "Ingresos por tercero (contabilidad)",
}


class ErrorReporte(ValueError):
    pass


@dataclass
class LineaVendida:
    fecha: date
    fuente: str  # POS, FE
    documento: str
    cliente_nit: str
    cliente: str
    vendedor: str
    producto: str
    cantidad: Decimal
    base: Decimal
    impuestos: Decimal
    forma_pago: str

    @property
    def total(self):
        return self.base + self.impuestos


def _nombre_usuario(u):
    if not u:
        return "Sin vendedor"
    return (u.get_full_name() or u.username).strip()


def _lineas_pos(empresa, desde, hasta):
    from inventario.informes_restaurante import _ventas

    from pos.models import Pago

    ventas = (_ventas(empresa, desde, hasta).select_related("cliente", "mesero", "cerrada_por", "punto_venta")
              .prefetch_related("lineas__selecciones", "pagos"))
    for v in ventas:
        nit, nombre = (v.cliente.nit, v.cliente.nombre) if v.cliente_id else CONSUMIDOR_FINAL
        formas = sorted({dict(Pago.Forma.choices).get(p.forma, p.forma) for p in v.pagos.all()}) or ["Sin pago registrado"]
        forma = formas[0] if len(formas) == 1 else "Mixto"
        fecha = timezone.localtime(v.cerrada or v.creada).date()
        for l in v.lineas.all():
            bruto = (l.precio_unitario + sum((s.ajuste_precio for s in l.selecciones.all()), CERO)) * l.cantidad
            tarifa = l.tarifa_inc or l.tarifa_iva or CERO
            base = (bruto / (1 + tarifa / 100)).quantize(DOS) if tarifa else bruto.quantize(DOS)
            yield LineaVendida(fecha, "POS", v.numero or f"Pre-cuenta {v.pk}", nit, nombre,
                               _nombre_usuario(v.mesero or v.cerrada_por), l.descripcion, l.cantidad, base,
                               bruto.quantize(DOS) - base, forma)


def _lineas_fe(empresa, desde, hasta):
    from django.contrib.auth import get_user_model

    from documentos.lector_ubl import ErrorLector, leer
    from facturacion_electronica.models import DocumentoElectronico

    docs = (DocumentoElectronico.objects.filter(empresa=empresa, tipo__in=TIPOS_FE, set_pruebas=False,
                                                fecha__date__gte=desde, fecha__date__lte=hasta)
            .exclude(estado__in=["REC", "ERR"]).exclude(origen__startswith="pos.").exclude(origen="set-pruebas"))
    usuarios = {}
    User = get_user_model()
    for d in docs:
        signo = TIPOS_FE[d.tipo]
        vendedor = "Sin vendedor"
        if d.origen.startswith("fe.manual:"):
            uid = d.origen.split(":", 1)[1]
            if uid not in usuarios:
                usuarios[uid] = _nombre_usuario(User.objects.filter(pk=uid).first() if uid.isdigit() else None)
            vendedor = usuarios[uid]
        try:
            f = leer(d.xml_firmado.encode("utf-8"))
        except ErrorLector:
            continue
        forma = {"1": "Contado", "2": "Crédito"}.get(f.forma_pago, "Contado")
        numero = f"{d.prefijo}{d.numero}"
        lineas = f.lineas or []
        if not lineas:  # sin detalle: una línea con el total
            yield LineaVendida(timezone.localtime(d.fecha).date(), "FE", numero, d.adquirente_documento, d.adquirente_nombre, vendedor,
                               "Sin detalle", Decimal(signo), signo * f.subtotal, signo * (f.iva + f.inc), forma)
            continue
        for l in lineas:
            yield LineaVendida(timezone.localtime(d.fecha).date(), "FE", numero, d.adquirente_documento, d.adquirente_nombre, vendedor,
                               l.descripcion or "Sin descripción", signo * l.cantidad, signo * l.base,
                               signo * (l.iva + l.inc), forma)


def lineas(empresa, desde, hasta):
    return list(_lineas_pos(empresa, desde, hasta)) + list(_lineas_fe(empresa, desde, hasta))


def _meses(desde, hasta):
    salida, a, m = [], desde.year, desde.month
    while (a, m) <= (hasta.year, hasta.month):
        salida.append((a, m))
        a, m = (a + 1, 1) if m == 12 else (a, m + 1)
    return salida


def _clave(l, dimension):
    return {"cliente": (l.cliente_nit, l.cliente), "producto": ("", l.producto), "vendedor": ("", l.vendedor),
            "forma_pago": ("", l.forma_pago)}[dimension]


def _agrupar(ls, dimensiones):
    grupos = defaultdict(lambda: {"cantidad": CERO, "base": CERO, "impuestos": CERO, "documentos": set()})
    for l in ls:
        k = tuple(_clave(l, d) for d in dimensiones)
        g = grupos[k]
        g["cantidad"] += l.cantidad
        g["base"] += l.base
        g["impuestos"] += l.impuestos
        g["documentos"].add((l.fuente, l.documento))
    total_base = sum((g["base"] for g in grupos.values()), CERO)
    filas = []
    for k, g in grupos.items():
        fila = {}
        for d, (nit, nombre) in zip(dimensiones, k):
            fila[d] = nombre
            if d == "cliente":
                fila["nit"] = nit
        fila.update({"documentos": len(g["documentos"]), "cantidad": g["cantidad"], "base": g["base"],
                     "impuestos": g["impuestos"], "total": g["base"] + g["impuestos"],
                     "participacion": (g["base"] * 100 / total_base).quantize(DOS) if total_base else None})
        if "producto" in dimensiones:
            fila["precio_promedio"] = (g["base"] / g["cantidad"]).quantize(DOS) if g["cantidad"] else None
        filas.append(fila)
    filas.sort(key=lambda f: (tuple(f[d] for d in dimensiones[:-1]), -f["base"]))
    return filas


def _comparativo(ls, dimension, desde, hasta):
    meses = _meses(desde, hasta)
    idx = {am: i for i, am in enumerate(meses)}
    grupos = defaultdict(lambda: [CERO] * len(meses))
    for l in ls:
        grupos[_clave(l, dimension)][idx[(l.fecha.year, l.fecha.month)]] += l.base
    filas = []
    for (nit, nombre), valores in grupos.items():
        fila = {dimension: nombre, "meses": valores, "total": sum(valores, CERO)}
        if dimension == "cliente":
            fila["nit"] = nit
        filas.append(fila)
    filas.sort(key=lambda f: -f["total"])
    return [f"{MESES[m - 1]} {a}" for a, m in meses], filas


def _contable(empresa, desde, hasta):
    """Ingresos operacionales (41) por tercero y mes, neto de devoluciones (4175), desde los libros."""
    from django.db.models import Sum
    from django.db.models.functions import TruncMonth

    from .models import Movimiento

    meses = _meses(desde, hasta)
    idx = {am: i for i, am in enumerate(meses)}
    grupos = defaultdict(lambda: [CERO] * len(meses))
    qs = (Movimiento.objects.filter(comprobante__empresa=empresa, cuenta__codigo__startswith="41",
                                    comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta)
          .exclude(comprobante__clase__in=["CIE", "INI"])
          .annotate(mes=TruncMonth("comprobante__fecha"))
          .values("tercero__nit", "tercero__nombre", "mes").annotate(d=Sum("debito"), c=Sum("credito")))
    for r in qs:
        k = (r["tercero__nit"] or "", r["tercero__nombre"] or "Sin tercero")
        grupos[k][idx[(r["mes"].year, r["mes"].month)]] += (r["c"] or CERO) - (r["d"] or CERO)
    total = sum((sum(v, CERO) for v in grupos.values()), CERO)
    filas = [{"nit": nit, "cliente": nombre, "meses": v, "total": sum(v, CERO),
              "participacion": (sum(v, CERO) * 100 / total).quantize(DOS) if total else None}
             for (nit, nombre), v in grupos.items()]
    filas.sort(key=lambda f: -f["total"])
    return [f"{MESES[m - 1]} {a}" for a, m in meses], filas


COLUMNAS = {
    "cliente": ["nit", "cliente"], "producto": ["producto"], "vendedor": ["vendedor"], "forma_pago": ["forma_pago"],
    "cliente_producto": ["nit", "cliente", "producto"], "vendedor_producto": ["vendedor", "producto"],
    "vendedor_cliente": ["vendedor", "nit", "cliente"],
}
TITULOS = {"nit": "NIT / documento", "cliente": "Cliente", "producto": "Producto", "vendedor": "Vendedor",
           "forma_pago": "Forma de pago", "documentos": "Documentos", "cantidad": "Cantidad", "base": "Venta sin impuestos",
           "impuestos": "Impuestos", "total": "Total", "participacion": "% part.", "precio_promedio": "Precio promedio",
           "fecha": "Fecha", "fuente": "Origen", "documento": "Documento"}


def generar(empresa, reporte, desde, hasta):
    if reporte not in REPORTES:
        raise ErrorReporte("Reporte no válido.")
    if hasta < desde:
        raise ErrorReporte("La fecha final es anterior a la inicial.")
    if (hasta - desde).days > 731:
        raise ErrorReporte("Elija un rango de máximo dos años.")
    base = {"reporte": reporte, "titulo": REPORTES[reporte], "desde": desde, "hasta": hasta, "avisos": []}
    if reporte == "contable":
        meses, filas = _contable(empresa, desde, hasta)
        return {**base, "tipo": "mensual", "columnas": ["nit", "cliente"], "meses": meses, "filas": filas,
                "totales": {"meses": [sum((f["meses"][i] for f in filas), CERO) for i in range(len(meses))],
                            "total": sum((f["total"] for f in filas), CERO)}}
    ls = lineas(empresa, desde, hasta)
    if not ls:
        base["avisos"].append("No hay ventas del POS ni facturas electrónicas de Kaizen en el rango. Si la empresa factura en "
                              "otro programa, use «Ingresos por tercero (contabilidad)».")
    if reporte.startswith("mes_"):
        dim = reporte[4:]
        meses, filas = _comparativo(ls, dim, desde, hasta)
        return {**base, "tipo": "mensual", "columnas": COLUMNAS[dim], "meses": meses, "filas": filas,
                "totales": {"meses": [sum((f["meses"][i] for f in filas), CERO) for i in range(len(meses))],
                            "total": sum((f["total"] for f in filas), CERO)}}
    if reporte == "documentos":
        docs = {}
        for l in ls:
            k = (l.fuente, l.documento)
            d = docs.setdefault(k, {"fecha": l.fecha, "fuente": l.fuente, "documento": l.documento, "nit": l.cliente_nit,
                                    "cliente": l.cliente, "vendedor": l.vendedor, "forma_pago": l.forma_pago,
                                    "base": CERO, "impuestos": CERO, "total": CERO})
            d["base"] += l.base
            d["impuestos"] += l.impuestos
            d["total"] += l.total
        filas = sorted(docs.values(), key=lambda d: (d["fecha"], d["documento"]))
        return {**base, "tipo": "tabla",
                "columnas": ["fecha", "fuente", "documento", "nit", "cliente", "vendedor", "forma_pago", "base", "impuestos", "total"],
                "filas": filas, "totales": {k: sum((f[k] for f in filas), CERO) for k in ("base", "impuestos", "total")}}
    dims = {"cliente": ["cliente"], "producto": ["producto"], "vendedor": ["vendedor"], "forma_pago": ["forma_pago"],
            "cliente_producto": ["cliente", "producto"], "vendedor_producto": ["vendedor", "producto"],
            "vendedor_cliente": ["vendedor", "cliente"]}[reporte]
    filas = _agrupar(ls, dims)
    numericas = ["documentos"] + (["cantidad", "precio_promedio"] if "producto" in dims else []) + \
        ["base", "impuestos", "total", "participacion"]
    return {**base, "tipo": "tabla", "columnas": COLUMNAS[reporte] + numericas, "filas": filas,
            "totales": {k: sum((f[k] for f in filas), CERO) for k in ("base", "impuestos", "total")}}


def excel(empresa, datos):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = datos["titulo"][:31]
    ws.append([empresa.razon_social])
    ws.append([f"{datos['titulo']} — del {datos['desde']} al {datos['hasta']}"])
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"].font = Font(bold=True)
    ws.append([])
    cols = datos["columnas"]
    if datos["tipo"] == "mensual":
        encabezado = [TITULOS[c] for c in cols] + datos["meses"] + ["Total"]
    else:
        encabezado = [TITULOS[c] for c in cols]
    ws.append(encabezado)
    relleno = PatternFill("solid", fgColor="1F3864")
    for c in ws[4]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = relleno
        c.alignment = Alignment(wrap_text=True, vertical="center")

    def _v(x):
        return float(x) if isinstance(x, Decimal) else x

    for f in datos["filas"]:
        if datos["tipo"] == "mensual":
            ws.append([_v(f.get(c, "")) for c in cols] + [_v(x) for x in f["meses"]] + [_v(f["total"])])
        else:
            ws.append([_v(f.get(c, "")) for c in cols])
    t = datos.get("totales") or {}
    if datos["tipo"] == "mensual":
        ws.append(["Total"] + [""] * (len(cols) - 1) + [_v(x) for x in t.get("meses", [])] + [_v(t.get("total", 0))])
    else:
        ws.append([("Total" if i == 0 else _v(t[c]) if c in t else "") for i, c in enumerate(cols)])
    for c in ws[ws.max_row]:
        c.font = Font(bold=True)
    for i, _ in enumerate(encabezado, start=1):
        ws.column_dimensions[get_column_letter(i)].width = 16 if i > len(cols) or cols[i - 1] not in ("cliente", "producto") else 38
        for fila in ws.iter_rows(min_row=5, min_col=i, max_col=i):
            for c in fila:
                if isinstance(c.value, float):
                    c.number_format = "#,##0.00" if (i <= len(cols) and cols[i - 1] in ("participacion", "cantidad")) else "#,##0"
    ws.freeze_panes = "A5"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
