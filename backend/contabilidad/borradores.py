"""
Borrador en PDF de cada liquidación de impuestos, con los datos del sistema.

Es un papel de trabajo para que el contador revise y luego diligencie el formulario oficial en el portal
(DIAN o municipio). Lleva la marca «BORRADOR» y la aclaración de que no es el formulario oficial: no
reproduce el diseño de la DIAN ni sirve para presentar o pagar.
"""
import io
from decimal import Decimal

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet

TINTA = colors.HexColor("#1f2a36")
GRIS = colors.HexColor("#5b6773")
LINEA = colors.HexColor("#d6dde5")


def _pesos(v):
    if v is None:
        return "—"
    return "$ " + f"{Decimal(v):,.0f}".replace(",", ".")


def _marca(canvas, doc):
    canvas.saveState()
    canvas.setFont("Helvetica-Bold", 78)
    canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.08))
    canvas.translate(letter[0] / 2, letter[1] / 2)
    canvas.rotate(35)
    canvas.drawCentredString(0, 0, "BORRADOR")
    canvas.restoreState()
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(GRIS)
    canvas.drawString(18 * mm, 10 * mm, "Borrador generado por Kaizen BG desde la contabilidad. No es el formulario oficial: "
                                        "revíselo y diligéncielo en el portal correspondiente.")
    canvas.drawRightString(letter[0] - 18 * mm, 10 * mm, f"Página {doc.page}")


def generar(empresa, liq, generado_por=""):
    """PDF (bytes) de la liquidación devuelta por contabilidad.impuestos.liquidar."""
    b = io.BytesIO()
    doc = SimpleDocTemplate(b, pagesize=letter, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=16 * mm,
                            bottomMargin=18 * mm, title=f"Borrador {liq['formulario']} {empresa.razon_social}")
    est = getSampleStyleSheet()
    titulo = ParagraphStyle("t", parent=est["Title"], fontSize=15, textColor=TINTA, alignment=0, spaceAfter=2)
    sub = ParagraphStyle("s", parent=est["Normal"], fontSize=9, textColor=GRIS, leading=12)
    normal = ParagraphStyle("n", parent=est["Normal"], fontSize=9.5, leading=12.5)
    nota = ParagraphStyle("no", parent=normal, fontSize=8.5, textColor=GRIS)
    dv = f"-{empresa.dv}" if getattr(empresa, "dv", "") else ""
    historia = [
        Paragraph(f"Borrador · {liq['nombre']} · formulario {liq['formulario']}", titulo),
        Paragraph("Papel de trabajo para revisión del contador. No es el formulario oficial ni sirve para presentar o pagar.", sub),
        Spacer(1, 6 * mm),
    ]
    datos = [["Contribuyente", empresa.razon_social], ["NIT", f"{empresa.nit}{dv}"],
             ["Periodo", f"{liq['desde']:%d/%m/%Y} a {liq['hasta']:%d/%m/%Y}"]]
    if generado_por:
        datos.append(["Generado por", generado_por])
    t = Table(datos, colWidths=[38 * mm, 140 * mm])
    t.setStyle(TableStyle([("FONT", (0, 0), (0, -1), "Helvetica-Bold", 9), ("FONT", (1, 0), (1, -1), "Helvetica", 9),
                           ("TEXTCOLOR", (0, 0), (0, -1), GRIS), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)]))
    historia += [t, Spacer(1, 5 * mm)]
    filas = [["Concepto", "Valor"]]
    for r in liq["renglones"]:
        filas.append([Paragraph(r["nombre"], normal), _pesos(r["valor"])])
    filas += [["Total según libros", _pesos(liq["total"])], ["Valor a declarar (a miles)", _pesos(liq["a_pagar"])]]
    t = Table(filas, colWidths=[140 * mm, 38 * mm], repeatRows=1)
    t.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("BACKGROUND", (0, 0), (-1, 0), TINTA),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("ALIGN", (1, 0), (1, -1), "RIGHT"),
        ("FONT", (1, 1), (1, -1), "Helvetica", 9.5), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LINEBELOW", (0, 1), (-1, -3), 0.4, LINEA), ("FONT", (0, -2), (-1, -1), "Helvetica-Bold", 10),
        ("LINEABOVE", (0, -2), (-1, -2), 1, TINTA), ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    historia += [t, Spacer(1, 5 * mm)]
    for n in liq["notas"]:
        historia.append(Paragraph(f"• {n}", nota))
    doc.build(historia, onFirstPage=_marca, onLaterPages=_marca)
    return b.getvalue()
