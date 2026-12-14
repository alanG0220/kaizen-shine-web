"""Registrar, anular, cerrar meses y consultar el libro (balance de prueba, auxiliar)."""
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Q, Sum
from django.utils import timezone

from empresas.models import CuentaPUC

from .models import Clase, Comprobante, Consecutivo, Movimiento, Pendiente, Periodo

CERO = Decimal("0")
DEUDORAS = ("1", "5", "6", "7", "8")  # 2, 3, 4 y 9 son de naturaleza crédito
NIVELES = {1: "Clase", 2: "Grupo", 4: "Cuenta", 6: "Subcuenta"}


class ErrorContable(Exception):
    pass


@dataclass
class Linea:
    cuenta: CuentaPUC
    debito: Decimal = CERO
    credito: Decimal = CERO
    descripcion: str = ""
    tercero: object = None
    centro_costo: object = None
    documento: str = ""  # documento cruce para cartera y proveedores
    vence: object = None


def lleva_contabilidad(empresa):
    from empresas.models import Empresa

    return empresa.programa_contable == Empresa.Programa.KAIZEN


def mes_cerrado(empresa, fecha):
    return Periodo.objects.filter(empresa=empresa, anio=fecha.year, mes=fecha.month, cerrado=True).exists()


def _validar(empresa, fecha, lineas):
    if mes_cerrado(empresa, fecha):
        raise ErrorContable(f"El mes {fecha:%m/%Y} está cerrado: no admite movimientos.")
    _validar_lineas(empresa, lineas)


def _validar_lineas(empresa, lineas):
    if not lineas:
        raise ErrorContable("El comprobante no tiene movimientos.")
    for i, l in enumerate(lineas, 1):
        if l.cuenta is None:
            raise ErrorContable(f"Falta la cuenta en la línea {i}{f' ({l.descripcion})' if l.descripcion else ''}.")
        if l.cuenta.empresa_id != empresa.id:
            raise ErrorContable(f"La cuenta {l.cuenta.codigo} no es de esta empresa.")
        if not l.cuenta.movimiento:
            raise ErrorContable(f"La cuenta {l.cuenta.codigo} no acepta movimiento (es de un nivel superior).")
        if not l.cuenta.activa:
            raise ErrorContable(f"La cuenta {l.cuenta.codigo} está inactiva en el plan de cuentas de la empresa.")
        if l.debito < 0 or l.credito < 0 or (l.debito and l.credito) or not (l.debito or l.credito):
            raise ErrorContable(f"La línea {i} debe tener valor en débito o en crédito, no en ambos.")
        if l.centro_costo is not None and l.centro_costo.empresa_id != empresa.id:
            raise ErrorContable("El centro de costo no es de esta empresa.")
    d, c = sum(l.debito for l in lineas), sum(l.credito for l in lineas)
    if d != c:
        raise ErrorContable(f"El comprobante no cuadra: débitos {d:,.2f} y créditos {c:,.2f}.")


@transaction.atomic
def contabilizar(empresa, fecha, clase, lineas, descripcion, origen="", usuario=None):
    """Registra un comprobante cuadrado con su consecutivo. Lo de un mismo origen se registra una sola vez."""
    lineas = [l for l in lineas if l.debito or l.credito or l.cuenta is None]
    _validar(empresa, fecha, lineas)
    if origen and Comprobante.objects.filter(empresa=empresa, origen=origen, estado=Comprobante.Estado.CONTABILIZADO).exists():
        raise ErrorContable("Ese documento ya está contabilizado.")
    consecutivo, _ = Consecutivo.objects.select_for_update().get_or_create(empresa=empresa, clase=clase)
    consecutivo.ultimo += 1
    consecutivo.save(update_fields=["ultimo"])
    try:
        with transaction.atomic():
            c = Comprobante.objects.create(empresa=empresa, clase=clase, numero=consecutivo.ultimo, fecha=fecha,
                                           descripcion=descripcion[:300], origen=origen, creado_por=usuario)
    except IntegrityError:
        raise ErrorContable("Ese documento ya está contabilizado.")
    Movimiento.objects.bulk_create([
        Movimiento(comprobante=c, orden=i, cuenta=l.cuenta, tercero=l.tercero, centro_costo=l.centro_costo,
                   descripcion=(l.descripcion or "")[:300], debito=l.debito, credito=l.credito,
                   documento=(l.documento or "")[:40], vence=l.vence)
        for i, l in enumerate(lineas)])
    if origen:
        Pendiente.objects.filter(empresa=empresa, origen=origen).delete()
    return c


@transaction.atomic
def contabilizar_lote(empresa, documentos, usuario=None):
    """
    Registra muchos comprobantes de una vez (migraciones): documentos = [(fecha, clase, lineas, descripción, origen)].
    Mismas validaciones que contabilizar, pero con pocas consultas. Todo o nada.
    """
    cerrados = {(p.anio, p.mes) for p in Periodo.objects.filter(empresa=empresa, cerrado=True)}
    origenes = [o for *_, o in documentos if o]
    if len(set(origenes)) != len(origenes):
        raise ErrorContable("Hay documentos repetidos en el lote.")
    ya = set(Comprobante.objects.filter(empresa=empresa, origen__in=origenes, estado=Comprobante.Estado.CONTABILIZADO)
             .values_list("origen", flat=True))
    if ya:
        raise ErrorContable(f"{len(ya)} documentos ya están contabilizados (por ejemplo {sorted(ya)[0]}).")
    limpios = []
    for fecha, clase, lineas, descripcion, origen in documentos:
        if (fecha.year, fecha.month) in cerrados:
            raise ErrorContable(f"El mes {fecha:%m/%Y} está cerrado: no admite movimientos.")
        lineas = [l for l in lineas if l.debito or l.credito or l.cuenta is None]
        try:
            _validar_lineas(empresa, lineas)
        except ErrorContable as e:
            raise ErrorContable(f"{descripcion[:80]}: {e}")
        limpios.append((fecha, clase, lineas, descripcion, origen))
    por_clase = defaultdict(int)
    for _, clase, *_ in limpios:
        por_clase[clase] += 1
    siguiente = {}
    for clase, n in por_clase.items():
        cons, _ = Consecutivo.objects.select_for_update().get_or_create(empresa=empresa, clase=clase)
        siguiente[clase] = cons.ultimo + 1
        cons.ultimo += n
        cons.save(update_fields=["ultimo"])
    comprobantes = []
    for fecha, clase, _, descripcion, origen in limpios:
        comprobantes.append(Comprobante(empresa=empresa, clase=clase, numero=siguiente[clase], fecha=fecha,
                                        descripcion=descripcion[:300], origen=origen, creado_por=usuario))
        siguiente[clase] += 1
    comprobantes = Comprobante.objects.bulk_create(comprobantes, batch_size=500)
    Movimiento.objects.bulk_create([
        Movimiento(comprobante=c, orden=i, cuenta=l.cuenta, tercero=l.tercero, centro_costo=l.centro_costo,
                   descripcion=(l.descripcion or "")[:300], debito=l.debito, credito=l.credito,
                   documento=(l.documento or "")[:40], vence=l.vence)
        for c, (_, _, lineas, _, _) in zip(comprobantes, limpios) for i, l in enumerate(lineas)], batch_size=2000)
    return comprobantes


@transaction.atomic
def anular(comprobante, motivo, usuario=None, fecha=None):
    """Anula con un comprobante de reverso (débitos ↔ créditos). El original queda visible, marcado."""
    c = Comprobante.objects.select_for_update().get(pk=comprobante.pk)
    if c.estado == Comprobante.Estado.ANULADO:
        raise ErrorContable("El comprobante ya está anulado.")
    if c.clase == Clase.ANULACION:
        raise ErrorContable("Un reverso no se anula; registre un comprobante nuevo.")
    if not motivo.strip():
        raise ErrorContable("Indique el motivo de la anulación.")
    fecha = fecha or c.fecha
    lineas = [Linea(cuenta=m.cuenta, debito=m.credito, credito=m.debito, descripcion=f"Reverso: {m.descripcion}"[:300],
                    tercero=m.tercero, centro_costo=m.centro_costo, documento=m.documento, vence=m.vence)
              for m in c.movimientos.select_related("cuenta")]
    c.estado, c.motivo_anulacion = Comprobante.Estado.ANULADO, motivo[:300]
    c.save(update_fields=["estado", "motivo_anulacion"])
    reverso = contabilizar(c.empresa, fecha, Clase.ANULACION, lineas, f"Anula {c.clase}-{c.numero}: {motivo}", usuario=usuario)
    reverso.anula = c
    reverso.save(update_fields=["anula"])
    if c.origen.startswith("activos."):
        from .activos import al_anular

        al_anular(c)
    return reverso


def cerrar_mes(empresa, anio, mes, usuario, cerrar=True, justificacion="", es_admin=False):
    """Cierra o reabre un mes. Antes de cerrar corre la auditoría estricta: con hallazgos críticos no se cierra, salvo que
    el administrador escriba una justificación (queda en la bitácora con su nombre)."""
    p, _ = Periodo.objects.get_or_create(empresa=empresa, anio=anio, mes=mes)
    if cerrar:
        from .auditoria import MIN_JUSTIFICACION, auditar

        a = auditar(empresa, anio, mes)
        if a["criticos"]:
            titulos = "; ".join(h["titulo"] for h in a["hallazgos"] if h["gravedad"] == "CRITICO")
            justificacion = " ".join(str(justificacion or "").split())
            if not es_admin or len(justificacion) < MIN_JUSTIFICACION:
                raise ErrorContable(f"La auditoría encontró {a['criticos']} hallazgos críticos: {titulos}. Corríjalos antes de cerrar; "
                                    f"solo el administrador puede cerrar igual, justificando por escrito (mínimo {MIN_JUSTIFICACION} caracteres).")
            from actividad.models import Evento, registrar

            registrar(usuario, Evento.Accion.APROBAR, empresa=empresa,
                      cantidad=a["criticos"], detalle=f"Cierre {mes:02d}/{anio} con hallazgos críticos ({titulos[:300]}). Justificación: {justificacion[:500]}")
    if cerrar and Pendiente.objects.filter(empresa=empresa).exists():
        fechas = [x for x in _fechas_pendientes(empresa) if (x.year, x.month) == (anio, mes)]
        if fechas:
            raise ErrorContable("Hay documentos pendientes de contabilizar en ese mes. Resuélvalos antes de cerrar.")
    p.cerrado = cerrar
    p.cerrado_por, p.fecha_cierre = (usuario, timezone.now()) if cerrar else (None, None)
    p.save()
    return p


def _fechas_pendientes(empresa):
    from . import origenes

    fechas = []
    for p in Pendiente.objects.filter(empresa=empresa):
        try:
            fechas.append(origenes.cargar(p.origen).fecha)
        except Exception:  # noqa: BLE001 — si no se puede leer, cuenta como pendiente de hoy
            fechas.append(timezone.localdate())
    return fechas


# --------------------------------------------------------------------------- consultas
def naturaleza_debito(codigo):
    return codigo[:1] in DEUDORAS


def _vigentes(empresa):
    return Movimiento.objects.filter(comprobante__empresa=empresa)  # anulados y reversos se compensan entre sí


def en_rango(codigo, desde="", hasta=""):
    """«Cuenta desde/hasta» como en World Office: 1105 a 1120 incluye 110505 y 112005; 4 a 4 toda la clase 4."""
    return (not desde or codigo[:len(desde)] >= desde) and (not hasta or codigo[:len(hasta)] <= hasta)


def filtrar_rango(empresa, qs, desde="", hasta=""):
    desde, hasta = (desde or "").strip(), (hasta or "").strip()
    if not (desde or hasta):
        return qs
    if (desde and not desde.isdigit()) or (hasta and not hasta.isdigit()):
        raise ErrorContable("Las cuentas desde y hasta van solo con números.")
    ids = [pk for pk, c in CuentaPUC.objects.filter(empresa=empresa).values_list("id", "codigo") if en_rango(c, desde, hasta)]
    return qs.filter(cuenta_id__in=ids)


def balance_prueba(empresa, desde, hasta, nivel=6, tercero=None, por_tercero=False, cuenta_desde="", cuenta_hasta=""):
    """
    Saldo anterior, débitos, créditos y saldo final por cuenta, sumando hacia arriba hasta el nivel pedido
    (1 clase, 2 grupo, 4 cuenta, 6 subcuenta, 0 = cuentas de movimiento). Opcional: rango de cuentas desde/hasta.
    """
    base = filtrar_rango(empresa, _vigentes(empresa), cuenta_desde, cuenta_hasta)
    if tercero:
        base = base.filter(tercero=tercero)
    anteriores = base.filter(comprobante__fecha__lt=desde).values("cuenta__codigo").annotate(d=Sum("debito"), c=Sum("credito"))
    periodo = base.filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta).values("cuenta__codigo").annotate(
        d=Sum("debito"), c=Sum("credito"))
    filas = defaultdict(lambda: {"anterior_d": CERO, "anterior_c": CERO, "debitos": CERO, "creditos": CERO})
    for r in anteriores:
        filas[r["cuenta__codigo"]]["anterior_d"] += r["d"] or CERO
        filas[r["cuenta__codigo"]]["anterior_c"] += r["c"] or CERO
    for r in periodo:
        filas[r["cuenta__codigo"]]["debitos"] += r["d"] or CERO
        filas[r["cuenta__codigo"]]["creditos"] += r["c"] or CERO

    agrupadas = defaultdict(lambda: {"anterior_d": CERO, "anterior_c": CERO, "debitos": CERO, "creditos": CERO})
    for codigo, v in filas.items():
        clave = codigo if not nivel or len(codigo) <= nivel else codigo[:nivel]
        for k in v:
            agrupadas[clave][k] += v[k]
    nombres = dict(CuentaPUC.objects.filter(empresa=empresa, codigo__in=list(agrupadas)).values_list("codigo", "nombre"))
    resultado = []
    for codigo in sorted(agrupadas):
        v = agrupadas[codigo]
        signo = 1 if naturaleza_debito(codigo) else -1
        anterior = (v["anterior_d"] - v["anterior_c"]) * signo
        final = anterior + (v["debitos"] - v["creditos"]) * signo
        if not (anterior or v["debitos"] or v["creditos"] or final):
            continue
        resultado.append({"codigo": codigo, "nombre": nombres.get(codigo, ""), "naturaleza": "D" if signo == 1 else "C",
                          "saldo_anterior": anterior, "debitos": v["debitos"], "creditos": v["creditos"], "saldo_final": final})
    totales = {"debitos": sum(f["debitos"] for f in resultado), "creditos": sum(f["creditos"] for f in resultado)}
    if por_tercero:
        _terceros_en_balance(base, desde, hasta, nivel, resultado)
    return resultado, totales


def _terceros_en_balance(base, desde, hasta, nivel, filas):
    """Debajo de cada cuenta del balance, el detalle por tercero (balance de prueba por terceros)."""
    datos = defaultdict(lambda: {"anterior": CERO, "debitos": CERO, "creditos": CERO})
    nombres = {}
    for etapa, qs in (("anterior", base.filter(comprobante__fecha__lt=desde)),
                      ("periodo", base.filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta))):
        for r in qs.values("cuenta__codigo", "tercero_id", "tercero__nit", "tercero__nombre").annotate(
                d=Sum("debito"), c=Sum("credito")):
            codigo = r["cuenta__codigo"]
            clave = (codigo if not nivel or len(codigo) <= nivel else codigo[:nivel], r["tercero_id"])
            nombres[r["tercero_id"]] = (r["tercero__nit"] or "", r["tercero__nombre"] or "Sin tercero")
            if etapa == "anterior":
                datos[clave]["anterior"] += (r["d"] or CERO) - (r["c"] or CERO)
            else:
                datos[clave]["debitos"] += r["d"] or CERO
                datos[clave]["creditos"] += r["c"] or CERO
    por_cuenta = defaultdict(list)
    for (codigo, t), v in datos.items():
        signo = 1 if naturaleza_debito(codigo) else -1
        anterior = v["anterior"] * signo
        final = anterior + (v["debitos"] - v["creditos"]) * signo
        if anterior or v["debitos"] or v["creditos"] or final:
            nit, nombre = nombres[t]
            por_cuenta[codigo].append({"tercero_id": t, "nit": nit, "nombre": nombre, "saldo_anterior": anterior,
                                       "debitos": v["debitos"], "creditos": v["creditos"], "saldo_final": final})
    for f in filas:
        f["terceros"] = sorted(por_cuenta.get(f["codigo"], []), key=lambda x: x["nombre"])


def auxiliar(empresa, codigo, desde, hasta, tercero=None):
    """Movimientos de una cuenta (o de todas las que empiezan por el código) con saldo acumulado."""
    base = _vigentes(empresa).filter(cuenta__codigo__startswith=codigo)
    if tercero:
        base = base.filter(tercero=tercero)
    previo = base.filter(comprobante__fecha__lt=desde).aggregate(d=Sum("debito"), c=Sum("credito"))
    signo = 1 if naturaleza_debito(codigo) else -1
    saldo = ((previo["d"] or CERO) - (previo["c"] or CERO)) * signo
    inicial = saldo
    filas = []
    for m in (base.filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta)
              .select_related("comprobante", "cuenta", "tercero", "centro_costo").order_by("comprobante__fecha", "comprobante_id", "orden")):
        saldo += (m.debito - m.credito) * signo
        filas.append({"fecha": m.comprobante.fecha, "comprobante": f"{m.comprobante.clase}-{m.comprobante.numero}",
                      "comprobante_id": m.comprobante_id, "cuenta": m.cuenta.codigo, "tercero": m.tercero.nombre if m.tercero else "",
                      "nit": m.tercero.nit if m.tercero else "", "centro_costo": m.centro_costo.centro_costo if m.centro_costo else "",
                      "descripcion": m.descripcion, "debito": m.debito, "credito": m.credito, "saldo": saldo,
                      "anulado": m.comprobante.estado == Comprobante.Estado.ANULADO})
    return inicial, filas, saldo


AGRUPACIONES = {"normal": "Normal", "tercero": "Agrupado por tercero", "mes": "Agrupado por mes",
                "mes_tercero": "Agrupado por mes y tercero", "centro": "Por centro de costo", "retenciones": "Retenciones y bases"}
CUENTAS_RETENCION = ("2365", "2367", "2368", "1355")


def _rango_cuentas(qs, desde_cta, hasta_cta, campo="cuenta__codigo"):
    """Cuentas desde/hasta por prefijo, como World Office: desde 1 hasta 96 = todo lo que va de la clase 1 al grupo 96."""
    if desde_cta:
        qs = qs.filter(**{f"{campo}__gte": desde_cta})
    if hasta_cta:
        qs = qs.filter(**{f"{campo}__lte": hasta_cta + "\uffff"})
    return qs


def libro_auxiliar(empresa, desde_cta, hasta_cta, desde, hasta, agrupar="normal", tercero=None, centro=None):
    """
    Libro auxiliar por rango de cuentas. Cada cuenta de movimiento trae saldo inicial, débitos, créditos y saldo final, y
    según «agrupar»: sus movimientos (normal), o filas resumidas por tercero, mes, mes y tercero o centro de costo.
    «retenciones» lista las retenciones (2365, 2367, 2368, 1355) del rango con su base.
    """
    from empresas.models import Impuesto

    if agrupar not in AGRUPACIONES:
        raise ErrorContable("Agrupación no válida.")
    base = _rango_cuentas(_vigentes(empresa), desde_cta, hasta_cta)
    if agrupar == "retenciones":
        f = Q()
        for p in CUENTAS_RETENCION:
            f |= Q(cuenta__codigo__startswith=p)
        base = base.filter(f)
    if tercero:
        base = base.filter(tercero=tercero)
    if centro:
        base = base.filter(centro_costo=centro)
    previos = {r["cuenta_id"]: (r["d"] or CERO) - (r["c"] or CERO) for r in base.filter(comprobante__fecha__lt=desde)
               .values("cuenta_id").annotate(d=Sum("debito"), c=Sum("credito"))}
    movs = list(base.filter(comprobante__fecha__gte=desde, comprobante__fecha__lte=hasta)
                .select_related("comprobante", "cuenta", "tercero", "centro_costo")
                .order_by("cuenta__codigo", "comprobante__fecha", "comprobante_id", "orden"))
    from empresas.models import CuentaPUC

    ids = set(previos) | {m.cuenta_id for m in movs}
    cuentas = {c.id: c for c in CuentaPUC.objects.filter(pk__in=ids)}
    tarifas = {}
    if agrupar == "retenciones":
        for i in Impuesto.objects.filter(empresa=empresa, tipo__in=Impuesto.RETENCIONES, por_valor=False, porcentaje__gt=0):
            for c in (i.cuenta_id, i.cuenta_ventas_id):
                if c:
                    tarifas.setdefault(c, set()).add(i.porcentaje)
        comprobantes = {m.comprobante_id for m in movs}
        bases_comp = defaultdict(lambda: [CERO, CERO])  # comprobante -> [compras/gastos al débito, ingresos al crédito]
        for x in Movimiento.objects.filter(comprobante_id__in=comprobantes).select_related("cuenta"):
            c = x.cuenta.codigo
            if c[:1] in "567" or c[:2] in ("14", "15"):
                bases_comp[x.comprobante_id][0] += x.debito - x.credito
            elif c[:1] == "4":
                bases_comp[x.comprobante_id][1] += x.credito - x.debito
    por_cuenta = defaultdict(list)
    for m in movs:
        por_cuenta[m.cuenta_id].append(m)
    resultado, tot = [], {"debitos": CERO, "creditos": CERO}
    for cid in sorted(ids, key=lambda i: cuentas[i].codigo):
        c = cuentas[cid]
        signo = 1 if naturaleza_debito(c.codigo) else -1
        inicial = previos.get(cid, CERO) * signo
        lista = por_cuenta.get(cid, [])
        d = sum((m.debito for m in lista), CERO)
        cr = sum((m.credito for m in lista), CERO)
        bloque = {"cuenta": c.codigo, "nombre": c.nombre, "saldo_inicial": inicial, "debitos": d, "creditos": cr,
                  "saldo_final": inicial + (d - cr) * signo, "filas": []}
        tot["debitos"] += d
        tot["creditos"] += cr
        if agrupar in ("normal", "retenciones"):
            saldo = inicial
            for m in lista:
                saldo += (m.debito - m.credito) * signo
                fila = {"fecha": m.comprobante.fecha, "comprobante": f"{m.comprobante.clase}-{m.comprobante.numero}",
                        "comprobante_id": m.comprobante_id, "nit": m.tercero.nit if m.tercero else "",
                        "tercero": m.tercero.nombre if m.tercero else "",
                        "centro_costo": m.centro_costo.centro_costo if m.centro_costo else "", "descripcion": m.descripcion,
                        "documento": m.documento, "debito": m.debito, "credito": m.credito, "saldo": saldo,
                        "anulado": m.comprobante.estado == Comprobante.Estado.ANULADO}
                if agrupar == "retenciones":
                    valor = abs(m.credito - m.debito)
                    t = tarifas.get(cid)
                    if t and len(t) == 1:
                        tarifa = next(iter(t))
                        fila.update(base=(valor * 100 / tarifa).quantize(Decimal("1")), tarifa=tarifa, base_estimada=False)
                    else:
                        compras, ingresos = bases_comp.get(m.comprobante_id, (CERO, CERO))
                        b = ingresos if c.codigo.startswith("1355") else compras
                        fila.update(base=b, tarifa=(valor * 100 / b).quantize(Decimal("0.001")) if b else None, base_estimada=True)
                bloque["filas"].append(fila)
        else:
            grupos = {}
            for m in lista:
                mes = m.comprobante.fecha.strftime("%Y-%m")
                clave = {"tercero": (m.tercero_id,), "mes": (mes,), "mes_tercero": (mes, m.tercero_id),
                         "centro": (m.centro_costo_id,)}[agrupar]
                g = grupos.setdefault(clave, {"mes": mes if "mes" in agrupar else "",
                                              "nit": m.tercero.nit if m.tercero and "tercero" in agrupar else "",
                                              "tercero": (m.tercero.nombre if m.tercero else "Sin tercero") if "tercero" in agrupar else "",
                                              "centro_costo": (f"{m.centro_costo.centro_costo} {m.centro_costo.nombre}" if m.centro_costo
                                                               else "Sin centro de costo") if agrupar == "centro" else "",
                                              "debito": CERO, "credito": CERO, "movimientos": 0})
                g["debito"] += m.debito
                g["credito"] += m.credito
                g["movimientos"] += 1
            for g in grupos.values():
                g["neto"] = (g["debito"] - g["credito"]) * signo
            bloque["filas"] = sorted(grupos.values(), key=lambda g: (g["mes"], g["tercero"], g["centro_costo"]))
        resultado.append(bloque)
    return {"agrupar": agrupar, "cuentas": resultado, **tot}


def excel_libro_auxiliar(empresa, r, desde, hasta):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Libro auxiliar"
    ws.append([empresa.razon_social if hasattr(empresa, "razon_social") else str(empresa)])
    ws.append([f"Libro auxiliar · {AGRUPACIONES[r['agrupar']]} · {desde:%d/%m/%Y} a {hasta:%d/%m/%Y}"])
    ws["A1"].font = Font(bold=True, size=13)
    detalle = r["agrupar"] in ("normal", "retenciones")
    if detalle:
        enc = ["Cuenta", "Fecha", "Comprobante", "NIT", "Tercero", "Centro de costo", "Detalle", "Documento", "Débito", "Crédito", "Saldo"]
        if r["agrupar"] == "retenciones":
            enc += ["Base", "Tarifa %"]
    else:
        enc = ["Cuenta", "Mes", "NIT", "Tercero", "Centro de costo", "Movimientos", "Débito", "Crédito", "Neto"]
    ws.append([])
    ws.append(enc)
    for celda in ws[ws.max_row]:
        celda.font = Font(bold=True)
    for b in r["cuentas"]:
        ws.append([f"{b['cuenta']} {b['nombre']}"] + [""] * (len(enc) - 2) + [float(b["saldo_inicial"])])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
        for f in b["filas"]:
            if detalle:
                fila = [b["cuenta"], f["fecha"], f["comprobante"], f["nit"], f["tercero"], f["centro_costo"], f["descripcion"],
                        f["documento"], float(f["debito"]), float(f["credito"]), float(f["saldo"])]
                if r["agrupar"] == "retenciones":
                    fila += [float(f["base"] or 0), float(f["tarifa"] or 0)]
            else:
                fila = [b["cuenta"], f["mes"], f["nit"], f["tercero"], f["centro_costo"], f["movimientos"], float(f["debito"]),
                        float(f["credito"]), float(f["neto"])]
            ws.append(fila)
        tot = ["", "", "", "", "", "", "", "", float(b["debitos"]), float(b["creditos"]), float(b["saldo_final"])] if detalle else \
            ["", "", "", "", "", "", float(b["debitos"]), float(b["creditos"]), float(b["saldo_final"])]
        ws.append([f"Total {b['cuenta']}"] + tot[1:])
        ws.cell(ws.max_row, 1).font = Font(bold=True)
    for col, ancho in zip("ABCDEFGHIJKLM", (14, 12, 12, 13, 32, 16, 36, 14, 15, 15, 15, 15, 10)):
        ws.column_dimensions[col].width = ancho
    for fila in ws.iter_rows(min_row=5):
        for celda in fila:
            if isinstance(celda.value, float):
                celda.number_format = "#,##0.00"
    import io

    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def inicio_de_mes(anio, mes):
    return date(anio, mes, 1)


def q_texto(texto):
    return Q(descripcion__icontains=texto) | Q(movimientos__descripcion__icontains=texto)


# ---------------------------------------------------------------------------------------------- cartera y proveedores
def tipo_cartera(codigo):
    """CXC si la cuenta es de cartera por cobrar, CXP si es por pagar, None si no lleva documento cruce."""
    for tipo, prefijos in CUENTAS_CARTERA.items():
        if any(str(codigo).startswith(p) for p in prefijos):
            return tipo
    return None


CUENTAS_CARTERA = {
    "CXC": ("1305", "1310", "1325", "1330", "1380"),  # clientes, vinculados, socios, anticipos, deudores varios
    "CXP": ("2205", "2210", "2335", "2380"),  # proveedores, costos y gastos por pagar, acreedores varios
}
EDADES = [("Por vencer", None, 0), ("1 a 30", 1, 30), ("31 a 60", 31, 60), ("61 a 90", 61, 90),
          ("91 a 180", 91, 180), ("Más de 180", 181, None)]
A_FAVOR = "A favor"


def _edad(dias):
    for nombre, desde, hasta in EDADES:
        if (desde is None or dias >= desde) and (hasta is None or dias <= hasta):
            return nombre
    return EDADES[-1][0]


def cartera(empresa, tipo, corte, tercero=None, cuentas=None):
    """Saldos por tercero y documento a la fecha de corte, con su edad de vencimiento.

    CXC: lo que deben los clientes (débito − crédito). CXP: lo que se debe a proveedores (crédito − débito).
    Un documento sin vencimiento vence el día de su fecha. Los movimientos sin documento se agrupan como
    «Sin documento» para que no se pierdan del saldo.
    """
    if tipo not in CUENTAS_CARTERA:
        raise ErrorContable("Tipo de cartera no válido (CXC o CXP).")
    filtro = Q()
    for prefijo in (cuentas or CUENTAS_CARTERA[tipo]):
        filtro |= Q(cuenta__codigo__startswith=prefijo)
    movs = (Movimiento.objects.filter(filtro, comprobante__empresa=empresa, comprobante__fecha__lte=corte)
            .select_related("tercero", "comprobante", "cuenta"))
    if tercero is not None:
        movs = movs.filter(tercero=tercero)
    grupos = defaultdict(lambda: {"saldo": CERO, "fecha": None, "vence": None, "cuentas": set(), "comprobantes": [],
                                  "cuenta": None})
    signo = 1 if tipo == "CXC" else -1
    for m in movs:
        g = grupos[(m.tercero_id, m.documento or "")]
        valor = (m.debito - m.credito) * signo
        g["saldo"] += valor
        g["tercero"] = m.tercero
        g["cuentas"].add(m.cuenta.codigo)
        if valor > 0:  # el movimiento que origina la deuda fija la fecha, el vencimiento y la cuenta para abonar
            g["cuenta"] = g["cuenta"] or m.cuenta
            g["fecha"] = min(filter(None, [g["fecha"], m.comprobante.fecha]))
            if m.vence:
                g["vence"] = max(filter(None, [g["vence"], m.vence]))
        g["comprobantes"].append(f"{m.comprobante.clase}-{m.comprobante.numero}")
    terceros = {}
    nombres = [n for n, _, _ in EDADES] + [A_FAVOR]
    totales = {nombre: CERO for nombre in nombres}
    for (tid, doc), g in grupos.items():
        if not g["saldo"]:
            continue
        fecha = g["fecha"] or corte
        vence = g["vence"] or fecha
        dias = (corte - vence).days
        edad = _edad(dias) if g["saldo"] > 0 else A_FAVOR  # anticipos o pagos de más: no es deuda vencida
        t = g["tercero"]
        fila = terceros.setdefault(tid, {"tercero_id": tid, "nit": t.nit if t else "", "nombre": t.nombre if t else "Sin tercero",
                                         "total": CERO, "edades": {n: CERO for n in nombres}, "documentos": []})
        fila["total"] += g["saldo"]
        fila["edades"][edad] += g["saldo"]
        totales[edad] += g["saldo"]
        fila["documentos"].append({"documento": doc or "Sin documento", "fecha": fecha, "vence": vence,
                                   "dias_vencido": max(dias, 0), "edad": edad, "saldo": g["saldo"],
                                   "cuenta": g["cuenta"] and {"id": g["cuenta"].id, "codigo": g["cuenta"].codigo,
                                                              "nombre": g["cuenta"].nombre},
                                   "cuentas": sorted(g["cuentas"]), "comprobantes": g["comprobantes"][-5:]})
    filas = sorted(terceros.values(), key=lambda f: -f["total"])
    for f in filas:
        f["documentos"].sort(key=lambda d: d["vence"])
    return {"tipo": tipo, "corte": corte, "edades": nombres, "totales": totales,
            "total": sum(totales.values(), CERO), "terceros": filas}
