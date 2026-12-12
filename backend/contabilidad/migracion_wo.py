"""
Migración de una empresa de World Office a Kaizen con dos exportes de WO:

1. «Listado de Terceros con Direcciones» (Excel): nombre, identificación («NIT 900346290 1» o «CC 73136576»),
   dirección, teléfonos y ciudad.
2. «Balance de Prueba» por tercero (PDF que imprime WO): cuentas con saldo inicial, débitos, créditos y
   saldo final; debajo de cada cuenta auxiliar, los terceros con su saldo.

Con eso se crean los terceros (catálogo global: un NIT es el mismo tercero para todos los clientes), el
plan de cuentas de la empresa y los saldos:
- si el balance va del 1 de enero al corte, dos comprobantes: el saldo inicial al 31 de diciembre del año anterior
  (columna «saldo inicial» del balance) y el movimiento del año al corte (saldo final − saldo inicial). Así los
  estados financieros comparan con el cierre del año anterior y el estado de resultados muestra el año en curso;
- si no, un solo comprobante con el saldo final de cada cuenta y tercero a la fecha de corte.
Primero se hace una vista previa; nada se registra hasta confirmar.
"""
import io
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from empresas.models import CuentaPUC
from terceros.models import Tercero

from .models import Clase
from .servicios import ErrorContable, Linea, contabilizar

CERO = Decimal("0")
_NUM = r"-?\d{1,3}(?:\.\d{3})*,\d{2}"
_CON_VALORES = re.compile(rf"^(?P<texto>.*?)\s*(?P<ini>{_NUM})\s+(?P<deb>{_NUM})\s+(?P<cre>{_NUM})\s+(?P<fin>{_NUM})\s*$")
_CUENTA = re.compile(r"^(?P<codigo>\d{1,10})\s+(?P<nombre>\S.*)$")
_IGNORAR = re.compile(r"^(#|Total para|Código Nombre Cuenta|Fecha y Hora de Impresión|NIT \d|Balance de Prueba)")
# Ciudades frecuentes → código DANE (las demás quedan para completar en la ficha del tercero)
CIUDADES = {"BOGOTA D.C.": "11001", "BOGOTA": "11001", "CARTAGENA": "13001", "MEDELLIN": "05001", "BARRANQUILLA": "08001",
            "CALI": "76001", "BUCARAMANGA": "68001", "ITAGUI": "05360", "MONTERIA": "23001", "SANTA MARTA": "47001",
            "ENVIGADO": "05266", "SABANETA": "05631", "CHIA": "25175", "SOACHA": "25754", "PEREIRA": "66001",
            "MANIZALES": "17001", "CUCUTA": "54001", "VILLAVICENCIO": "50001", "SINCELEJO": "70001", "VALLEDUPAR": "20001",
            "BOGOTA D C": "11001", "BOGOTA DC": "11001", "COTA": "25214", "MOSQUERA": "25473", "FUNZA": "25286",
            "MADRID": "25430", "ZIPAQUIRA": "25899", "TURBACO": "13836", "VILLA DE LEYVA": "15407", "TUNJA": "15001",
            "IBAGUE": "73001", "NEIVA": "41001", "PASTO": "52001", "ARMENIA": "63001", "RIONEGRO": "05615"}


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().replace(".", " ").replace(",", " ").split())


def _num(texto):
    return Decimal(texto.replace(".", "").replace(",", "."))


# ---------------------------------------------------------------------------------------------- terceros
def _terceros_en_columnas(filas):
    """
    Formatos con la identificación y el nombre en columnas separadas:
    - Exportación de direcciones de WO: Identificacion, DV, Pertenece A, Dirección, Teléfono1, Movil1, Ciudad…
    - Plantilla de terceros de Kaizen: NIT, DV, Nombre, Dirección, Municipio (código DANE), Teléfono…
    Devuelve None si no es ninguno.
    """
    for i, f in enumerate(filas[:10]):
        t = [normalizar(x) for x in (f or [])]
        if "IDENTIFICACION" in t and "PERTENECE A" in t:
            c = {k: t.index(k) for k in ("IDENTIFICACION", "DV", "PERTENECE A", "DIRECCION", "CIUDAD", "TELEFONO1",
                                         "MOVIL1", "IDTIPOIDENTIFICACION", "PRINCIPAL") if k in t}
            nombre_col, nit_col = c["PERTENECE A"], c["IDENTIFICACION"]
        elif "NIT" in t and "NOMBRE" in t:
            c = {k: t.index(k) for k in ("NIT", "DV", "NOMBRE", "DIRECCION", "TELEFONO", "MUNICIPIO (CODIGO DANE)",
                                         "TIPO PERSONA") if k in t}
            nombre_col, nit_col = c["NOMBRE"], c["NIT"]
        else:
            continue
        cuerpo = [list(x) + [None] * 20 for x in filas[i + 1:] if x]
        if "PRINCIPAL" in c:  # la dirección principal primero (WO repite el tercero por dirección)
            cuerpo.sort(key=lambda x: x[c["PRINCIPAL"]] != -1)
        salida, vistos = [], set()
        for x in cuerpo:
            nit = "".join(ch for ch in str(x[nit_col] or "") if ch.isdigit())
            nombre = " ".join(str(x[nombre_col] or "").split())
            if not nit or not nombre or nit in vistos:
                continue
            vistos.add(nit)
            v = lambda k: " ".join(str(x[c[k]] or "").split()) if k in c else ""  # noqa: E731
            ciudad = v("CIUDAD")
            tipo = v("IDTIPOIDENTIFICACION").upper() or ("NIT" if normalizar(v("TIPO PERSONA")).startswith("JURIDICA") or v("DV") else "CC")
            telefono = next((y for y in (v("MOVIL1"), v("TELEFONO1"), v("TELEFONO")) if y and y not in ("0", "None")), "")
            salida.append({"nit": nit, "dv": v("DV") if v("DV").isdigit() else "", "tipo_documento": tipo, "nombre": nombre,
                           "direccion": v("DIRECCION"), "telefono": telefono, "ciudad": ciudad,
                           "municipio": v("MUNICIPIO (CODIGO DANE)") or CIUDADES.get(normalizar(ciudad), "")})
        return salida
    return None


def leer_terceros(archivo):
    """[{nit, dv, tipo_documento, nombre, direccion, telefono, municipio, ciudad}] del listado de WO."""
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = list(wb.worksheets[0].iter_rows(values_only=True))
    alternativo = _terceros_en_columnas(filas)
    if alternativo is not None:
        return alternativo
    inicio = next((i for i, f in enumerate(filas[:15]) if f and "Identificacion" in [normalizar(x).title() for x in f if x]), None)
    if inicio is None:
        raise ErrorContable("No se reconoce el Excel de terceros. Se reciben: el «Listado de terceros» de World Office, "
                            "su exportación de direcciones, o la plantilla de terceros de Kaizen.")
    titulos = [normalizar(x) for x in filas[inicio]]
    col = {k: titulos.index(k) for k in ("NOMBRE", "IDENTIFICACION", "DIRECCION", "TELEFONOS", "CIUDAD") if k in titulos}
    salida, vistos = [], set()
    for f in filas[inicio + 1:]:
        f = list(f) + [None] * 10
        nombre = " ".join(str(f[col["NOMBRE"]] or "").split())
        ident = str(f[col["IDENTIFICACION"]] or "").split()
        if not nombre or len(ident) < 2 or not ident[1].isdigit():
            continue
        tipo, nit = ident[0].upper(), ident[1]
        if nit in vistos:  # WO a veces repite el tercero (varias direcciones): se toma el primero
            continue
        vistos.add(nit)
        dv = ident[2] if tipo == "NIT" and len(ident) > 2 and ident[2].isdigit() else ""
        ciudad = " ".join(str(f[col["CIUDAD"]] or "").split()) if "CIUDAD" in col else ""
        telefono = str(f[col["TELEFONOS"]] or "").strip() if "TELEFONOS" in col else ""
        salida.append({"nit": nit, "dv": dv, "tipo_documento": tipo, "nombre": nombre,
                       "direccion": " ".join(str(f[col["DIRECCION"]] or "").split()) if "DIRECCION" in col else "",
                       "telefono": "" if telefono in ("0", "None") else telefono, "ciudad": ciudad,
                       "municipio": CIUDADES.get(normalizar(ciudad), "")})
    return salida


# ---------------------------------------------------------------------------------------------- balance
@dataclass
class Saldo:
    cuenta: str
    tercero: str  # nombre como lo imprime WO ("" = sin tercero)
    inicial: Decimal
    debitos: Decimal
    creditos: Decimal
    final: Decimal


@dataclass
class Balance:
    empresa: str = ""
    nit: str = ""
    desde: str = ""
    hasta: str = ""
    cuentas: dict = field(default_factory=dict)  # código → nombre
    saldos: list = field(default_factory=list)
    total_debitos: Decimal = None
    total_creditos: Decimal = None


def _lineas_pdf(contenido):
    import pdfplumber

    lineas = []
    with pdfplumber.open(io.BytesIO(contenido)) as pdf:
        for pagina in pdf.pages:
            lineas += (pagina.extract_text() or "").splitlines()
    # WO imprime marcas «#» de relleno; se quitan salvo al inicio de las filas de totales («#Total para…»)
    return [l.strip() if l.startswith("#") else " ".join(l.replace("#", " ").split()) for l in lineas]


def _es_cuenta(codigo, cuentas):
    """Un código es cuenta si su padre ya apareció (1 → 11 → 1105 → 110505 → 11050501): así un tercero
    que empieza por números («90 PUNTOS WINES») no se confunde con una cuenta."""
    if len(codigo) == 1:
        return True
    padre = codigo[:1] if len(codigo) == 2 else codigo[:-2]
    return len(codigo) in (2, 4, 6, 8, 10) and padre in cuentas


def leer_balance(contenido):
    if not contenido.startswith(b"%PDF"):
        raise ErrorContable("El balance debe ser el PDF que imprime World Office.")
    try:
        lineas = _lineas_pdf(contenido)
    except Exception as exc:
        raise ErrorContable("No se pudo leer el PDF del balance.") from exc
    b = Balance()
    actual = None
    for i, linea in enumerate(lineas):
        if not linea:
            continue
        m = re.search(r"Balance de Prueba entre el (\d{2}/\d{2}/\d{4}) y el (\d{2}/\d{2}/\d{4})", linea)
        if m:
            b.desde, b.hasta = m.groups()
            continue
        if not b.nit:
            m = re.search(r"NIT\s+([\d.]+)-?(\d)?", linea)
            if m:
                b.nit = m.group(1).replace(".", "")
                b.empresa = b.empresa or (lineas[i - 1].strip(" #") if i else "")
                continue
        if "Total Debitos y Creditos" in linea:
            nums = re.findall(_NUM, linea) or re.findall(_NUM, lineas[i - 1] if i else "")
            if len(nums) == 2:
                b.total_debitos, b.total_creditos = _num(nums[0]), _num(nums[1])
            continue
        if _IGNORAR.match(linea) or linea.startswith("Página") or linea == b.empresa:
            continue
        valores = _CON_VALORES.match(linea)
        texto = valores.group("texto") if valores else linea
        cuenta = _CUENTA.match(texto)
        if cuenta and _es_cuenta(cuenta.group("codigo"), b.cuentas):
            codigo = cuenta.group("codigo")
            b.cuentas[codigo] = cuenta.group("nombre").strip()
            actual = codigo
            if valores:
                b.saldos.append(Saldo(codigo, "", *(_num(valores.group(k)) for k in ("ini", "deb", "cre", "fin"))))
            continue
        if valores and actual:
            b.saldos.append(Saldo(actual, texto.strip(), *(_num(valores.group(k)) for k in ("ini", "deb", "cre", "fin"))))
    if not b.cuentas:
        raise ErrorContable("El PDF no parece un balance de prueba de World Office.")
    return b


def naturaleza_debito(codigo):
    return codigo[:1] in ("1", "5", "6", "7")


def debito_credito(codigo, saldo):
    """WO imprime el saldo positivo cuando está en la naturaleza de la cuenta."""
    if naturaleza_debito(codigo):
        return (saldo, CERO) if saldo >= 0 else (CERO, -saldo)
    return (CERO, saldo) if saldo >= 0 else (-saldo, CERO)


# ---------------------------------------------------------------------------------------------- migración
SIGLAS_SOCIETARIAS = {"SAS", "SA", "LTDA", "EU", "ESP", "SCA", "SCS", "BIC", "ZOMAC"}


def _palabras(clave):
    """Palabras del nombre sin letras sueltas ni la sigla societaria («S.A.S.», «SAS», «LTDA» cuentan igual)."""
    return frozenset(w for w in clave.split() if (len(w) > 1 or w.isdigit()) and w not in SIGLAS_SOCIETARIAS)


def _buscar(por_nombre, nombre):
    """
    Busca el tercero del balance en el listado.
    1. Nombre exacto.
    2. Mismas palabras en otro orden: el balance de WO imprime a las personas «APELLIDOS NOMBRES» y el
       listado «NOMBRES APELLIDOS».
    3. Si WO cortó el nombre en el PDF: por el inicio, o porque todas sus palabras completas están en un
       solo tercero (sin la última, que puede venir cortada).
    Solo se acepta cuando el resultado es un único NIT.
    """
    clave = normalizar(nombre)
    if clave in por_nombre:
        return por_nombre[clave]

    def unico(candidatos):
        return candidatos[0] if candidatos and len({c["nit"] for c in candidatos}) == 1 else None

    indice = _INDICES.get(id(por_nombre))
    if indice is None or indice[0] is not por_nombre or indice[1] != len(por_nombre):
        indice = (por_nombre, len(por_nombre), [(k, _palabras(k), v) for k, v in por_nombre.items()])
        _INDICES.clear()
        _INDICES[id(por_nombre)] = indice
    filas = indice[2]
    mias = _palabras(clave)
    if len(mias) >= 2:
        r = unico([v for k, p, v in filas if p == mias])
        if r:
            return r
    if len(clave) >= 20:
        r = unico([v for k, p, v in filas if k.startswith(clave)])
        if r:
            return r
        completas = _palabras(" ".join(clave.split()[:-1]))
        if len(completas) >= 3:
            return unico([v for k, p, v in filas if completas <= p])
    return None


_INDICES = {}  # palabras precalculadas del listado de la migración en curso


def migrar(empresa, archivo_terceros, contenido_balance, fecha, *, registrar=False, incluir_resultados=True, usuario=None):
    """Vista previa (registrar=False) o registro de terceros, plan de cuentas y saldos iniciales."""
    terceros = leer_terceros(archivo_terceros) if archivo_terceros else []
    b = leer_balance(contenido_balance)
    avisos, errores = [], []
    if b.nit and b.nit != empresa.nit:
        errores.append(f"El balance es del NIT {b.nit} y la empresa activa es {empresa.nit}.")
    suma_deb = sum((s.debitos for s in b.saldos), CERO)
    suma_cre = sum((s.creditos for s in b.saldos), CERO)
    if b.total_debitos is not None and (suma_deb, suma_cre) != (b.total_debitos, b.total_creditos):
        errores.append(f"La lectura no cuadra con los totales del PDF: débitos {suma_deb} vs {b.total_debitos}, "
                       f"créditos {suma_cre} vs {b.total_creditos}. Revise que el PDF esté completo.")

    por_nombre = {}
    for t in terceros:
        por_nombre.setdefault(normalizar(t["nombre"]), t)
    existentes = {t.nit: t for t in Tercero.objects.filter(nit__in=[t["nit"] for t in terceros])}
    for t in Tercero.objects.all().only("nit", "nombre"):
        por_nombre.setdefault(normalizar(t.nombre), {"nit": t.nit, "nombre": t.nombre, "global": True})

    from datetime import date as _date, datetime as _dt

    inicio = _dt.strptime(b.desde, "%d/%m/%Y").date() if b.desde else None
    separar = bool(inicio and inicio.month == 1 and inicio.day == 1 and incluir_resultados)
    fecha_inicial = _date(inicio.year - 1, 12, 31) if separar else None
    lineas_saldo, lineas_inicial, lineas_final, sin_tercero = [], [], [], {}
    for s in b.saldos:
        if s.final == 0 and not (separar and s.inicial):
            continue
        if not incluir_resultados and s.cuenta[:1] in "4567":
            continue
        nit = None
        if s.tercero:
            t = _buscar(por_nombre, s.tercero)
            if t is None:
                sin_tercero[s.tercero] = sin_tercero.get(s.tercero, CERO) + abs(s.final)
            else:
                nit = t["nit"]
        if s.final:
            lineas_final.append((s.cuenta, nit, s.tercero, *debito_credito(s.cuenta, s.final)))
        if separar:
            if s.inicial:
                lineas_inicial.append((s.cuenta, nit, s.tercero, *debito_credito(s.cuenta, s.inicial)))
            if s.final - s.inicial:
                lineas_saldo.append((s.cuenta, nit, s.tercero, *debito_credito(s.cuenta, s.final - s.inicial)))

    for nombre, valor in sorted(sin_tercero.items()):
        errores.append(f"«{nombre}» tiene saldo ({valor:,.2f}) y no está en el listado de terceros.")
    descuadre_inicial = sum((l[3] - l[4] for l in lineas_inicial), CERO) if separar else CERO
    if descuadre_inicial:  # el saldo inicial no cuadra solo: se registra todo junto al corte, como antes
        avisos.append(f"El saldo inicial del balance no cuadra por {descuadre_inicial:,.2f}: se registra un solo comprobante "
                      "con el saldo final al corte (sin columna del año anterior).")
        separar, fecha_inicial, lineas_inicial = False, None, []
    if separar and not lineas_inicial:  # sin saldos al 31/12 (empresa nueva): basta un comprobante al corte
        separar, fecha_inicial = False, None
    if not separar:
        lineas_saldo = lineas_final
    total_d = sum((l[3] for l in lineas_saldo + lineas_inicial), CERO)
    total_c = sum((l[4] for l in lineas_saldo + lineas_inicial), CERO)
    diferencia = total_d - total_c
    if separar:
        avisos.append(f"El balance va desde el 1 de enero: se registran el saldo inicial al {fecha_inicial:%d/%m/%Y} "
                      f"({len(lineas_inicial)} líneas) y el movimiento del año al {fecha:%d/%m/%Y} ({len(lineas_saldo)} líneas).")
    from .models import Comprobante

    previa = Comprobante.objects.filter(empresa=empresa, origen__startswith="migracion.wo:",
                                        estado=Comprobante.Estado.CONTABILIZADO).first()
    if previa:
        errores.append(f"Ya hay saldos migrados de World Office ({previa.clase}-{previa.numero} del {previa.fecha:%d/%m/%Y}). "
                       "Anúlelo en Comprobantes antes de volver a migrar, para no duplicar saldos.")
    if diferencia:
        avisos.append(f"Los saldos no cuadran por {diferencia:,.2f}"
                      + (" (es normal si se excluyen ingresos y gastos sin cerrar el ejercicio)." if not incluir_resultados else "."))

    hojas = {c for c in b.cuentas if not any(o != c and o.startswith(c) for o in b.cuentas)}
    resumen = {
        "empresa": b.empresa, "nit": b.nit, "periodo": f"{b.desde} a {b.hasta}", "cuentas": len(b.cuentas),
        "cuentas_movimiento": len(hojas), "terceros_listado": len(terceros),
        "terceros_nuevos": len([t for t in terceros if t["nit"] not in existentes]),
        "lineas_saldo": len(lineas_saldo) + len(lineas_inicial), "saldo_inicial_al": fecha_inicial, "total_debitos": total_d, "total_creditos": total_c,
        "errores": errores, "avisos": avisos, "registrado": None,
    }
    if not registrar:
        return resumen
    if errores:
        raise ErrorContable("No se registró nada. " + " ".join(errores[:6]))
    if diferencia:
        raise ErrorContable(f"No se registró nada: los saldos no cuadran por {diferencia:,.2f}.")
    with transaction.atomic():
        for t in terceros:
            obj = existentes.get(t["nit"])
            datos = {"nombre": t["nombre"][:250], "dv": t["dv"], "direccion": t["direccion"][:200], "telefono": t["telefono"][:50],
                     "municipio": t["municipio"], "tipo_persona": "1" if t["tipo_documento"] == "NIT" else "2"}
            if obj is None:
                Tercero.objects.create(nit=t["nit"], **datos)
            else:  # no se borra lo que ya tenga la ficha global
                cambios = {k: v for k, v in datos.items() if v and not getattr(obj, k)}
                for k, v in cambios.items():
                    setattr(obj, k, v)
                if cambios:
                    obj.save(update_fields=list(cambios))
        cuentas = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
        for codigo, nombre in b.cuentas.items():
            mov = codigo in hojas
            c = cuentas.get(codigo)
            if c is None:
                cuentas[codigo] = CuentaPUC.objects.create(empresa=empresa, codigo=codigo, nombre=nombre[:200], movimiento=mov)
            elif c.movimiento != mov:
                c.movimiento = mov
                c.save(update_fields=["movimiento"])
        from empresas.puc import ajustar_movimiento

        ajustar_movimiento(empresa)  # si la empresa ya tenía el PUC base, sus subcuentas ceden el movimiento a las auxiliares
        cuentas = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
        nits = {t.nit: t for t in Tercero.objects.filter(nit__in={l[1] for l in lineas_saldo + lineas_inicial if l[1]})}

        def armar(filas, al, texto):
            return [Linea(cuenta=cuentas[cod], debito=d, credito=c, tercero=nits.get(nit),
                          descripcion=f"{texto}{(' · ' + nombre) if nombre else ''}"[:200],
                          documento="SALDO INICIAL" if nit else "", vence=al if nit else None)
                    for cod, nit, nombre, d, c in filas]

        if separar:
            ini = contabilizar(empresa, fecha_inicial, Clase.SALDOS_INICIALES, armar(lineas_inicial, fecha_inicial, "Saldo WO"),
                               f"Saldos iniciales desde World Office al {fecha_inicial:%d/%m/%Y}",
                               origen=f"migracion.wo:{fecha_inicial:%Y%m%d}", usuario=usuario)
            resumen["registrado_inicial"] = {"id": ini.id, "numero": ini.numero}
        comp = contabilizar(empresa, fecha, Clase.SALDOS_INICIALES,
                            armar(lineas_saldo, fecha, "Movimiento WO" if separar else "Saldo WO"),
                            (f"Movimiento del {inicio:%d/%m/%Y} al {fecha:%d/%m/%Y} desde World Office" if separar
                             else f"Saldos iniciales desde World Office al {fecha:%d/%m/%Y}"),
                            origen=f"migracion.wo:{'mov:' if separar else ''}{fecha:%Y%m%d}", usuario=usuario)
    resumen["registrado"] = {"id": comp.id, "numero": comp.numero}
    return resumen
