"""
Archivos planos de pago para los bancos (dispersión a proveedores), parametrizables por empresa.

Un formato (FormatoArchivoPago) tiene registros de encabezado, detalle (uno por beneficiario) y pie. Cada registro es
una lista de campos; cada campo toma un dato de CAMPOS, lo convierte según FORMATOS y, en ancho fijo, lo ajusta al
largo con el relleno y la alineación indicados. Así cada banco se configura con su especificación oficial sin
programar: las plantillas de Kaizen son puntos de partida y deben validarse con el instructivo del banco.
"""

import unicodedata
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

CERO = Decimal("0")

# Datos disponibles: (descripción, nivel) — nivel "lote" sirve en encabezado y pie; "pago" solo en el detalle.
CAMPOS = {
    "fijo": ("Texto fijo (use «valor»)", "lote"),
    "nit_empresa": ("NIT de la empresa sin DV", "lote"),
    "dv_empresa": ("DV de la empresa", "lote"),
    "nombre_empresa": ("Razón social de la empresa", "lote"),
    "cuenta_origen": ("Cuenta de la empresa", "lote"),
    "tipo_cuenta_origen": ("Tipo de cuenta de la empresa (código del banco)", "lote"),
    "fecha_pago": ("Fecha de aplicación del pago", "lote"),
    "fecha_hoy": ("Fecha de generación", "lote"),
    "secuencia_lote": ("Número del lote del día", "lote"),
    "cantidad_registros": ("Cantidad de pagos", "lote"),
    "valor_total": ("Valor total del lote", "lote"),
    "descripcion_lote": ("Descripción del lote", "lote"),
    "consecutivo": ("Consecutivo del pago (1, 2, 3…)", "pago"),
    "nit_beneficiario": ("Documento del beneficiario sin DV", "pago"),
    "dv_beneficiario": ("DV del beneficiario", "pago"),
    "tipo_documento_beneficiario": ("Tipo de documento (1 CC, 3 NIT…, ver códigos)", "pago"),
    "nombre_beneficiario": ("Nombre del beneficiario", "pago"),
    "banco_beneficiario": ("Código ACH del banco del beneficiario", "pago"),
    "cuenta_beneficiario": ("Cuenta del beneficiario", "pago"),
    "tipo_cuenta_beneficiario": ("Tipo de cuenta del beneficiario (código del banco)", "pago"),
    "valor": ("Valor a pagar", "pago"),
    "referencia": ("Referencia (facturas que se pagan)", "pago"),
    "correo_beneficiario": ("Correo del beneficiario", "pago"),
}
FORMATOS = {
    "": "Tal cual", "AAAAMMDD": "Fecha AAAAMMDD", "DDMMAAAA": "Fecha DDMMAAAA", "AAMMDD": "Fecha AAMMDD",
    "AAAA-MM-DD": "Fecha AAAA-MM-DD", "DD/MM/AAAA": "Fecha DD/MM/AAAA", "entero": "Valor sin decimales",
    "centavos": "Valor con 2 decimales implícitos (1234,50 → 123450)", "decimal": "Valor con punto decimal (1234.50)",
    "mayusculas": "Texto en mayúsculas sin tildes", "solo_numeros": "Solo dígitos",
}
FECHAS = {"AAAAMMDD": "%Y%m%d", "DDMMAAAA": "%d%m%Y", "AAMMDD": "%y%m%d", "AAAA-MM-DD": "%Y-%m-%d", "DD/MM/AAAA": "%d/%m/%Y"}
TIPO_DOCUMENTO = {"CC": "1", "CE": "2", "NIT": "3", "TI": "4", "PA": "5"}  # códigos habituales; el formato puede cambiarlos

# Plantillas de partida (genéricas: confirme con el instructivo del banco antes de usarlas).
PLANTILLAS = {
    "generico_csv": {
        "nombre": "Genérico CSV (pagos a terceros)", "tipo": "DEL", "separador": ";", "extension": "csv",
        "encabezado": [{"campo": "fijo", "valor": "DOCUMENTO"}, {"campo": "fijo", "valor": "NOMBRE"},
                       {"campo": "fijo", "valor": "BANCO"}, {"campo": "fijo", "valor": "TIPO CUENTA"},
                       {"campo": "fijo", "valor": "CUENTA"}, {"campo": "fijo", "valor": "VALOR"},
                       {"campo": "fijo", "valor": "REFERENCIA"}, {"campo": "fijo", "valor": "CORREO"}],
        "detalle": [{"campo": "nit_beneficiario"}, {"campo": "nombre_beneficiario", "formato": "mayusculas"},
                    {"campo": "banco_beneficiario"}, {"campo": "tipo_cuenta_beneficiario"}, {"campo": "cuenta_beneficiario"},
                    {"campo": "valor", "formato": "entero"}, {"campo": "referencia"}, {"campo": "correo_beneficiario"}],
        "pie": [], "codigos_tipo_cuenta": {"AHO": "AHORROS", "CTE": "CORRIENTE", "DEP": "DEPOSITO"},
    },
    "ancho_fijo_base": {
        "nombre": "Ancho fijo (base para configurar)", "tipo": "FIJ", "extension": "txt",
        "encabezado": [{"campo": "fijo", "valor": "1", "largo": 1}, {"campo": "nit_empresa", "largo": 15, "alinear": "der", "relleno": "0"},
                       {"campo": "nombre_empresa", "largo": 30, "formato": "mayusculas"},
                       {"campo": "fecha_pago", "largo": 8, "formato": "AAAAMMDD"},
                       {"campo": "cantidad_registros", "largo": 6, "alinear": "der", "relleno": "0"},
                       {"campo": "valor_total", "largo": 17, "alinear": "der", "relleno": "0", "formato": "centavos"},
                       {"campo": "cuenta_origen", "largo": 17, "alinear": "der", "relleno": "0"},
                       {"campo": "tipo_cuenta_origen", "largo": 2}],
        "detalle": [{"campo": "fijo", "valor": "6", "largo": 1},
                    {"campo": "nit_beneficiario", "largo": 15, "alinear": "der", "relleno": "0"},
                    {"campo": "nombre_beneficiario", "largo": 30, "formato": "mayusculas"},
                    {"campo": "banco_beneficiario", "largo": 9, "alinear": "der", "relleno": "0"},
                    {"campo": "cuenta_beneficiario", "largo": 17, "alinear": "der", "relleno": "0", "formato": "solo_numeros"},
                    {"campo": "tipo_cuenta_beneficiario", "largo": 2},
                    {"campo": "valor", "largo": 17, "alinear": "der", "relleno": "0", "formato": "centavos"},
                    {"campo": "referencia", "largo": 21}],
        "pie": [], "codigos_tipo_cuenta": {"AHO": "37", "CTE": "27", "DEP": "37"},
    },
}

# Bancos con su código ACH (sugerencia al registrar la cuenta del tercero; se puede corregir a mano).
BANCOS = [("BANCOLOMBIA", "1007"), ("BANCO DE BOGOTA", "1001"), ("BANCO POPULAR", "1002"), ("BANCO DE OCCIDENTE", "1023"),
          ("DAVIVIENDA", "1051"), ("BBVA", "1013"), ("BANCO AV VILLAS", "1052"), ("BANCO CAJA SOCIAL", "1032"),
          ("ITAU", "1006"), ("SCOTIABANK COLPATRIA", "1019"), ("BANCO AGRARIO", "1040"), ("GNB SUDAMERIS", "1012"),
          ("BANCO FALABELLA", "1062"), ("BANCO PICHINCHA", "1060"), ("BANCOOMEVA", "1061"), ("BANCO FINANDINA", "1063"),
          ("NEQUI", "1507"), ("DAVIPLATA", "1551")]


class ErrorArchivo(Exception):
    pass


def _limpio(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode()
    return " ".join(t.replace(";", " ").replace(",", " ").split())


def _convertir(v, formato):
    if isinstance(v, date):
        return v.strftime(FECHAS.get(formato, "%Y%m%d"))
    if isinstance(v, Decimal):
        if formato == "centavos":
            return str(int((v * 100).quantize(Decimal("1"), ROUND_HALF_UP)))
        if formato == "decimal":
            return f"{v.quantize(Decimal('0.01'), ROUND_HALF_UP)}"
        return str(int(v.quantize(Decimal("1"), ROUND_HALF_UP)))
    v = _limpio(v)
    if formato == "mayusculas":
        return v.upper()
    if formato == "solo_numeros":
        return "".join(ch for ch in v if ch.isdigit())
    return v


def _campo(spec, datos, fijo_ancho):
    nombre = spec.get("campo", "fijo")
    if nombre not in CAMPOS:
        raise ErrorArchivo(f"Campo desconocido en el formato: {nombre}.")
    v = spec.get("valor", "") if nombre == "fijo" else datos.get(nombre, "")
    v = _convertir(v, spec.get("formato", ""))
    if not fijo_ancho:
        return v
    largo = int(spec.get("largo") or 0)
    if largo <= 0:
        raise ErrorArchivo(f"En ancho fijo cada campo necesita su largo ({nombre}).")
    relleno = (spec.get("relleno") or " ")[:1]
    if len(v) > largo:  # los números no se recortan: un valor que no cabe es un error, no un pago menor
        if nombre in ("valor", "valor_total", "cuenta_beneficiario", "cuenta_origen", "nit_beneficiario", "nit_empresa"):
            raise ErrorArchivo(f"«{v}» no cabe en {largo} posiciones ({CAMPOS[nombre][0]}).")
        v = v[:largo]
    return v.rjust(largo, relleno) if spec.get("alinear") == "der" else v.ljust(largo, relleno)


def _registro(campos, datos, formato):
    fijo = formato.tipo == "FIJ"
    partes = [_campo(c, datos, fijo) for c in campos]
    return "".join(partes) if fijo else (formato.separador or ",").join(partes)


def generar(formato, empresa, pagos, fecha_pago, secuencia=1, descripcion="PAGO PROVEEDORES"):
    """pagos: [{"tercero": Tercero, "cuenta": CuentaBancariaTercero, "valor": Decimal, "referencia": str}].
    Devuelve (bytes del archivo, nombre sugerido)."""
    if not pagos:
        raise ErrorArchivo("No hay pagos para el archivo.")
    if not formato.detalle:
        raise ErrorArchivo("El formato no tiene definido el registro de detalle.")
    codigos = formato.codigos_tipo_cuenta or {}
    total = sum((p["valor"] for p in pagos), CERO)
    lote = {"nit_empresa": empresa.nit, "dv_empresa": getattr(empresa, "dv", "") or "", "nombre_empresa": empresa.razon_social,
            "cuenta_origen": formato.cuenta_origen, "tipo_cuenta_origen": codigos.get(formato.tipo_cuenta_origen, formato.tipo_cuenta_origen),
            "fecha_pago": fecha_pago, "fecha_hoy": date.today(), "secuencia_lote": str(secuencia),
            "cantidad_registros": str(len(pagos)), "valor_total": total, "descripcion_lote": descripcion}
    lineas = []
    if formato.encabezado:
        lineas.append(_registro(formato.encabezado, lote, formato))
    for i, p in enumerate(pagos, start=1):
        t, c = p["tercero"], p["cuenta"]
        if p["valor"] <= 0:
            raise ErrorArchivo(f"El pago a {t.nombre} no tiene valor.")
        datos = {**lote, "consecutivo": str(i), "nit_beneficiario": t.nit, "dv_beneficiario": t.dv,
                 "tipo_documento_beneficiario": TIPO_DOCUMENTO["NIT" if t.dv else "CC"], "nombre_beneficiario": t.nombre,
                 "banco_beneficiario": c.codigo_banco, "cuenta_beneficiario": c.numero,
                 "tipo_cuenta_beneficiario": codigos.get(c.tipo, c.tipo), "valor": p["valor"],
                 "referencia": p.get("referencia", ""), "correo_beneficiario": c.correo}
        lineas.append(_registro(formato.detalle, datos, formato))
    if formato.pie:
        lineas.append(_registro(formato.pie, lote, formato))
    fin = "\r\n" if formato.fin_de_linea == "CRLF" else "\n"
    contenido = fin.join(lineas) + fin
    nombre = f"pagos-{_limpio(formato.nombre).replace(' ', '-').lower()}-{fecha_pago:%Y%m%d}.{formato.extension or 'txt'}"
    return contenido.encode("latin-1", "replace"), nombre
