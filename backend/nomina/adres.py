"""
Lee el resultado de la consulta de afiliados de ADRES (BDUA) que la persona copia y pega.

Kaizen no consulta ADRES por su cuenta: la página tiene captcha y la consulta la hace una persona.
Aquí solo se interpreta el texto que esa persona pega, para llenar la ficha del empleado.
"""
import re

ESTADOS = ("ACTIVO", "ACTIVO POR EMERGENCIA", "SUSPENDIDO", "RETIRADO", "AFILIADO FALLECIDO", "PROTECCION LABORAL", "PROTECCIÓN LABORAL")
REGIMENES = ("CONTRIBUTIVO", "SUBSIDIADO", "EXCEPCION", "EXCEPCIÓN", "ESPECIAL")
TIPOS = {"CC": "13", "CE": "22", "PA": "41", "TI": "12", "PT": "47", "PE": "47"}


def _campo(texto, etiqueta):
    m = re.search(rf"^\s*{etiqueta}\s+(.+?)\s*$", texto, re.M | re.I)
    return " ".join(m.group(1).split()) if m else ""


def leer(texto, documento=""):
    """{documento, tipo_documento, nombres, apellidos, eps, estado, regimen, tipo_afiliado, desde, avisos}."""
    t = (texto or "").replace("\t", " ").replace("\xa0", " ")
    r = {"avisos": []}
    if "no se encuentra" in t.lower():
        r["avisos"].append("ADRES dice que la persona no está en la BDUA: no tiene EPS registrada.")
    if not re.search(r"INFORMACI[OÓ]N B[AÁ]SICA DEL AFILIADO|RESULTADOS DE LA CONSULTA", t, re.I):
        r["avisos"].append("El texto no parece el resultado de ADRES: copie toda la ventana del resultado (Ctrl + A, Ctrl + C).")
        return r
    tipo = _campo(t, r"TIPO DE IDENTIFICACI[OÓ]N").upper()
    r["documento"] = re.sub(r"\D", "", _campo(t, r"N[UÚ]MERO DE IDENTIFICACI[OÓ]N"))
    r["tipo_documento"] = TIPOS.get(tipo, "")
    r["nombres"] = _campo(t, "NOMBRES").title()
    r["apellidos"] = _campo(t, "APELLIDOS").title()
    if documento and r["documento"] and re.sub(r"\D", "", str(documento)) != r["documento"]:
        r["avisos"].append(f"El resultado es de la cédula {r['documento']}, no de {documento}.")
    est = "|".join(re.escape(x) for x in sorted(ESTADOS, key=len, reverse=True))
    reg = "|".join(re.escape(x) for x in REGIMENES)
    filas = re.findall(rf"({est})\s+(.+?)\s+({reg})\s+(\d\d/\d\d/\d{{4}})\s+(\d\d/\d\d/\d{{4}})\s+([A-ZÁÉÍÓÚÑ ]+?)\s*$",
                       " \n".join(" ".join(l.split()) for l in t.splitlines()), re.M | re.I)
    if filas:
        # La afiliación vigente es la que termina el 31/12/2999; si no hay, la más reciente
        vigente = next((f for f in filas if f[4] == "31/12/2999"), filas[-1])
        estado, eps, regimen, desde, _, tipo_afiliado = (" ".join(x.split()) for x in vigente)
        r.update({"eps": eps, "estado": estado.upper(), "regimen": regimen.upper(), "desde": desde,
                  "tipo_afiliado": tipo_afiliado.upper()})
        if r["estado"] != "ACTIVO":
            r["avisos"].append(f"La afiliación en salud está {r['estado'].lower()}: revísela con el trabajador.")
        if r["regimen"] == "SUBSIDIADO":
            r["avisos"].append("Está en el régimen subsidiado: al contratarlo pasa al contributivo con la misma EPS (movilidad).")
    elif "no se encuentra" not in t.lower():
        r["avisos"].append("No se encontraron los datos de afiliación en el texto pegado.")
    return r
