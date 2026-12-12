"""
Contrato individual de trabajo en Word, armado con los datos de la ficha del empleado y del RUT de la empresa.

Es un borrador para revisar y firmar: lleva las cláusulas usuales del Código Sustantivo del Trabajo (CST) según el tipo
de contrato (término indefinido, fijo u obra o labor). El contrato de aprendizaje no se genera aquí: el SENA y la
Ley 789 de 2002 tienen su propio formato.
"""
from datetime import date
from decimal import Decimal
from io import BytesIO

from .models import Empleado, Periodo

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre",
         "diciembre"]
TITULOS = {"IND": "CONTRATO INDIVIDUAL DE TRABAJO A TÉRMINO INDEFINIDO",
           "FIJ": "CONTRATO INDIVIDUAL DE TRABAJO A TÉRMINO FIJO",
           "OBR": "CONTRATO INDIVIDUAL DE TRABAJO POR LA DURACIÓN DE LA OBRA O LABOR CONTRATADA"}


class ContratoNoDisponible(Exception):
    pass


def _fecha(d):
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}" if d else "________________"


def _pesos(v):
    return f"$ {Decimal(v):,.0f}".replace(",", ".")


def _en_letras(n):
    unidades = ["", "un", "dos", "tres", "cuatro", "cinco", "seis", "siete", "ocho", "nueve", "diez", "once", "doce", "trece",
                "catorce", "quince", "dieciséis", "diecisiete", "dieciocho", "diecinueve", "veinte", "veintiún", "veintidós",
                "veintitrés", "veinticuatro", "veinticinco", "veintiséis", "veintisiete", "veintiocho", "veintinueve"]
    decenas = ["", "", "", "treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa"]
    centenas = ["", "ciento", "doscientos", "trescientos", "cuatrocientos", "quinientos", "seiscientos", "setecientos",
                "ochocientos", "novecientos"]

    def menor_mil(x):
        if x == 100:
            return "cien"
        c, r = divmod(x, 100)
        if r < 30:
            resto = unidades[r]
        else:
            d, u = divmod(r, 10)
            resto = decenas[d] + (f" y {unidades[u]}" if u else "")
        return " ".join(p for p in (centenas[c], resto) if p)

    n = int(n)
    if n == 0:
        return "cero"
    partes = []
    millones, resto = divmod(n, 1_000_000)
    miles, unidades_ = divmod(resto, 1000)
    if millones:
        partes.append("un millón" if millones == 1 else f"{menor_mil(millones)} millones")
    if miles:
        partes.append("mil" if miles == 1 else f"{menor_mil(miles)} mil")
    if unidades_:
        partes.append(menor_mil(unidades_))
    texto = " ".join(partes)
    return texto + (" de" if unidades_ == 0 and millones and not miles else "")


def periodo_prueba(e: Empleado):
    """Art. 78 CST: máximo dos meses. Término fijo de menos de un año: la quinta parte del término, sin pasar de dos meses."""
    if e.contrato == "FIJ" and e.fecha_fin_contrato:
        dias = (e.fecha_fin_contrato - e.fecha_ingreso).days + 1
        if dias < 365:
            return f"{min(dias // 5, 60)} días"
    return "dos (2) meses"


def generar(e: Empleado) -> bytes:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Pt

    if e.contrato not in TITULOS:
        raise ContratoNoDisponible("El contrato de aprendizaje se firma en el formato del SENA (Ley 789 de 2002).")
    if e.contrato == "FIJ" and not e.fecha_fin_contrato:
        raise ContratoNoDisponible("Indique en la ficha la fecha de terminación pactada del contrato a término fijo.")
    if e.contrato == "OBR" and not e.obra_labor.strip():
        raise ContratoNoDisponible("Describa en la ficha la obra o labor contratada.")
    emp = e.empresa
    rut = emp.datos_rut or {}
    rep = (rut.get("representante_legal") or {})
    ciudad_emp = (rut.get("municipio") or {}).get("nombre") or ""
    lugar = e.sede.nombre if e.sede_id else (rut.get("direccion") or "las instalaciones del empleador")
    ultimo = Periodo.objects.filter(empresa=emp).order_by("-desde").first()
    pago = "quincenales" if ultimo and ultimo.tipo == Periodo.Tipo.QUINCENAL else "mensuales"

    doc = Document()
    estilo = doc.styles["Normal"]
    estilo.font.name, estilo.font.size = "Arial", Pt(10.5)

    def parrafo(texto, negrita=False, centro=False, tam=None):
        p = doc.add_paragraph()
        run = p.add_run(texto)
        run.bold = negrita
        if tam:
            run.font.size = Pt(tam)
        if centro:
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        return p

    def clausula(titulo, texto):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.add_run(f"{titulo}. ").bold = True
        p.add_run(texto)

    parrafo(TITULOS[e.contrato], negrita=True, centro=True, tam=12)
    aviso = parrafo("Borrador generado por Kaizen con los datos de la ficha. Revíselo con su contador o abogado antes de firmar.",
                    centro=True, tam=8)
    aviso.runs[0].italic = True

    datos = [
        ("Empleador", f"{emp.razon_social} · NIT {emp.nit}{('-' + emp.dv) if emp.dv else ''}"),
        ("Representante legal", f"{rep.get('nombre') or '________________'} · C.C. {rep.get('documento') or '________'}"),
        ("Domicilio del empleador", ", ".join(x for x in (rut.get("direccion"), ciudad_emp) if x) or "________________"),
        ("Trabajador", e.nombre),
        ("Documento", f"{e.get_tipo_documento_display()} {e.documento}"),
        ("Dirección y ciudad del trabajador", ", ".join(x for x in (e.direccion, e.ciudad) if x) or "________________"),
        ("Teléfono y correo", " · ".join(x for x in (e.telefono, e.correo) if x) or "________________"),
        ("Cargo", e.cargo or "________________"),
        ("Salario", f"{_pesos(e.salario)} ({_en_letras(e.salario)} pesos) mensuales" + (" · salario integral" if e.salario_integral else "")),
        ("Periodos de pago", pago.capitalize()),
        ("Fecha de iniciación", _fecha(e.fecha_ingreso)),
        ("Lugar de trabajo", f"{lugar}{(', ' + ciudad_emp) if ciudad_emp else ''}"),
    ]
    if e.contrato == "FIJ":
        datos.append(("Fecha de terminación", _fecha(e.fecha_fin_contrato)))
    if e.contrato == "OBR":
        datos.append(("Obra o labor contratada", e.obra_labor))
    if e.auxilio_extralegal:
        datos.append((e.auxilio_extralegal_concepto or "Auxilio extralegal", f"{_pesos(e.auxilio_extralegal)} mensuales"
                      + ("" if e.auxilio_extralegal_salarial else " · no constitutivo de salario")))
    tabla = doc.add_table(rows=0, cols=2)
    tabla.style = "Table Grid"
    for k, v in datos:
        fila = tabla.add_row().cells
        fila[0].text, fila[1].text = k, v
        fila[0].paragraphs[0].runs[0].bold = True

    parrafo("")
    parrafo("Entre el empleador y el trabajador identificados arriba se celebra el presente contrato individual de trabajo, "
            "regido por las cláusulas siguientes y, en lo no previsto, por el Código Sustantivo del Trabajo:")
    n = iter(["PRIMERA", "SEGUNDA", "TERCERA", "CUARTA", "QUINTA", "SEXTA", "SÉPTIMA", "OCTAVA", "NOVENA", "DÉCIMA",
              "UNDÉCIMA", "DUODÉCIMA", "DECIMOTERCERA"])
    funciones = e.funciones.strip() or f"las propias del cargo de {e.cargo or '________'} y las conexas que le asigne el empleador"
    clausula(f"{next(n)}. OBJETO", f"El trabajador se obliga a prestar personalmente su servicio en el cargo indicado, "
             f"desempeñando {funciones}, bajo la subordinación del empleador y en el lugar de trabajo señalado, que podrá "
             "cambiarse cuando las necesidades del servicio lo requieran sin desmejorar sus condiciones.")
    clausula(f"{next(n)}. JORNADA", "El trabajador cumplirá la jornada ordinaria que señale el empleador, dentro de la máxima "
             "legal vigente (artículo 161 del CST, modificado por la Ley 2101 de 2021). El trabajo suplementario, nocturno, "
             "dominical o festivo solo se presta con autorización del empleador y se remunera con los recargos de ley.")
    if e.salario_integral:
        clausula(f"{next(n)}. SALARIO INTEGRAL", f"El empleador pagará un salario integral de {_pesos(e.salario)} mensuales, "
                 "que además de retribuir el trabajo ordinario compensa de antemano el valor de prestaciones, recargos y "
                 "beneficios, incluidas las cesantías, sus intereses y la prima de servicios, salvo las vacaciones "
                 "(artículo 132 del CST). Su factor prestacional no es inferior al treinta por ciento (30 %).")
    else:
        clausula(f"{next(n)}. SALARIO", f"El empleador pagará al trabajador un salario de {_pesos(e.salario)} mensuales, en "
                 f"periodos {pago}. Dentro de este pago queda incluida la remuneración de los descansos dominicales y "
                 "festivos (capítulos I y II del título VII del CST). Además, recibirá el auxilio de transporte cuando la "
                 "ley lo disponga.")
    if e.auxilio_extralegal:
        concepto = (e.auxilio_extralegal_concepto or "auxilio extralegal").lower()
        if e.auxilio_extralegal_salarial:
            clausula(f"{next(n)}. AUXILIO", f"El empleador reconocerá un {concepto} de {_pesos(e.auxilio_extralegal)} "
                     "mensuales, que las partes acuerdan como constitutivo de salario para todos los efectos legales.")
        else:
            clausula(f"{next(n)}. AUXILIO NO SALARIAL", f"El empleador reconocerá un {concepto} de "
                     f"{_pesos(e.auxilio_extralegal)} mensuales. Las partes acuerdan expresamente, conforme al artículo 128 "
                     "del CST, que este auxilio se otorga por mera liberalidad para facilitar el desempeño de las funciones, "
                     "no retribuye directamente el servicio y no constituye salario ni se tiene en cuenta para liquidar "
                     "prestaciones sociales. Para aportes a la seguridad social se aplicará el límite del artículo 30 de la "
                     "Ley 1393 de 2010.")
    clausula(f"{next(n)}. PERIODO DE PRUEBA", f"Las partes acuerdan un periodo de prueba de {periodo_prueba(e)}, durante el "
             "cual cualquiera de ellas puede terminar el contrato sin previo aviso y sin indemnización (artículos 76 a 80 "
             "del CST).")
    if e.contrato == "IND":
        duracion = ("El contrato es a término indefinido y estará vigente mientras subsistan las causas que le dieron "
                    "origen y la materia del trabajo.")
    elif e.contrato == "FIJ":
        duracion = (f"El contrato es a término fijo, desde el {_fecha(e.fecha_ingreso)} hasta el {_fecha(e.fecha_fin_contrato)}. "
                    "Si ninguna de las partes avisa por escrito su decisión de no prorrogarlo con una antelación no inferior "
                    "a treinta (30) días, se prorrogará en los términos del artículo 46 del CST.")
    else:
        duracion = (f"El contrato durará el tiempo que requiera la obra o labor contratada: {e.obra_labor}. Terminará "
                    "cuando esta concluya (artículo 45 del CST).")
    clausula(f"{next(n)}. DURACIÓN", duracion)
    clausula(f"{next(n)}. OBLIGACIONES", "El trabajador cumplirá las obligaciones de los artículos 56 y 58 del CST y del "
             "reglamento interno de trabajo, y el empleador las de los artículos 56 y 57. El trabajador acatará las "
             "normas del Sistema de Gestión de Seguridad y Salud en el Trabajo.")
    clausula(f"{next(n)}. TERMINACIÓN", "Son justas causas para terminar el contrato las del artículo 62 del CST y las que "
             "señale el reglamento interno. La terminación sin justa causa da lugar a la indemnización del artículo 64 del "
             "CST.")
    clausula(f"{next(n)}. CONFIDENCIALIDAD Y DATOS PERSONALES", "El trabajador guardará reserva sobre la información del "
             "empleador y de sus clientes que conozca por razón de su cargo. El trabajador autoriza al empleador a tratar "
             "sus datos personales para los fines de la relación laboral, conforme a la Ley 1581 de 2012.")
    clausula(f"{next(n)}. NOTIFICACIONES", "Las partes recibirán comunicaciones en las direcciones y correos indicados al "
             "inicio de este contrato; cualquier cambio se informará por escrito.")
    parrafo("")
    hoy = date.today()
    parrafo(f"Para constancia se firma en {ciudad_emp or '________'}, el {_fecha(hoy)}, en dos ejemplares del mismo tenor.")
    parrafo("")
    firmas = doc.add_table(rows=2, cols=2)
    firmas.cell(0, 0).text = "\n\n_______________________________"
    firmas.cell(0, 1).text = "\n\n_______________________________"
    firmas.cell(1, 0).text = f"EL EMPLEADOR\n{rep.get('nombre') or ''}\n{emp.razon_social}"
    firmas.cell(1, 1).text = f"EL TRABAJADOR\n{e.nombre}\n{e.get_tipo_documento_display()} {e.documento}"
    salida = BytesIO()
    doc.save(salida)
    return salida.getvalue()
