"""
Documentos de la nómina de un periodo:
- desprendible (comprobante de pago) de cada empleado en PDF, para descargar o enviar por correo;
- formato de impresión de la nómina (resumen y detalle por empleado) en PDF;
- archivo plano para pagar los netos por el banco, con los formatos de Contabilidad › Pagos programados.
La cuenta bancaria del empleado se guarda como cuenta del tercero en la empresa (la misma que usa tesorería).
"""
import base64
from decimal import Decimal
from io import BytesIO

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import getSampleStyleSheet

from .models import Empleado, LineaLiquidacion, Liquidacion, Periodo

CERO = Decimal("0")


class ErrorDocumento(Exception):
    pass


def _pesos(v):
    return f"$ {Decimal(v or 0):,.0f}".replace(",", ".")


def tercero_de(e: Empleado):
    """El empleado como tercero (catálogo común por número de documento)."""
    from terceros.models import Tercero

    t, creado = Tercero.objects.get_or_create(nit=e.documento, defaults={"nombre": e.nombre[:250], "tipo_persona": "2"})
    cambios = {k: v for k, v in {"direccion": e.direccion, "telefono": e.telefono, "correo": e.correo}.items()
               if v and hasattr(t, k) and not getattr(t, k)}
    for k, v in cambios.items():
        setattr(t, k, v[:200])
    if cambios:
        t.save(update_fields=list(cambios))
    return t


def cuenta_bancaria(e: Empleado):
    from contabilidad.models import CuentaBancariaTercero

    t = tercero_de(e)
    return CuentaBancariaTercero.objects.filter(empresa=e.empresa, tercero=t, principal=True).first()


def guardar_cuenta(e: Empleado, banco, tipo, numero, codigo_banco=""):
    from contabilidad.archivos_pago import BANCOS
    from contabilidad.models import CuentaBancariaTercero

    numero = "".join(ch for ch in str(numero or "") if ch.isdigit())
    if not numero:
        return None
    if tipo not in CuentaBancariaTercero.Tipo.values:
        raise ErrorDocumento("Tipo de cuenta no válido (ahorros, corriente o depósito electrónico).")
    codigo = codigo_banco or dict(BANCOS).get(str(banco or "").upper(), "")
    t = tercero_de(e)
    c = CuentaBancariaTercero.objects.filter(empresa=e.empresa, tercero=t, principal=True).first() or \
        CuentaBancariaTercero(empresa=e.empresa, tercero=t, principal=True)
    c.banco, c.codigo_banco, c.tipo, c.numero = str(banco or "")[:80], codigo, tipo, numero
    c.correo = c.correo or e.correo
    c.save()
    return c


# --------------------------------------------------------------------------- PDF
def _estilos():
    s = getSampleStyleSheet()
    return s["Title"], s["Normal"], s["Heading4"]


def _tabla(filas, anchos, total=False):
    t = Table(filas, colWidths=anchos)
    estilo = [("FONTSIZE", (0, 0), (-1, -1), 8.5), ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
              ("LINEBELOW", (0, 0), (-1, 0), 0.6, colors.grey), ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
              ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]
    if total:
        estilo += [("LINEABOVE", (0, -1), (-1, -1), 0.6, colors.black), ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold")]
    t.setStyle(TableStyle(estilo))
    return t


def _bloque_desprendible(l: Liquidacion, normal, sub):
    e, p = l.empleado, l.periodo
    emp = p.empresa
    partes = [Paragraph(f"<b>{emp.razon_social}</b> · NIT {emp.nit}", normal),
              Paragraph(f"Comprobante de pago de nómina · {p.desde:%d/%m/%Y} a {p.hasta:%d/%m/%Y}", normal), Spacer(1, 3 * mm),
              _tabla([["Empleado", "Documento", "Cargo", "Salario", "Días"],
                      [e.nombre, e.documento, e.cargo or "", _pesos(e.salario), f"{l.dias:g}"]],
                     [60 * mm, 28 * mm, 42 * mm, 28 * mm, 16 * mm]), Spacer(1, 3 * mm)]
    lineas = list(l.lineas.all())
    for clase, titulo in ((LineaLiquidacion.Clase.DEVENGO, "Devengado"), (LineaLiquidacion.Clase.DEDUCCION, "Deducciones")):
        filas = [[titulo, "Cantidad", "Valor"]]
        filas += [[x.descripcion, f"{x.cantidad:g}" if x.cantidad else "", _pesos(x.valor)] for x in lineas if x.clase == clase]
        filas.append(["Total", "", _pesos(l.devengado if clase == LineaLiquidacion.Clase.DEVENGO else l.deducido)])
        partes += [_tabla(filas, [120 * mm, 22 * mm, 32 * mm], total=True), Spacer(1, 2 * mm)]
    partes.append(_tabla([["Neto a pagar", _pesos(l.neto)]], [142 * mm, 32 * mm], total=True))
    c = cuenta_bancaria(e)
    if c:
        partes.append(Paragraph(f"Consignado en {c.banco} · cuenta {c.get_tipo_display().lower()} terminada en {c.numero[-4:]}", normal))
    partes.append(Paragraph(f"IBC del periodo: {_pesos(l.ibc)}. Este comprobante se expide conforme al artículo 134 del CST.", normal))
    return partes


def desprendible_pdf(l: Liquidacion) -> bytes:
    _, normal, sub = _estilos()
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
                      title=f"Desprendible {l.empleado.nombre}").build(_bloque_desprendible(l, normal, sub))
    return buf.getvalue()


def nomina_pdf(p: Periodo) -> bytes:
    """Formato de impresión: resumen del periodo con firmas y, en páginas siguientes, el detalle de cada empleado."""
    titulo, normal, sub = _estilos()
    liqs = list(p.liquidaciones.select_related("empleado").order_by("empleado__apellidos"))
    if not liqs:
        raise ErrorDocumento("El periodo aún no está liquidado.")
    filas = [["Empleado", "Documento", "Días", "Devengado", "Deducciones", "Neto", "Aportes", "Prestaciones"]]
    tot = [CERO] * 5
    for l in liqs:
        vals = [l.devengado, l.deducido, l.neto, l.aportes, l.provisiones]
        tot = [a + b for a, b in zip(tot, vals)]
        filas.append([l.empleado.nombre[:32], l.empleado.documento, f"{l.dias:g}", *(_pesos(v) for v in vals)])
    filas.append(["Total", "", "", *(_pesos(v) for v in tot)])
    emp = p.empresa
    partes = [Paragraph(f"Nómina {p.desde:%d/%m/%Y} a {p.hasta:%d/%m/%Y}", titulo),
              Paragraph(f"<b>{emp.razon_social}</b> · NIT {emp.nit} · {p.get_tipo_display()} · {p.get_estado_display()}", normal),
              Spacer(1, 4 * mm), _tabla(filas, [44 * mm, 22 * mm, 10 * mm, 22 * mm, 22 * mm, 22 * mm, 20 * mm, 22 * mm], total=True),
              Spacer(1, 18 * mm),
              _tabla([["Elaboró", "Revisó", "Aprobó"], ["", "", ""]], [58 * mm] * 3)]
    for l in liqs:
        partes += [PageBreak(), *_bloque_desprendible(l, normal, sub)]
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=14 * mm, rightMargin=14 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
                      title=f"Nómina {p}").build(partes)
    return buf.getvalue()


def enviar_desprendibles(p: Periodo):
    """Envía a cada empleado su desprendible en PDF. Devuelve {enviados, sin_correo, fallidos}."""
    from config.correo import enviar_correo

    r = {"enviados": [], "sin_correo": [], "fallidos": []}
    for l in p.liquidaciones.select_related("empleado"):
        e = l.empleado
        if not e.correo:
            r["sin_correo"].append(e.nombre)
            continue
        adjunto = {"filename": f"desprendible-{p.hasta:%Y%m%d}-{e.documento}.pdf",
                   "content": base64.b64encode(desprendible_pdf(l)).decode()}
        html = (f"<p>Hola {e.nombres.title()},</p><p>Adjuntamos su comprobante de pago de nómina del "
                f"{p.desde:%d/%m/%Y} al {p.hasta:%d/%m/%Y}. Neto: <b>{_pesos(l.neto)}</b>.</p>"
                f"<p>{p.empresa.razon_social}</p>")
        ok = enviar_correo(e.correo, f"Desprendible de nómina {p.desde:%d/%m} a {p.hasta:%d/%m/%Y} · {p.empresa.razon_social}",
                           html, adjuntos=[adjunto], idempotencia=f"desprendible-{l.pk}")
        r["enviados" if ok else "fallidos"].append(e.nombre)
    return r


def archivo_pago(p: Periodo, formato, fecha_pago, secuencia=1):
    from contabilidad.archivos_pago import generar

    pagos, faltan = [], []
    for l in p.liquidaciones.select_related("empleado"):
        if l.neto <= 0:
            continue
        c = cuenta_bancaria(l.empleado)
        if c is None:
            faltan.append(l.empleado.nombre)
            continue
        pagos.append({"tercero": c.tercero, "cuenta": c, "valor": l.neto, "referencia": f"NOMINA {p.hasta:%Y%m%d}"})
    if faltan:
        raise ErrorDocumento("Falta la cuenta bancaria en la ficha de: " + ", ".join(faltan) + ".")
    return generar(formato, p.empresa, pagos, fecha_pago, secuencia, descripcion="PAGO NOMINA")


def liquidacion_contrato_pdf(empresa, d) -> bytes:
    """Liquidación final del contrato para firmar (paz y salvo)."""
    titulo, normal, sub = _estilos()
    partes = [Paragraph("Liquidación del contrato de trabajo", titulo),
              Paragraph(f"<b>{empresa.razon_social}</b> · NIT {empresa.nit}", normal), Spacer(1, 3 * mm),
              _tabla([["Trabajador", "Documento", "Cargo", "Contrato"], [d["empleado"], d["documento"], d["cargo"] or "", d["contrato"]]],
                     [62 * mm, 28 * mm, 44 * mm, 40 * mm]), Spacer(1, 2 * mm),
              _tabla([["Ingreso", "Retiro", "Días laborados", "Motivo", "Salario", "Base prestaciones"],
                      [f"{d['ingreso']:%d/%m/%Y}", f"{d['retiro']:%d/%m/%Y}", str(d["dias_totales"]), d["motivo"],
                       _pesos(d["salario"]), _pesos(d["base_prestaciones"])]],
                     [22 * mm, 22 * mm, 24 * mm, 48 * mm, 28 * mm, 30 * mm]), Spacer(1, 4 * mm)]
    filas = [["Concepto", "Días", "Valor"]] + [[x["concepto"], "" if x["dias"] is None else f"{x['dias']}", _pesos(x["valor"])]
                                               for x in d["lineas"]]
    filas.append(["Total devengado", "", _pesos(d["total"])])
    partes += [_tabla(filas, [120 * mm, 22 * mm, 32 * mm], total=True), Spacer(1, 2 * mm)]
    if d["deducciones"]:
        f2 = [["Deducciones", "", "Valor"]] + [[x["concepto"], "", _pesos(x["valor"])] for x in d["deducciones"]]
        f2.append(["Total deducciones", "", _pesos(d["total_deducciones"])])
        partes += [_tabla(f2, [120 * mm, 22 * mm, 32 * mm], total=True), Spacer(1, 2 * mm)]
    partes += [_tabla([["Neto a pagar", _pesos(d["neto"])]], [142 * mm, 32 * mm], total=True), Spacer(1, 4 * mm)]
    for a in d["avisos"]:
        partes.append(Paragraph(f"• {a}", normal))
    partes += [Spacer(1, 6 * mm),
               Paragraph("El trabajador declara recibir a satisfacción el valor neto y que con él quedan pagados los salarios, "
                         "prestaciones sociales y demás conceptos aquí liquidados.", normal), Spacer(1, 20 * mm),
               _tabla([["Firma del empleador", "Firma del trabajador"], ["", f"{d['empleado']} · {d['documento']}"]], [87 * mm, 87 * mm])]
    buf = BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=15 * mm, bottomMargin=15 * mm,
                      title=f"Liquidación {d['empleado']}").build(partes)
    return buf.getvalue()


def excel_tabla(titulo, empresa, columnas, filas):
    """Excel sencillo: columnas = [(clave, título, formato)]."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "".join(ch for ch in titulo if ch not in "/\\?*[]:")[:31]
    ws.append([empresa.razon_social])
    ws.append([titulo])
    ws.append([])
    ws.append([t for _, t, _ in columnas])
    for c in ws[4]:
        c.font = Font(bold=True)
    for f in filas:
        ws.append([float(f[k]) if isinstance(f.get(k), Decimal) else f.get(k) for k, _, _ in columnas])
        for j, (_, _, fmt) in enumerate(columnas, start=1):
            if fmt:
                ws.cell(ws.max_row, j).number_format = fmt
    for j in range(1, len(columnas) + 1):
        ws.column_dimensions[chr(64 + j)].width = 18 if j > 1 else 40
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()
