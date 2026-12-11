"""
Clasificación ABC y toma física del inventario.

ABC (Pareto) por el costo de lo que sale del inventario en el periodo (ventas, consumo en producción y ensambles):
A = los productos que suman el primer 80 %, B = el siguiente 15 %, C = el resto y lo que no se movió.
La clase define cada cuánto se cuenta: A cada mes, B cada trimestre, C cada semestre (conteo cíclico).

Toma física: se congela el teórico del kárdex, se cuenta a ciegas (quien cuenta no ve el teórico), el contador
revisa las diferencias y al aplicarla se ajusta el kárdex (origen «Ajuste por conteo») al costo promedio y se
contabiliza: faltantes al gasto y sobrantes al ingreso. Una toma aplicada no se modifica.
"""
from collections import defaultdict
from decimal import Decimal
from io import BytesIO

from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from empresas.models import CuentaPUC

from .models import LineaToma, MovimientoInventario, ProductoEmpresa, TomaFisica
from .produccion import ErrorProduccion, cuenta_de, entrada, salida

CERO = Decimal("0")
DOS = Decimal("0.01")
LIMITE_A, LIMITE_B = Decimal("80"), Decimal("95")
FRECUENCIA = {"A": "Cada mes", "B": "Cada trimestre", "C": "Cada semestre"}
SALIDAS = ("VEN", "CPR", "ENS")


class ErrorToma(Exception):
    pass


# ====================================================================== ABC
def clasificacion_abc(empresa, desde, hasta):
    from datetime import datetime, time, timedelta

    tz = timezone.get_current_timezone()
    ini = timezone.make_aware(datetime.combine(desde, time.min), tz)
    fin = timezone.make_aware(datetime.combine(hasta + timedelta(days=1), time.min), tz)
    movs = MovimientoInventario.objects.filter(empresa=empresa)
    salidas = {r["producto_id"]: r for r in movs.filter(fecha__gte=ini, fecha__lt=fin, cantidad__lt=0, origen__in=SALIDAS)
               .values("producto_id").annotate(q=Sum("cantidad"), v=Sum("costo_total"))}
    existencias = {r["producto_id"]: r["q"] or CERO for r in movs.filter(fecha__lt=fin).values("producto_id").annotate(q=Sum("cantidad"))}
    productos = (ProductoEmpresa.objects.filter(empresa=empresa, activo=True, pk__in=set(salidas) | set(existencias))
                 .select_related("producto__grupo", "producto__unidad"))
    total = sum(((s["v"] or CERO) for s in salidas.values()), CERO)
    filas = []
    for p in productos:
        s = salidas.get(p.pk) or {}
        q = existencias.get(p.pk, CERO)
        filas.append({"id": p.pk, "codigo": p.producto.codigo, "producto": p.producto.nombre, "grupo": p.producto.grupo.nombre,
                      "unidad": p.producto.unidad.nombre, "salidas": (s.get("v") or CERO).quantize(DOS),
                      "unidades": (-(s.get("q") or CERO)).quantize(DOS), "existencia": q.quantize(DOS),
                      "valor_existencia": (q * p.costo_promedio).quantize(DOS)})
    filas.sort(key=lambda f: (-f["salidas"], -f["valor_existencia"]))
    acumulado = CERO
    resumen = {c: {"clase": c, "productos": 0, "salidas": CERO, "valor_existencia": CERO, "frecuencia": FRECUENCIA[c]} for c in "ABC"}
    for f in filas:
        part = (f["salidas"] * 100 / total) if total else CERO
        antes = acumulado
        acumulado += part
        f["participacion"], f["acumulado"] = part.quantize(DOS), acumulado.quantize(DOS)
        # el producto que cruza el 80 % todavía es A: es el que completa el grupo
        f["clase"] = "C" if not f["salidas"] else ("A" if antes < LIMITE_A else "B" if antes < LIMITE_B else "C")
        f["sin_movimiento"] = not f["salidas"] and f["existencia"] > 0
        r = resumen[f["clase"]]
        r["productos"] += 1
        r["salidas"] += f["salidas"]
        r["valor_existencia"] += f["valor_existencia"]
    for r in resumen.values():
        r["participacion"] = (r["salidas"] * 100 / total).quantize(DOS) if total else CERO
    return {"desde": desde, "hasta": hasta, "total_salidas": total.quantize(DOS), "resumen": list(resumen.values()), "filas": filas}


# ====================================================================== toma física
def _numero(empresa):
    from empresas.models import Empresa

    Empresa.objects.select_for_update().get(pk=empresa.pk)
    n = 0
    for numero in TomaFisica.objects.filter(empresa=empresa).values_list("numero", flat=True):
        try:
            n = max(n, int(numero[2:]))
        except ValueError:
            pass
    return f"TF{n + 1:04d}"


def _teorico(producto_ids, bodega):
    qs = MovimientoInventario.objects.filter(producto_id__in=producto_ids)
    if bodega is not None:
        qs = qs.filter(bodega=bodega)
    return {r["producto_id"]: r["q"] or CERO for r in qs.values("producto_id").annotate(q=Sum("cantidad"))}


@transaction.atomic
def crear(empresa, usuario=None, bodega=None, grupos=(), clases=(), productos=(), desde=None, hasta=None, notas=""):
    """
    Congela el teórico de los productos del alcance. Sin filtros cuenta todo lo activo que alguna vez tuvo movimiento.
    `clases` (A/B/C) usa la clasificación ABC del periodo desde–hasta (por defecto los últimos 90 días).
    """
    if TomaFisica.objects.filter(empresa=empresa, bodega=bodega, estado=TomaFisica.Estado.CONTEO).exists():
        raise ErrorToma("Ya hay una toma física en conteo para esta bodega: aplíquela o anúlela antes de abrir otra.")
    qs = ProductoEmpresa.objects.filter(empresa=empresa, activo=True, movimientos__isnull=False).distinct()
    alcance = []
    if productos:
        qs = qs.filter(pk__in=productos)
        alcance.append(f"{len(productos)} productos elegidos")
    if grupos:
        qs = qs.filter(producto__grupo_id__in=grupos)
        from .models import GrupoInventario

        alcance.append("Grupos " + ", ".join(GrupoInventario.objects.filter(pk__in=grupos).values_list("nombre", flat=True)))
    if clases:
        hoy = timezone.localdate()
        from datetime import timedelta

        abc = clasificacion_abc(empresa, desde or hoy - timedelta(days=89), hasta or hoy)
        ids = [f["id"] for f in abc["filas"] if f["clase"] in clases]
        qs = qs.filter(pk__in=ids)
        alcance.append("Clase " + ", ".join(sorted(clases)))
    ids = list(qs.values_list("pk", flat=True))
    if not ids:
        raise ErrorToma("No hay productos con movimiento en el alcance elegido.")
    teorico = _teorico(ids, bodega)
    toma = TomaFisica.objects.create(empresa=empresa, numero=_numero(empresa), bodega=bodega, creada_por=usuario,
                                     alcance=" · ".join(alcance) or "Todo el inventario", notas=notas[:250])
    LineaToma.objects.bulk_create([LineaToma(toma=toma, producto=p, teorico=teorico.get(p.pk, CERO), costo_unitario=p.costo_promedio)
                                   for p in ProductoEmpresa.objects.filter(pk__in=ids)])
    return toma


def _abierta(toma):
    if toma.estado != TomaFisica.Estado.CONTEO:
        raise ErrorToma(f"La toma {toma.numero} está {toma.get_estado_display().lower()}: ya no se modifica.")


@transaction.atomic
def registrar_conteo(toma, conteos, usuario=None):
    """conteos: [{"producto": id, "contado": n|None, "observacion": ""}]. Devuelve cuántas líneas cambiaron."""
    toma = TomaFisica.objects.select_for_update().get(pk=toma.pk)
    _abierta(toma)
    lineas = {l.producto_id: l for l in toma.lineas.all()}
    cambiadas = 0
    for c in conteos:
        linea = lineas.get(int(c["producto"]))
        if linea is None:
            raise ErrorToma("Un producto contado no está en esta toma.")
        contado = c.get("contado")
        if contado in ("", None):
            linea.contado = None
        else:
            contado = Decimal(str(contado).replace(",", "."))
            if contado < 0:
                raise ErrorToma(f"{linea.producto}: el conteo no puede ser negativo.")
            linea.contado = contado
        linea.contado_por = usuario
        linea.observacion = (c.get("observacion") or linea.observacion)[:150]
        linea.save(update_fields=["contado", "contado_por", "observacion"])
        cambiadas += 1
    return cambiadas


def _cuenta(empresa, codigos):
    for codigo in codigos:
        c = CuentaPUC.objects.filter(empresa=empresa, codigo__startswith=codigo, movimiento=True, activa=True).order_by("codigo").first()
        if c:
            return c
    return None


def cuentas_por_defecto(empresa):
    """Faltantes: 519595 Diversos – otros (o la primera de 5195). Sobrantes: 429551 Excedentes (o la primera de 4295)."""
    return _cuenta(empresa, ("519595", "5195")), _cuenta(empresa, ("429551", "4295"))


@transaction.atomic
def aplicar(toma, usuario=None, cuenta_faltante=None, cuenta_sobrante=None):
    """Ajusta el kárdex con las diferencias y publica el asiento. Exige que todas las líneas estén contadas."""
    toma = TomaFisica.objects.select_for_update().get(pk=toma.pk)
    _abierta(toma)
    sin_contar = toma.lineas.filter(contado__isnull=True).count()
    if sin_contar:
        raise ErrorToma(f"Faltan {sin_contar} productos por contar. Cuéntelos (cero si no hay) o quítelos de la toma.")
    defecto_f, defecto_s = cuentas_por_defecto(toma.empresa)
    toma.cuenta_faltante = cuenta_faltante or toma.cuenta_faltante or defecto_f
    toma.cuenta_sobrante = cuenta_sobrante or toma.cuenta_sobrante or defecto_s
    for l in toma.lineas.select_related("producto"):
        dif = l.diferencia
        if dif > 0:
            entrada(l.producto, dif, l.costo_unitario, MovimientoInventario.Origen.AJUSTE, toma.bodega, toma.numero)
        elif dif < 0:
            salida(l.producto, -dif, MovimientoInventario.Origen.AJUSTE, toma.bodega, toma.numero)
    toma.estado, toma.aplicada, toma.aplicada_por = TomaFisica.Estado.APLICADA, timezone.now(), usuario
    toma.save(update_fields=["estado", "aplicada", "aplicada_por", "cuenta_faltante", "cuenta_sobrante"])
    from contabilidad.origenes import publicar

    transaction.on_commit(lambda: publicar(f"inventario.toma:{toma.pk}", usuario))
    return toma


@transaction.atomic
def quitar_linea(toma, producto_id):
    toma = TomaFisica.objects.select_for_update().get(pk=toma.pk)
    _abierta(toma)
    toma.lineas.filter(producto_id=producto_id).delete()


@transaction.atomic
def anular(toma):
    toma = TomaFisica.objects.select_for_update().get(pk=toma.pk)
    _abierta(toma)
    toma.estado = TomaFisica.Estado.ANULADA
    toma.save(update_fields=["estado"])


def asiento(toma):
    """[(cuenta, descripción, débito, crédito)] a partir de los ajustes del kárdex de esta toma."""
    movs = MovimientoInventario.objects.filter(empresa=toma.empresa, origen=MovimientoInventario.Origen.AJUSTE,
                                               referencia=toma.numero).select_related("producto__producto")
    inventario, faltante, sobrante = defaultdict(lambda: CERO), CERO, CERO
    for m in movs:
        cuenta = cuenta_de(m.producto)
        if m.cantidad < 0:
            inventario[cuenta] -= m.costo_total
            faltante += m.costo_total
        else:
            inventario[cuenta] += m.costo_total
            sobrante += m.costo_total
    lineas = []
    if faltante:
        lineas.append((toma.cuenta_faltante, f"Faltantes toma física {toma.numero}", faltante, CERO))
    for cuenta, v in inventario.items():
        if v > 0:
            lineas.append((cuenta, f"Inventario – ajuste toma {toma.numero}", v, CERO))
        elif v < 0:
            lineas.append((cuenta, f"Inventario – ajuste toma {toma.numero}", CERO, -v))
    if sobrante:
        lineas.append((toma.cuenta_sobrante, f"Sobrantes toma física {toma.numero}", CERO, sobrante))
    return lineas


def informe(toma, ver_teorico=True):
    filas, faltante, sobrante, exactas, contadas = [], CERO, CERO, 0, 0
    for l in toma.lineas.select_related("producto__producto__grupo", "producto__producto__unidad", "contado_por"):
        fila = {"producto_id": l.producto_id, "codigo": l.producto.producto.codigo, "producto": l.producto.producto.nombre,
                "grupo": l.producto.producto.grupo.nombre, "unidad": l.producto.producto.unidad.nombre,
                "contado": l.contado, "observacion": l.observacion,
                "contado_por": l.contado_por.get_full_name() or l.contado_por.username if l.contado_por else ""}
        if l.contado is not None:
            contadas += 1
        if ver_teorico:
            dif = l.diferencia
            valor = (dif * l.costo_unitario).quantize(DOS) if dif is not None else None
            fila.update({"teorico": l.teorico, "costo_unitario": l.costo_unitario, "diferencia": dif, "valor_diferencia": valor})
            if dif is not None:
                exactas += dif == 0
                if valor < 0:
                    faltante -= valor
                else:
                    sobrante += valor
        filas.append(fila)
    datos = {"id": toma.pk, "numero": toma.numero, "estado": toma.estado, "estado_nombre": toma.get_estado_display(),
             "alcance": toma.alcance, "bodega": str(toma.bodega) if toma.bodega else "", "creada": toma.creada,
             "aplicada": toma.aplicada, "notas": toma.notas, "lineas": len(filas), "contadas": contadas, "filas": filas,
             "ciego": not ver_teorico}
    if ver_teorico:
        datos.update({"faltante": faltante, "sobrante": sobrante, "neto": sobrante - faltante,
                      "exactitud": (Decimal(exactas * 100) / contadas).quantize(DOS) if contadas else None,
                      "cuenta_faltante": str(toma.cuenta_faltante) if toma.cuenta_faltante else "",
                      "cuenta_sobrante": str(toma.cuenta_sobrante) if toma.cuenta_sobrante else ""})
    return datos


# ====================================================================== Excel
COLUMNAS = ["Código", "Producto", "Grupo", "Unidad", "Contado", "Observación"]


def plantilla(toma):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = toma.numero
    ws.append(COLUMNAS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for l in toma.lineas.select_related("producto__producto__grupo", "producto__producto__unidad"):
        p = l.producto.producto
        ws.append([p.codigo, p.nombre, p.grupo.nombre, p.unidad.nombre, float(l.contado) if l.contado is not None else None, l.observacion])
    for col, ancho in zip("ABCDEF", (14, 40, 22, 12, 12, 30)):
        ws.column_dimensions[col].width = ancho
    salida_ = BytesIO()
    wb.save(salida_)
    return salida_.getvalue()


def importar(toma, archivo, usuario=None):
    """Lee la plantilla diligenciada (por código). Las filas sin «Contado» se dejan igual."""
    from openpyxl import load_workbook

    try:
        ws = load_workbook(archivo, data_only=True, read_only=True).active
    except Exception as e:  # noqa: BLE001
        raise ErrorToma("El archivo no es un Excel válido (.xlsx).") from e
    filas = list(ws.iter_rows(values_only=True))
    if not filas or [str(x or "").strip() for x in filas[0][:5]] != COLUMNAS[:5]:
        raise ErrorToma("Use la plantilla descargada de esta toma (columnas: " + ", ".join(COLUMNAS) + ").")
    por_codigo = {l.producto.producto.codigo: l.producto_id for l in toma.lineas.select_related("producto__producto")}
    conteos, errores = [], []
    for n, fila in enumerate(filas[1:], start=2):
        codigo, contado = str(fila[0] or "").strip(), fila[4]
        if not codigo or contado in (None, ""):
            continue
        if codigo not in por_codigo:
            errores.append(f"Fila {n}: el código {codigo} no está en la toma.")
            continue
        try:
            contado = Decimal(str(contado).replace(",", "."))
        except Exception:  # noqa: BLE001
            errores.append(f"Fila {n}: «{fila[4]}» no es una cantidad.")
            continue
        conteos.append({"producto": por_codigo[codigo], "contado": contado, "observacion": str(fila[5] or "") if len(fila) > 5 else ""})
    if errores:
        raise ErrorToma(" ".join(errores[:10]) + (" …" if len(errores) > 10 else "") + " No se cargó nada.")
    return registrar_conteo(toma, conteos, usuario)
