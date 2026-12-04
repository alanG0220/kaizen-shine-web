"""
Activos fijos: registro, depreciación mensual en línea recta, venta o retiro, carga inicial desde Excel y cuadre
con la contabilidad.

- La depreciación de un mes es un solo comprobante (clase ACF) con origen «activos.depreciacion:AAAA-MM»; si se
  anula, el mes se puede volver a correr.
- Cuota mensual = (costo − valor residual − lo ya depreciado) / meses que le quedan. El último mes lleva el saldo,
  para que el activo termine exactamente en su valor residual.
- La vida útil sugerida sale de las tasas máximas fiscales del art. 137 del E.T.; el contador la ajusta si la
  política contable (NIIF) dice otra cosa.
- Comprar el activo no se contabiliza aquí: la compra entra por causación o por un comprobante (débito a la 15).
"""
import calendar
import io
from dataclasses import asdict, dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Q, Sum

from empresas.models import CuentaPUC

from . import servicios as S
from .models import CUENTAS_GRUPO, ActivoFijo, Clase, Comprobante, DepreciacionActivo, GrupoActivo, Movimiento

CERO = Decimal("0")
CENTAVO = Decimal("0.01")
ORIGEN_MES = "activos.depreciacion:{:04d}-{:02d}"
ORIGEN_BAJA = "activos.baja:{}"


def _r(v):
    return Decimal(v).quantize(CENTAVO, rounding=ROUND_HALF_UP)


def fin_de_mes(anio, mes):
    return date(anio, mes, calendar.monthrange(anio, mes)[1])


# --------------------------------------------------------------------------- cuentas
def cuenta_de_movimiento(empresa, codigo):
    """La cuenta si acepta movimiento; si tiene auxiliares, la primera auxiliar activa."""
    if not codigo:
        return None
    qs = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=codigo, movimiento=True, activa=True)
    return qs.filter(codigo=codigo).first() or qs.order_by("codigo").first()


def cuentas_sugeridas(empresa, grupo, area=ActivoFijo.Area.ADMINISTRACION):
    activo, dep, gasto, _, anios = CUENTAS_GRUPO[grupo]
    prefijo_gasto = ("5160" if area == ActivoFijo.Area.ADMINISTRACION else "5260") + gasto if gasto else ""
    return {
        "cuenta_activo": cuenta_de_movimiento(empresa, activo) if grupo != GrupoActivo.OTRO else None,
        "cuenta_depreciacion": cuenta_de_movimiento(empresa, dep) if dep and grupo != GrupoActivo.OTRO else None,
        "cuenta_gasto": cuenta_de_movimiento(empresa, prefijo_gasto) if prefijo_gasto else None,
        "vida_util_meses": anios * 12,
    }


def completar(activo):
    """Pone las cuentas y la vida útil sugeridas en lo que el usuario dejó vacío."""
    sug = cuentas_sugeridas(activo.empresa, activo.grupo, activo.area)
    for campo in ("cuenta_activo", "cuenta_depreciacion", "cuenta_gasto"):
        if getattr(activo, f"{campo}_id") is None and sug[campo] is not None:
            setattr(activo, campo, sug[campo])
    if not activo.vida_util_meses and activo.grupo != GrupoActivo.TERRENOS:
        activo.vida_util_meses = sug["vida_util_meses"]
    if not activo.inicio_depreciacion:
        activo.inicio_depreciacion = activo.fecha_compra
    return activo


def validar(activo):
    errores = {}
    e = activo.empresa_id
    for campo in ("cuenta_activo", "cuenta_depreciacion", "cuenta_gasto"):
        c = getattr(activo, campo)
        if c is not None and c.empresa_id != e:
            errores[campo] = "La cuenta no es de esta empresa."
    if activo.cuenta_activo_id:
        codigo = activo.cuenta_activo.codigo
        if codigo.startswith(("1592", "1596")):
            errores["cuenta_activo"] = "La 1592 es la depreciación acumulada, no la cuenta del activo."
        elif not codigo.startswith("15"):
            errores["cuenta_activo"] = "El activo va en una cuenta de propiedades, planta y equipo (15)."
    if activo.cuenta_depreciacion_id and not activo.cuenta_depreciacion.codigo.startswith("1592"):
        errores["cuenta_depreciacion"] = "La depreciación acumulada va en la 1592."
    if activo.cuenta_gasto_id and not activo.cuenta_gasto.codigo.startswith(("5160", "5260", "7")):
        errores["cuenta_gasto"] = "El gasto de depreciación va en la 5160, la 5260 o en costos (7)."
    if activo.vida_util_meses and (activo.cuenta_depreciacion_id is None or activo.cuenta_gasto_id is None):
        errores["cuenta_gasto"] = ("Faltan la cuenta de depreciación (1592) o la de gasto (5160/5260): créelas o "
                                   "actívelas en el plan de cuentas.")
    if activo.costo is None or activo.costo <= 0:
        errores["costo"] = "El costo debe ser mayor que cero."
    elif activo.valor_residual < 0 or activo.valor_residual >= activo.costo:
        errores["valor_residual"] = "El valor residual debe ser menor que el costo."
    elif activo.depreciacion_inicial < 0 or activo.depreciacion_inicial > activo.costo - activo.valor_residual:
        errores["depreciacion_inicial"] = "La depreciación acumulada no puede pasar del costo menos el residual."
    if activo.meses_depreciados_inicial > activo.vida_util_meses:
        errores["meses_depreciados_inicial"] = "No puede haber más meses depreciados que la vida útil."
    if activo.grupo == GrupoActivo.TERRENOS and activo.vida_util_meses:
        errores["vida_util_meses"] = "Los terrenos no se deprecian."
    if activo.inicio_depreciacion and activo.fecha_compra and activo.inicio_depreciacion < activo.fecha_compra.replace(day=1):
        errores["inicio_depreciacion"] = "No se puede depreciar antes del mes de compra."
    return errores


# --------------------------------------------------------------------------- saldos del activo
def depreciado(activo):
    hecho = activo.depreciaciones.aggregate(v=Sum("valor"))["v"] or CERO
    return activo.depreciacion_inicial + hecho


def meses_corridos(activo):
    return activo.meses_depreciados_inicial + activo.depreciaciones.count()


def estado_de(activo):
    dep = depreciado(activo)
    return {
        "depreciado": dep,
        "valor_en_libros": activo.costo - dep,
        "por_depreciar": activo.costo - activo.valor_residual - dep,
        "meses_restantes": max(activo.vida_util_meses - meses_corridos(activo), 0),
    }


def cuota(activo):
    """Lo que se deprecia el próximo mes."""
    if not activo.vida_util_meses or activo.estado != ActivoFijo.Estado.ACTIVO:
        return CERO
    e = estado_de(activo)
    if e["por_depreciar"] <= 0 or e["meses_restantes"] <= 0:
        return CERO
    if e["meses_restantes"] == 1:
        return e["por_depreciar"]
    return min(_r(e["por_depreciar"] / e["meses_restantes"]), e["por_depreciar"])


# --------------------------------------------------------------------------- depreciación del mes
def _limpiar_anulados(empresa, anio, mes):
    DepreciacionActivo.objects.filter(activo__empresa=empresa, anio=anio, mes=mes,
                                      comprobante__estado=Comprobante.Estado.ANULADO).delete()


@transaction.atomic
def depreciar_mes(empresa, anio, mes, usuario=None, registrar=False):
    """Calcula (y con registrar, contabiliza) la depreciación de todos los activos en uso para el mes."""
    _limpiar_anulados(empresa, anio, mes)
    origen = ORIGEN_MES.format(anio, mes)
    if Comprobante.objects.filter(empresa=empresa, origen=origen, estado=Comprobante.Estado.CONTABILIZADO).exists():
        raise S.ErrorContable(f"La depreciación de {mes:02d}/{anio} ya está contabilizada. Para corregirla, anule ese "
                              "comprobante y vuelva a correrla.")
    corte = fin_de_mes(anio, mes)
    activos = (ActivoFijo.objects.filter(empresa=empresa, estado=ActivoFijo.Estado.ACTIVO, vida_util_meses__gt=0,
                                         inicio_depreciacion__lte=corte)
               .select_related("cuenta_depreciacion", "cuenta_gasto", "centro_costo").order_by("codigo"))
    detalle, faltan, posteriores = [], [], []
    for a in activos:
        if a.depreciaciones.filter(Q(anio__gt=anio) | Q(anio=anio, mes__gt=mes)).exists():
            posteriores.append(a.codigo)
            continue
        if a.depreciaciones.filter(anio=anio, mes=mes).exists():
            continue
        valor = cuota(a)
        if valor <= 0:
            continue
        if a.cuenta_gasto is None or a.cuenta_depreciacion is None:
            faltan.append(f"{a.codigo} {a.nombre}")
            continue
        detalle.append((a, valor))
    if posteriores:
        raise S.ErrorContable(f"Ya hay meses posteriores depreciados para: {', '.join(posteriores[:10])}. "
                              "La depreciación se corre mes a mes, en orden.")
    if faltan:
        raise S.ErrorContable("Faltan las cuentas de depreciación o de gasto en: " + "; ".join(faltan[:10]))
    total = sum((v for _, v in detalle), CERO)
    r = {"anio": anio, "mes": mes, "fecha": corte, "total": total, "registrado": False, "comprobante": None,
         "activos": [{"id": a.id, "codigo": a.codigo, "nombre": a.nombre, "valor": v,
                      "cuenta_gasto": a.cuenta_gasto.codigo, "cuenta_depreciacion": a.cuenta_depreciacion.codigo}
                     for a, v in detalle]}
    if not registrar or not detalle:
        return r
    # Un débito por cuenta de gasto y centro de costo, un crédito por cuenta de depreciación
    debitos, creditos = {}, {}
    for a, v in detalle:
        k = (a.cuenta_gasto, a.centro_costo)
        debitos[k] = debitos.get(k, CERO) + v
        creditos[a.cuenta_depreciacion] = creditos.get(a.cuenta_depreciacion, CERO) + v
    lineas = [S.Linea(cuenta=c, debito=v, centro_costo=cc, descripcion=f"Depreciación {mes:02d}/{anio}")
              for (c, cc), v in sorted(debitos.items(), key=lambda x: x[0][0].codigo)]
    lineas += [S.Linea(cuenta=c, credito=v, descripcion=f"Depreciación acumulada {mes:02d}/{anio}")
               for c, v in sorted(creditos.items(), key=lambda x: x[0].codigo)]
    comp = S.contabilizar(empresa, corte, Clase.ACTIVOS, lineas, f"Depreciación de activos fijos {mes:02d}/{anio}",
                          origen=origen, usuario=usuario)
    DepreciacionActivo.objects.bulk_create([DepreciacionActivo(activo=a, anio=anio, mes=mes, valor=v, comprobante=comp)
                                            for a, v in detalle])
    r.update(registrado=True, comprobante={"id": comp.id, "numero": f"{comp.clase}-{comp.numero}"})
    return r


# --------------------------------------------------------------------------- venta o retiro
@transaction.atomic
def dar_de_baja(activo, fecha, motivo, precio=CERO, contrapartida=None, tercero=None, usuario=None, nota=""):
    """
    Venta: débito a la contrapartida (caja, bancos o cuenta por cobrar) por el precio, débito a la depreciación
    acumulada y crédito al costo; la diferencia va a utilidad (4245) o pérdida (531015).
    Retiro: la depreciación acumulada y el valor en libros (531030) contra el costo.
    El IVA de la venta, si aplica, se factura aparte.
    """
    a = ActivoFijo.objects.select_for_update().get(pk=activo.pk)
    if a.estado != ActivoFijo.Estado.ACTIVO:
        raise S.ErrorContable("El activo ya fue vendido o dado de baja.")
    if fecha < a.fecha_compra:
        raise S.ErrorContable("La fecha de baja es anterior a la compra.")
    ultima = a.depreciaciones.order_by("-anio", "-mes").first()
    if ultima and (ultima.anio, ultima.mes) > (fecha.year, fecha.month):
        raise S.ErrorContable(f"El activo tiene depreciación de {ultima.mes:02d}/{ultima.anio}, posterior a la baja.")
    vender = motivo == ActivoFijo.Estado.VENDIDO
    precio = Decimal(precio or 0)
    if vender and (precio <= 0 or contrapartida is None):
        raise S.ErrorContable("Para registrar la venta indique el precio y la cuenta donde entra el dinero o la cuenta por cobrar.")
    if contrapartida is not None and contrapartida.empresa_id != a.empresa_id:
        raise S.ErrorContable("La cuenta de contrapartida no es de esta empresa.")
    e = a.empresa
    acumulada = depreciado(a)
    libros = a.costo - acumulada
    desc = f"{'Venta' if vender else 'Retiro'} de {a.codigo} {a.nombre}" + (f": {nota}" if nota else "")
    lineas = []
    if acumulada > 0:
        if a.cuenta_depreciacion is None:
            raise S.ErrorContable("El activo no tiene cuenta de depreciación acumulada.")
        lineas.append(S.Linea(cuenta=a.cuenta_depreciacion, debito=acumulada, descripcion=desc))
    lineas.append(S.Linea(cuenta=a.cuenta_activo, credito=a.costo, descripcion=desc))
    if vender:
        lineas.append(S.Linea(cuenta=contrapartida, debito=precio, tercero=tercero, descripcion=desc))
        diferencia = precio - libros
        if diferencia > 0:
            cuenta = cuenta_de_movimiento(e, CUENTAS_GRUPO[a.grupo][3]) or cuenta_de_movimiento(e, "4245")
            lineas.append(S.Linea(cuenta=cuenta, credito=diferencia, tercero=tercero, descripcion=f"Utilidad: {desc}"))
        elif diferencia < 0:
            lineas.append(S.Linea(cuenta=cuenta_de_movimiento(e, "531015"), debito=-diferencia, descripcion=f"Pérdida: {desc}"))
    elif libros > 0:
        lineas.append(S.Linea(cuenta=cuenta_de_movimiento(e, "531030"), debito=libros, descripcion=f"Valor en libros: {desc}"))
    comp = S.contabilizar(e, fecha, Clase.ACTIVOS, lineas, desc, origen=ORIGEN_BAJA.format(a.id), usuario=usuario)
    a.estado, a.fecha_baja, a.comprobante_baja = motivo, fecha, comp
    a.save(update_fields=["estado", "fecha_baja", "comprobante_baja"])
    return comp


def al_anular(comprobante):
    """Lo llama la anulación: un mes anulado se puede volver a correr; una baja anulada devuelve el activo a uso."""
    if comprobante.origen.startswith("activos.depreciacion:"):
        DepreciacionActivo.objects.filter(comprobante=comprobante).delete()
    elif comprobante.origen.startswith("activos.baja:"):
        ActivoFijo.objects.filter(comprobante_baja=comprobante).update(
            estado=ActivoFijo.Estado.ACTIVO, fecha_baja=None, comprobante_baja=None)


# --------------------------------------------------------------------------- cuadre con la contabilidad
def cuadre(empresa, corte):
    """Costo y depreciación acumulada del registro de activos contra el saldo de cada cuenta en el libro."""
    activos = ActivoFijo.objects.filter(empresa=empresa).exclude(fecha_compra__gt=corte).exclude(
        fecha_baja__isnull=False, fecha_baja__lte=corte).select_related("cuenta_activo", "cuenta_depreciacion")
    registro = {}
    for a in activos:
        registro.setdefault(a.cuenta_activo.codigo, [a.cuenta_activo.nombre, CERO])[1] += a.costo
        hecho = a.depreciaciones.filter(Q(anio__lt=corte.year) | Q(anio=corte.year, mes__lte=corte.month)).aggregate(
            v=Sum("valor"))["v"] or CERO
        dep = a.depreciacion_inicial + hecho
        if dep and a.cuenta_depreciacion_id:
            registro.setdefault(a.cuenta_depreciacion.codigo, [a.cuenta_depreciacion.nombre, CERO])[1] -= dep
    libro = {}
    for m in (Movimiento.objects.filter(comprobante__empresa=empresa, comprobante__fecha__lte=corte,
                                        cuenta__codigo__startswith="15").exclude(cuenta__codigo__startswith="1596")
              .values("cuenta__codigo", "cuenta__nombre").annotate(d=Sum("debito"), c=Sum("credito"))):
        libro[m["cuenta__codigo"]] = [m["cuenta__nombre"], (m["d"] or CERO) - (m["c"] or CERO)]
    filas = []
    for codigo in sorted(set(registro) | set(libro)):
        nombre = (registro.get(codigo) or libro.get(codigo))[0]
        r = registro.get(codigo, [nombre, CERO])[1]
        l = libro.get(codigo, [nombre, CERO])[1]
        if r or l:
            filas.append({"cuenta": codigo, "nombre": nombre, "registro": r, "contabilidad": l, "diferencia": l - r})
    return {"corte": corte, "filas": filas, "cuadra": all(f["diferencia"] == 0 for f in filas)}


# --------------------------------------------------------------------------- carga desde Excel
COLUMNAS = {
    "codigo": ("CODIGO", "PLACA", "CODIGO O PLACA", "REFERENCIA"),
    "nombre": ("NOMBRE", "DESCRIPCION", "ACTIVO"),
    "grupo": ("GRUPO", "CLASE", "TIPO"),
    "cuenta": ("CUENTA", "CUENTA ACTIVO", "CUENTA PUC"),
    "fecha": ("FECHA COMPRA", "FECHA DE COMPRA", "FECHA ADQUISICION", "FECHA"),
    "costo": ("COSTO", "VALOR", "COSTO HISTORICO", "VALOR COMPRA"),
    "residual": ("VALOR RESIDUAL", "RESIDUAL"),
    "vida": ("VIDA UTIL MESES", "VIDA UTIL (MESES)", "VIDA UTIL"),
    "dep": ("DEPRECIACION ACUMULADA", "DEP ACUMULADA", "DEPRECIACION"),
    "meses": ("MESES DEPRECIADOS", "MESES"),
    "area": ("AREA", "GASTO DE"),
    "ubicacion": ("UBICACION", "RESPONSABLE", "UBICACION O RESPONSABLE"),
    "serie": ("SERIE", "MARCA", "SERIE / MARCA / MODELO"),
}


@dataclass
class ResultadoCarga:
    creados: list = field(default_factory=list)
    errores: list = field(default_factory=list)
    total_costo: Decimal = CERO
    total_depreciacion: Decimal = CERO

    def dict(self):
        return asdict(self)


def plantilla():
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Activos"
    ws.append(["Código", "Nombre", "Grupo", "Cuenta", "Fecha compra", "Costo", "Valor residual", "Vida útil meses",
               "Depreciación acumulada", "Meses depreciados", "Área", "Ubicación", "Serie"])
    ws.append(["AF-001", "Horno industrial ficticio", "Equipo de hoteles y restaurantes", "", date(2025, 3, 1), 12000000, 0,
               120, 1800000, 18, "Administración", "Cocina", "Marca X"])
    ws.append(["AF-002", "Portátil ficticio", "Equipo de computación y comunicación", "152805", date(2026, 6, 15), 3500000, 0,
               "", 0, 0, "Ventas", "Caja", ""])
    for col, ancho in zip("ABCDEFGHIJKLM", (10, 32, 34, 10, 13, 13, 13, 15, 22, 18, 15, 16, 16)):
        ws.column_dimensions[col].width = ancho
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def _norm(v):
    from inventario.recetas import normalizar

    return normalizar(v).replace("(", "").replace(")", "").strip()


def _dec(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    t = str(v).replace("$", "").replace(" ", "")
    if "," in t:  # formato colombiano: 1.234.567,89
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1 or (t.count(".") == 1 and len(t.split(".")[1]) == 3):
        t = t.replace(".", "")  # 1.234.567 o 12.000
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def _fecha(v):
    from datetime import datetime

    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(str(v).strip(), formato).date()
        except (ValueError, TypeError):
            continue
    return None


def _grupo(texto, cuenta):
    t = _norm(texto)
    if t:
        for g in GrupoActivo:
            if t in (g.value, _norm(g.label), _norm(g.label.split(" (")[0])):
                return g.value
        for g in GrupoActivo:
            if t and t in _norm(g.label):
                return g.value
    if cuenta:
        for g, (prefijo, *_resto) in CUENTAS_GRUPO.items():
            if g != GrupoActivo.OTRO and str(cuenta).startswith(prefijo):
                return g
    return None


@transaction.atomic
def importar(archivo, empresa, registrar=False):
    """Carga inicial del registro de activos (p. ej. desde World Office). No contabiliza: el saldo de las cuentas 15
    y 1592 ya entra con los saldos iniciales; después se revisa el cuadre."""
    import openpyxl

    r = ResultadoCarga()
    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    filas = [list(f) for f in wb.worksheets[0].iter_rows(values_only=True)]
    idx, inicio = None, 0
    for i, f in enumerate(filas[:15]):
        titulos = [_norm(x) for x in f]
        cand = {}
        for clave, nombres in COLUMNAS.items():
            for j, t in enumerate(titulos):
                if t in {_norm(n) for n in nombres}:
                    cand.setdefault(clave, j)
        if {"nombre", "costo", "fecha"} <= cand.keys():
            idx, inicio = cand, i + 1
            break
    if idx is None:
        r.errores.append("No encontré los encabezados: la hoja debe tener al menos Nombre, Fecha compra y Costo. "
                         "Descargue la plantilla.")
        return r
    existentes = set(ActivoFijo.objects.filter(empresa=empresa).values_list("codigo", flat=True))
    vistos = set()
    for n, f in enumerate(filas[inicio:], start=inicio + 1):
        f = list(f) + [None] * 15
        val = lambda k: f[idx[k]] if k in idx else None  # noqa: E731
        nombre = " ".join(str(val("nombre") or "").split())
        if not nombre:
            continue
        codigo = str(val("codigo") or "").strip()[:30] or f"AF-{n:04d}"
        if codigo in existentes or codigo in vistos:
            r.errores.append(f"Fila {n} ({nombre}): el código {codigo} ya existe.")
            continue
        vistos.add(codigo)
        cuenta_txt = str(val("cuenta") or "").strip().split(" ")[0]
        grupo = _grupo(val("grupo"), cuenta_txt)
        fecha, costo = _fecha(val("fecha")), _dec(val("costo"))
        if grupo is None:
            r.errores.append(f"Fila {n} ({nombre}): no reconozco el grupo «{val('grupo') or ''}» ni la cuenta.")
            continue
        if fecha is None or costo is None:
            r.errores.append(f"Fila {n} ({nombre}): falta la fecha de compra o el costo.")
            continue
        area = ActivoFijo.Area.VENTAS if _norm(val("area")).startswith("VENTA") else ActivoFijo.Area.ADMINISTRACION
        vida = _dec(val("vida"))
        a = ActivoFijo(empresa=empresa, codigo=codigo, nombre=nombre[:150], grupo=grupo, area=area,
                       fecha_compra=fecha, inicio_depreciacion=fecha, costo=costo,
                       valor_residual=_dec(val("residual")) or CERO, vida_util_meses=int(vida or 0),
                       depreciacion_inicial=_dec(val("dep")) or CERO, meses_depreciados_inicial=int(_dec(val("meses")) or 0),
                       ubicacion=str(val("ubicacion") or "")[:120], serie=str(val("serie") or "")[:120])
        if cuenta_txt:
            a.cuenta_activo = cuenta_de_movimiento(empresa, cuenta_txt)
            if a.cuenta_activo is None:
                r.errores.append(f"Fila {n} ({nombre}): la cuenta {cuenta_txt} no existe o no está activa.")
                continue
        completar(a)
        if a.cuenta_activo_id is None:
            r.errores.append(f"Fila {n} ({nombre}): falta la cuenta del activo en el plan de cuentas.")
            continue
        errores = validar(a)
        if errores:
            r.errores.append(f"Fila {n} ({nombre}): " + " ".join(errores.values()))
            continue
        r.creados.append(f"{codigo} {nombre}")
        r.total_costo += costo
        r.total_depreciacion += a.depreciacion_inicial
        if registrar:
            a.save()
    if r.errores and registrar:
        transaction.set_rollback(True)
        r.creados = []
    return r


def resumen(empresa):
    t = ActivoFijo.objects.filter(empresa=empresa).aggregate(
        n=Count("id"), en_uso=Count("id", filter=Q(estado=ActivoFijo.Estado.ACTIVO)),
        costo=Sum("costo", filter=Q(estado=ActivoFijo.Estado.ACTIVO)))
    return {"activos": t["n"], "en_uso": t["en_uso"], "costo_en_uso": t["costo"] or CERO}
