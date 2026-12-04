"""Lectura del RUT (formulario 001 de la DIAN) en PDF para crear o actualizar una empresa.

El PDF que descarga el contribuyente del portal MUISCA trae texto: las etiquetas de las casillas
("35. Razón social") en letra pequeña y los valores escritos debajo o al lado. Se ubica cada
casilla por su número y se toma el texto que cae dentro de su recuadro. No se guarda el archivo:
solo los datos leídos, y el usuario los revisa antes de crear la empresa.
"""

import io
import re

# Casilla 53: responsabilidades, calidades y atributos (las que cambian la parametrización).
RESPONSABILIDADES = {
    "05": "Impuesto de renta y complementarios régimen ordinario",
    "07": "Retención en la fuente a título de renta",
    "09": "Retención en la fuente en el impuesto sobre las ventas",
    "13": "Gran contribuyente",
    "14": "Informante de exógena",
    "15": "Autorretenedor",
    "42": "Obligado a llevar contabilidad",
    "47": "Régimen Simple de Tributación - SIMPLE",
    "48": "Impuesto sobre las ventas - IVA",
    "49": "No responsable de IVA",
    "52": "Facturador electrónico",
    "55": "Informante de beneficiarios finales",
}

TAMANO_MAXIMO = 5 * 1024 * 1024
_ETIQUETA = re.compile(r"^(\d{1,3})\.(?:[^\d\s.].*)?$")  # "35." o "35.Razón" si vienen pegados
_RESPONSABILIDAD = re.compile(r"^\s*(\d{1,2})\s*-\s*(\S.*?)\s*$")


class RutIlegible(ValueError):
    pass


def _palabras(pagina):
    # Los títulos de sección y los números de columna van en negrilla: no son valores.
    return [w for w in pagina.extract_words(x_tolerance=1.5, y_tolerance=2, extra_attrs=["size", "fontname"])
            if "Bold" not in w["fontname"]]


def _misma_fila(a, b):
    return abs(a["top"] - b["top"]) < 4


def _casillas(pagina):
    """{numero: texto} de una página. Cada casilla abarca desde su etiqueta hasta la etiqueta siguiente
    a la derecha (los códigos de las cuadrículas quedan justo antes de ella) y hasta la siguiente fila
    de etiquetas hacia abajo."""
    palabras = _palabras(pagina)
    etiquetas = [w for w in palabras if w["size"] <= 7.2 and _ETIQUETA.match(w["text"])]
    resultado = {}
    for e in etiquetas:
        derecha = min((o["x0"] for o in etiquetas if _misma_fila(o, e) and o["x0"] > e["x0"] + 1), default=pagina.width)
        abajo = min((o["top"] for o in etiquetas if o["top"] > e["top"] + 4), default=e["top"] + 30)
        dentro = []
        for w in palabras:
            if not (e["x0"] - 5 <= w["x0"] < derecha - 4 and e["top"] - 4 <= w["top"] < abajo - 4):
                continue
            if abs(w["top"] - e["top"]) < 2 and abs(w["size"] - e["size"]) < 0.1:
                continue  # el texto de la propia etiqueta ("35." "Razón" "social")
            dentro.append(w)
        # Ordenar por renglón (con tolerancia) y luego de izquierda a derecha.
        dentro.sort(key=lambda w: w["top"])
        renglones, actual = [], []
        for w in dentro:
            if actual and w["top"] - actual[0]["top"] > 2.5:
                renglones.append(actual)
                actual = []
            actual.append(w)
        if actual:
            renglones.append(actual)
        texto = " | ".join(_unir([w["text"] for w in sorted(r, key=lambda w: w["x0"])]) for r in renglones)
        if texto:
            resultado.setdefault(_ETIQUETA.match(e["text"]).group(1), texto)
    return resultado


def _unir(tokens):
    """Une dígitos sueltos de las cuadrículas ("9 0 1 6" -> "9016") y deja espacios entre palabras."""
    partes, numero = [], ""
    for t in tokens:
        if len(t) == 1 and t.isdigit():
            numero += t
            continue
        if numero:
            partes.append(numero)
            numero = ""
        partes.append(t)
    if numero:
        partes.append(numero)
    return " ".join(partes).strip()


def _codigo_y_nombre(texto):
    """'Bogotá D.C. 11' -> ('11', 'Bogotá D.C.'); el código DANE viene en la cuadrícula a la derecha."""
    m = re.match(r"^(.*?)\s*(\d+)$", texto or "")
    return (m.group(2), m.group(1).strip()) if m else ("", (texto or "").strip())


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _fecha(texto):
    d = _digitos(texto)
    return f"{d[:4]}-{d[4:6]}-{d[6:8]}" if len(d) >= 8 else ""


def leer(contenido):
    """Datos del RUT a partir de los bytes del PDF. Lanza RutIlegible si no es un RUT legible."""
    import pdfplumber

    if len(contenido) > TAMANO_MAXIMO:
        raise RutIlegible("El archivo supera 5 MB.")
    if not contenido.startswith(b"%PDF"):
        raise RutIlegible("El archivo no es un PDF.")
    casillas, lineas = {}, []
    try:
        with pdfplumber.open(io.BytesIO(contenido)) as pdf:
            for pagina in pdf.pages[:6]:
                for numero, texto in _casillas(pagina).items():
                    casillas.setdefault(numero, texto)
                lineas += (pagina.extract_text() or "").splitlines()
    except Exception as exc:  # PDF dañado o cifrado
        raise RutIlegible("No se pudo leer el PDF.") from exc
    if not any("Registro Único Tributario" in l or "Responsabilidades" in l for l in lineas) or "5" not in casillas:
        raise RutIlegible("El PDF no parece un RUT de la DIAN. Descárguelo del portal MUISCA (no escaneado).")

    nit_dv = _digitos(casillas.get("5", ""))
    dv = _digitos(casillas.get("6", ""))
    if not dv and len(nit_dv) >= 6:  # el DV quedó pegado a la cuadrícula del NIT
        nit_dv, dv = nit_dv[:-1], nit_dv[-1]
    nit = nit_dv[:-len(dv)] if dv and nit_dv.endswith(dv) and len(nit_dv) > 9 else nit_dv

    juridica = "jurídica" in casillas.get("24", "").lower()
    nombres = " ".join(x for x in (casillas.get("33", ""), casillas.get("34", ""), casillas.get("31", ""), casillas.get("32", "")) if x)
    razon = casillas.get("35", "") if juridica else nombres

    responsabilidades = {}
    for linea in lineas:
        m = _RESPONSABILIDAD.match(linea)
        if m and len(m.group(1)) == 2 and not m.group(2)[0].isdigit():
            responsabilidades.setdefault(m.group(1), m.group(2))
    if not responsabilidades:  # solo la cuadrícula de códigos
        codigos = _digitos(casillas.get("53", ""))
        responsabilidades = {codigos[i:i + 2]: RESPONSABILIDADES.get(codigos[i:i + 2], "") for i in range(0, len(codigos) - 1, 2)}

    codigo_dpto, dpto = _codigo_y_nombre(casillas.get("39", ""))
    codigo_mpio, mpio = _codigo_y_nombre(casillas.get("40", ""))
    otras = _digitos(casillas.get("50", ""))
    representante = " ".join(x for x in (casillas.get("104", ""), casillas.get("105", ""), casillas.get("106", ""),
                                         casillas.get("107", "")) if x)
    codigos = sorted(responsabilidades)
    fecha = _fecha(casillas.get("61", ""))
    if not fecha:  # copias sin casilla 61: se usa la fecha en que se generó el PDF
        for linea in lineas:
            m = re.search(r"Fecha generación documento PDF:\s*(\d{2})-(\d{2})-(\d{4})", linea)
            if m:
                fecha = f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
                break
    return {
        "nit": nit,
        "dv": dv[:1],
        "razon_social": razon.strip(),
        "tipo_contribuyente": "JURIDICA" if juridica else "NATURAL",
        "nombre_comercial": casillas.get("36", ""),
        "direccion": casillas.get("41", ""),
        "departamento": {"codigo": codigo_dpto, "nombre": dpto},
        "municipio": {"codigo": (codigo_dpto + codigo_mpio) if codigo_dpto and len(codigo_mpio) == 3 else codigo_mpio,
                      "nombre": mpio},
        "correo": casillas.get("42", "").lower(),
        "telefono": _digitos(casillas.get("44", "")),
        "ciiu_principal": _digitos(casillas.get("46", ""))[:4],
        "ciiu_principal_desde": _fecha(casillas.get("47", "")),
        "ciiu_secundaria": _digitos(casillas.get("48", ""))[:4],
        "otras_actividades": [otras[i:i + 4] for i in range(0, len(otras) - 3, 4)],
        "responsabilidades": [{"codigo": c, "nombre": RESPONSABILIDADES.get(c, responsabilidades[c])} for c in codigos],
        "representante_legal": {"nombre": representante, "documento": _digitos(casillas.get("101", ""))},
        "fecha_formulario": fecha,
        # Lo que se deduce para la parametrización (el usuario lo confirma en el formulario).
        "agente_retencion": "07" in codigos,
        "agente_retencion_iva": "09" in codigos,
        "gran_contribuyente": "13" in codigos,
        "autorretenedor": "15" in codigos,
        "regimen_simple": "47" in codigos,
        "responsable_iva": "48" in codigos,
        "facturador_electronico": "52" in codigos,
        "obligado_contabilidad": "42" in codigos,
    }
