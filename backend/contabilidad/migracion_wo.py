"""
Migración de una empresa de World Office a Kaizen con dos exportes de WO:

1. «Listado de Terceros con Direcciones» (Excel): nombre, identificación («NIT 900346290 1» o «CC 73136576»),
   dirección, teléfonos y ciudad.
2. «Balance de Prueba» por tercero (PDF que imprime WO): cuentas con saldo inicial, débitos, créditos y
   saldo final; debajo de cada cuenta auxiliar, los terceros con su saldo.

Con eso se crean los terceros (catálogo global: un NIT es el mismo tercero para todos los clientes), el
plan de cuentas de la empresa y un comprobante de saldos iniciales con el saldo final de cada cuenta y
tercero a la fecha de corte. Primero se hace una vista previa; nada se registra hasta confirmar.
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
            "MANIZALES": "17001", "CUCUTA": "54001", "VILLAVICENCIO": "50001", "SINCELEJO": "70001", "VALLEDUPAR": "20001"}


def normalizar(texto):
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().replace(".", " ").replace(",", " ").split())


def _num(texto):
    return Decimal(texto.replace(".", "").replace(",", "."))


# ---------------------------------------------------------------------------------------------- terceros
def leer_terceros(archivo):
    """[{nit, dv, tipo_documento, nombre, direccion, telefono, municipio, ciudad}] del listado de WO."""
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = list(wb.worksheets[0].iter_rows(values_only=True))
    inicio = next((i for i, f in enumerate(filas[:15]) if f and "Identificacion" in [normalizar(x).title() for x in f if x]), None)
    if inicio is None:
        raise ErrorContable("El Excel de terceros no tiene el encabezado de WO (Nombre, Identificación, Dirección…).")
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
def _buscar(por_nombre, nombre):
    """Por nombre exacto; si WO lo cortó en el PDF, por el inicio del nombre cuando hay uno solo que coincide."""
    clave = normalizar(nombre)
    if clave in por_nombre:
        return por_nombre[clave]
    if len(clave) >= 20:
        candidatos = [v for k, v in por_nombre.items() if k.startswith(clave)]
        if len({c["nit"] for c in candidatos}) == 1:
            return candidatos[0]
    return None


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

    lineas_saldo, sin_tercero = [], {}
    for s in b.saldos:
        if s.final == 0 or (not incluir_resultados and s.cuenta[:1] in "4567"):
            continue
        nit = None
        if s.tercero:
            t = _buscar(por_nombre, s.tercero)
            if t is None:
                sin_tercero[s.tercero] = sin_tercero.get(s.tercero, CERO) + abs(s.final)
            else:
                nit = t["nit"]
        d, c = debito_credito(s.cuenta, s.final)
        lineas_saldo.append((s.cuenta, nit, s.tercero, d, c))
    for nombre, valor in sorted(sin_tercero.items()):
        errores.append(f"«{nombre}» tiene saldo ({valor:,.2f}) y no está en el listado de terceros.")
    total_d = sum((l[3] for l in lineas_saldo), CERO)
    total_c = sum((l[4] for l in lineas_saldo), CERO)
    diferencia = total_d - total_c
    if diferencia:
        avisos.append(f"Los saldos no cuadran por {diferencia:,.2f}"
                      + (" (es normal si se excluyen ingresos y gastos sin cerrar el ejercicio)." if not incluir_resultados else "."))

    hojas = {c for c in b.cuentas if not any(o != c and o.startswith(c) for o in b.cuentas)}
    resumen = {
        "empresa": b.empresa, "nit": b.nit, "periodo": f"{b.desde} a {b.hasta}", "cuentas": len(b.cuentas),
        "cuentas_movimiento": len(hojas), "terceros_listado": len(terceros),
        "terceros_nuevos": len([t for t in terceros if t["nit"] not in existentes]),
        "lineas_saldo": len(lineas_saldo), "total_debitos": total_d, "total_creditos": total_c,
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
        nits = {t.nit: t for t in Tercero.objects.filter(nit__in={l[1] for l in lineas_saldo if l[1]})}
        lineas = [Linea(cuenta=cuentas[cod], debito=d, credito=c, tercero=nits.get(nit),
                        descripcion=f"Saldo WO{(' · ' + nombre) if nombre else ''}"[:200],
                        documento="SALDO INICIAL" if nit else "", vence=fecha if nit else None)
                  for cod, nit, nombre, d, c in lineas_saldo]
        comp = contabilizar(empresa, fecha, Clase.SALDOS_INICIALES, lineas,
                            f"Saldos iniciales desde World Office al {fecha:%d/%m/%Y}", origen=f"migracion.wo:{fecha:%Y%m%d}",
                            usuario=usuario)
    resumen["registrado"] = {"id": comp.id, "numero": comp.numero}
    return resumen
