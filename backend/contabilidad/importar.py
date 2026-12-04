"""Arranque de una empresa en Kaizen: plan de cuentas y saldos iniciales desde Excel (exportados de SIIGO / WO)."""
from decimal import Decimal, InvalidOperation

from empresas.models import CuentaPUC
from terceros.models import Tercero

from .models import Clase
from .servicios import ErrorContable, Linea, contabilizar


def _filas(archivo):
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    return [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _num(v):
    if v in (None, ""):
        return Decimal("0")
    try:
        return Decimal(str(v).replace(",", "")).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise ErrorContable(f"Valor no numérico: «{v}».")


def _sin_encabezado(filas):
    # Se salta la primera fila si no empieza por un código numérico (encabezados)
    return [f for i, f in enumerate(filas) if f and any(x not in (None, "") for x in f)
            and not (i == 0 and not _txt(f[0]).isdigit())]


def plan_de_cuentas(empresa, archivo):
    """
    Columnas: código, nombre[, acepta movimiento (sí/no)]. Si no se indica, acepta movimiento la cuenta
    que no tiene subcuentas en el archivo. Crea las nuevas y actualiza el nombre de las existentes.
    """
    filas = [(_txt(f[0]), _txt(f[1]) if len(f) > 1 else "", _txt(f[2]).lower() if len(f) > 2 else "")
             for f in _sin_encabezado(_filas(archivo))]
    errores = [f"Fila con código no numérico: «{c}»." for c, _, _ in filas if not c.isdigit()]
    if errores:
        raise ErrorContable(" ".join(errores[:5]))
    from empresas.models import CuentaPUCBase
    from empresas.puc import ajustar_movimiento

    estandar = set(CuentaPUCBase.objects.values_list("codigo", flat=True))
    codigos = {c for c, _, _ in filas}
    creadas = actualizadas = 0
    for codigo, nombre, mov in filas:
        if codigo in estandar and CuentaPUC.objects.filter(empresa=empresa, codigo=codigo).exists():
            continue  # los niveles 1 a 6 del PUC comercial conservan el nombre común a todas las empresas
        tiene_hijas = any(o != codigo and o.startswith(codigo) for o in codigos)
        movimiento = mov in ("si", "sí", "s", "1", "x", "true") if mov else not tiene_hijas
        cuenta, creada = CuentaPUC.objects.get_or_create(empresa=empresa, codigo=codigo,
                                                         defaults={"nombre": nombre or codigo, "movimiento": movimiento})
        if creada:
            creadas += 1
        elif nombre and (cuenta.nombre != nombre or cuenta.movimiento != movimiento):
            cuenta.nombre, cuenta.movimiento = nombre, movimiento
            cuenta.save(update_fields=["nombre", "movimiento"])
            actualizadas += 1
    if creadas:
        ajustar_movimiento(empresa)
    return {"creadas": creadas, "actualizadas": actualizadas, "total": len(filas)}


def saldos_iniciales(empresa, archivo, fecha, usuario=None):
    """
    Columnas: código de cuenta, NIT del tercero (opcional), débito, crédito[, descripción].
    Registra un comprobante de saldos iniciales cuadrado; si algo falla no registra nada.
    """
    cuentas = {c.codigo: c for c in CuentaPUC.objects.filter(empresa=empresa)}
    lineas, errores = [], []
    for n, f in enumerate(_sin_encabezado(_filas(archivo)), 1):
        f = (f + [None] * 5)[:5]
        codigo, nit = _txt(f[0]), _txt(f[1]).split("-")[0].replace(".", "")
        cuenta = cuentas.get(codigo)
        if cuenta is None:
            errores.append(f"Fila {n}: la cuenta {codigo} no está en el plan de cuentas.")
            continue
        tercero = None
        if nit:
            tercero = Tercero.objects.filter(nit=nit).first()
            if tercero is None:
                errores.append(f"Fila {n}: el tercero {nit} no existe; créelo primero.")
                continue
        d, c = _num(f[2]), _num(f[3])
        if d and c:  # una fila con ambos se deja por el neto
            d, c = (d - c, Decimal("0")) if d > c else (Decimal("0"), c - d)
        if d or c:
            lineas.append(Linea(cuenta=cuenta, debito=d, credito=c, tercero=tercero, descripcion=_txt(f[4]) or "Saldo inicial"))
    if errores:
        raise ErrorContable(" ".join(errores[:8]) + (f" Y {len(errores) - 8} más." if len(errores) > 8 else ""))
    return contabilizar(empresa, fecha, Clase.SALDOS_INICIALES, lineas, f"Saldos iniciales a {fecha:%d/%m/%Y}", usuario=usuario)
