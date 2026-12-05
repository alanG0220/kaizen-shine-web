"""Reglas del control de tareas: fechas hábiles, vencimientos, alertas, estados, periodos nuevos y métricas."""
from collections import defaultdict
from datetime import date, timedelta

from django.db import transaction
from django.utils import timezone

from .models import Comentario, FichaCliente, Festivo, Integrante, Obligacion, Tarea, Vencimiento


class ErrorTareas(Exception):
    pass


# --------------------------------------------------------------------------- días hábiles
def festivos():
    return set(Festivo.objects.values_list("fecha", flat=True))


def es_habil(d, feriados):
    return d.weekday() < 5 and d not in feriados


def restar_habiles(d, n, feriados):
    """La fecha interna: n días hábiles antes de la fecha límite."""
    while n > 0:
        d -= timedelta(days=1)
        if es_habil(d, feriados):
            n -= 1
    return d


def dia_habil(anio, mes, n, feriados):
    """El n-ésimo día hábil del mes (PILA)."""
    d, cuenta = date(anio, mes, 1), 0
    while True:
        if es_habil(d, feriados):
            cuenta += 1
            if cuenta == n:
                return d
        d += timedelta(days=1)


# --------------------------------------------------------------------------- vencimientos
# Decreto 1990 de 2016: día hábil del mes según los dos últimos dígitos del NIT o cédula.
PILA = [(0, 7, 2), (8, 14, 3), (15, 21, 4), (22, 28, 5), (29, 35, 6), (36, 42, 7), (43, 49, 8), (50, 56, 9),
        (57, 63, 10), (64, 69, 11), (70, 75, 12), (76, 81, 13), (82, 87, 14), (88, 93, 15), (94, 99, 16)]


def solo_digitos(nit):
    return "".join(c for c in str(nit or "") if c.isdigit())


def ultimo_digito(nit):
    """Se calcula del NIT (sin DV): ya no hay tareas «sin fecha» porque faltó escribir el dígito."""
    d = solo_digitos(nit)
    return d[-1] if d else ""


def dia_habil_pila(nit):
    d = solo_digitos(nit)
    if not d:
        return None
    dos = int(d[-2:])
    return next(h for desde, hasta, h in PILA if desde <= dos <= hasta)


def clave_para(obligacion, nit):
    if obligacion.calculo == Obligacion.Calculo.TODOS:
        return "Todos"
    if obligacion.calculo == Obligacion.Calculo.PILA:
        h = dia_habil_pila(nit)
        return str(h) if h else ""
    return ultimo_digito(nit)


def fecha_limite(obligacion, periodo, nit):
    clave = clave_para(obligacion, nit)
    v = (Vencimiento.objects.filter(obligacion=obligacion, periodo=periodo, clave=clave).first()
         or Vencimiento.objects.filter(obligacion=obligacion, periodo=periodo, clave="Todos").first())
    return v.fecha if v else None


def calcular_fechas(tarea, feriados=None):
    feriados = festivos() if feriados is None else feriados
    limite = fecha_limite(tarea.obligacion, tarea.periodo, tarea.empresa.nit)
    if limite:
        tarea.fecha_limite = limite
    if tarea.fecha_limite:
        tarea.fecha_interna = restar_habiles(tarea.fecha_limite, tarea.obligacion.dias_internos, feriados)
    return tarea


# --------------------------------------------------------------------------- alertas
class Alerta:
    CUMPLIDA = "Cumplida"
    VENCIDA = "Vencida"
    HOY = "Vence hoy"
    SEMANA = "Vence en 7 días"
    A_TIEMPO = "A tiempo"
    SIN_FECHA = "Sin fecha"
    ORDEN = [VENCIDA, HOY, SEMANA, A_TIEMPO, SIN_FECHA, CUMPLIDA]


def alerta(tarea, hoy=None):
    """(alerta, días para vencer). Cuenta contra la fecha límite legal, como el control en Excel."""
    hoy = hoy or timezone.localdate()
    dias = (tarea.fecha_limite - hoy).days if tarea.fecha_limite else None
    if tarea.cumplida:
        return Alerta.CUMPLIDA, dias
    if dias is None:
        return Alerta.SIN_FECHA, None
    if dias < 0:
        return Alerta.VENCIDA, dias
    if dias == 0:
        return Alerta.HOY, dias
    if dias <= 7:
        return Alerta.SEMANA, dias
    return Alerta.A_TIEMPO, dias


# --------------------------------------------------------------------------- cambios
def integrante_de(usuario, organizacion):
    return Integrante.objects.filter(usuario=usuario, organizacion=organizacion).first()


def _comentar(tarea, usuario, texto):
    Comentario.objects.create(tarea=tarea, autor=usuario, texto=texto)


def _marcar_cumplimiento(tarea):
    if tarea.cumplida and tarea.cumplida_en is None:
        tarea.cumplida_en = timezone.now()
    elif not tarea.cumplida:
        tarea.cumplida_en = None


@transaction.atomic
def cambiar_estado(tarea, estado, usuario):
    if estado not in Tarea.Estado.values:
        raise ErrorTareas("Estado no válido.")
    if estado in Tarea.PRESENTADAS and tarea.obligacion.requiere_revision and not tarea.revisado_por_id:
        raise ErrorTareas("Sin revisión no se presenta: el revisor debe aprobarla primero.")
    anterior = tarea.get_estado_display()
    tarea.estado = estado
    if estado in Tarea.PRESENTADAS and not tarea.fecha_presentacion:
        tarea.fecha_presentacion = timezone.localdate()
    _marcar_cumplimiento(tarea)
    tarea.save()
    _comentar(tarea, usuario, f"Cambió el estado: {anterior} → {tarea.get_estado_display()}.")
    return tarea


@transaction.atomic
def marcar_entregado(tarea, entregado, usuario):
    tarea.entregado = bool(entregado)
    _marcar_cumplimiento(tarea)
    tarea.save()
    _comentar(tarea, usuario, "Marcó la tarea como entregada." if entregado else "Quitó la marca de entregada.")
    return tarea


@transaction.atomic
def revisar(tarea, usuario, aprobada=True, observacion=""):
    """El revisor aprueba (queda registrado quién y cuándo) o devuelve con observaciones."""
    quien = integrante_de(usuario, tarea.organizacion)
    if quien is None or not (quien.revisa or quien.pk == tarea.revisor_id):
        raise ErrorTareas("Solo el revisor asignado, un revisor o la gerencia revisan las tareas.")
    if quien.pk == tarea.analista_id and quien.pk != tarea.revisor_id:
        raise ErrorTareas("Quien prepara la tarea no puede revisarla.")
    if aprobada:
        tarea.revisado_por, tarea.fecha_revision = quien, timezone.localdate()
        if tarea.estado in (Tarea.Estado.PENDIENTE, Tarea.Estado.PREPARACION, Tarea.Estado.DEVUELTA):
            tarea.estado = Tarea.Estado.REVISION
        texto = f"Revisión aprobada por {quien}." + (f" {observacion}" if observacion else "")
    else:
        if not observacion.strip():
            raise ErrorTareas("Para devolver la tarea escriba las observaciones.")
        tarea.revisado_por, tarea.fecha_revision, tarea.estado = None, None, Tarea.Estado.DEVUELTA
        texto = f"Devuelta por {quien}: {observacion}"
    tarea.save()
    _comentar(tarea, usuario, texto)
    return tarea


# --------------------------------------------------------------------------- periodos nuevos
@transaction.atomic
def generar_periodo(organizacion, obligacion, periodo):
    """
    Crea las tareas del periodo para todos los clientes que tienen la obligación, con su analista,
    revisor y fechas del calendario. No duplica las que ya existen.
    """
    feriados = festivos()
    creadas, sin_fecha = [], []
    if not (obligacion.activa and obligacion.responsabilidad.activa):
        return [], []
    fichas = FichaCliente.objects.filter(obligaciones=obligacion, empresa__organizacion=organizacion,
                                         empresa__activa=True).select_related("empresa")
    for f in fichas:
        if Tarea.objects.filter(empresa=f.empresa, obligacion=obligacion, periodo=periodo).exists():
            continue
        t = Tarea(organizacion=organizacion, empresa=f.empresa, obligacion=obligacion, periodo=periodo,
                  analista=f.analista, revisor=f.revisor)
        calcular_fechas(t, feriados)
        t.save()
        creadas.append(t)
        if t.fecha_limite is None:
            sin_fecha.append(f.empresa.razon_social)
    return creadas, sin_fecha


# --------------------------------------------------------------------------- métricas
def _vacio():
    return {"total": 0, "cumplidas": 0, "medibles": 0, "a_tiempo": 0, "pendientes": 0, "vencidas": 0, "hoy": 0,
            "semana": 0, "sin_fecha": 0, "clientes": set()}


CONTADOR = {Alerta.VENCIDA: "vencidas", Alerta.HOY: "hoy", Alerta.SEMANA: "semana", Alerta.SIN_FECHA: "sin_fecha"}


def _sumar(m, t, al):
    m["total"] += 1
    m["clientes"].add(t.empresa_id)
    if al != Alerta.CUMPLIDA:
        m["pendientes"] += 1
        if al in CONTADOR:
            m[CONTADOR[al]] += 1
        return
    m["cumplidas"] += 1
    hecha = timezone.localtime(t.cumplida_en).date() if t.cumplida_en else t.fecha_presentacion
    if t.estado == Tarea.Estado.NO_APLICA or not t.fecha_limite or not hecha:
        return  # sin fecha de cumplimiento no se puede medir si fue a tiempo
    m["medibles"] += 1
    if hecha <= t.fecha_limite:
        m["a_tiempo"] += 1


def _cerrar(m):
    m["clientes"] = len(m["clientes"])
    m["cumplimiento"] = round(100 * m["cumplidas"] / m["total"]) if m["total"] else 0
    m["a_tiempo_pct"] = round(100 * m["a_tiempo"] / m["medibles"]) if m["medibles"] else None
    return m


def metricas(tareas, hoy=None):
    """Resumen general, por tablero (responsabilidad) y por analista: lo que se mide."""
    hoy = hoy or timezone.localdate()
    general, por_tablero, por_analista = _vacio(), defaultdict(_vacio), defaultdict(_vacio)
    for t in tareas.select_related("obligacion__responsabilidad", "analista"):
        al, _ = alerta(t, hoy)
        _sumar(general, t, al)
        _sumar(por_tablero[t.obligacion.responsabilidad_id], t, al)
        _sumar(por_analista[t.analista_id], t, al)
    return (_cerrar(general), {k: _cerrar(v) for k, v in por_tablero.items()},
            {k: _cerrar(v) for k, v in por_analista.items()})


# --------------------------------------------------------------------------- asignar y quitar obligaciones a un cliente
NO_PROCEDE = "No procede: la obligación se quitó del cliente"


def periodos_vigentes(obligacion, hoy=None):
    """Periodos de la obligación que todavía no vencen: los del calendario y los que ya se generaron a otros clientes."""
    hoy = hoy or timezone.localdate()
    del_calendario = Vencimiento.objects.filter(obligacion=obligacion, fecha__gte=hoy).values_list("periodo", flat=True)
    generados = Tarea.objects.filter(obligacion=obligacion, fecha_limite__gte=hoy).values_list("periodo", flat=True)
    return sorted(set(del_calendario) | set(generados))


def crear_tareas_vigentes(ficha, obligaciones, hoy=None):
    """Al asignar obligaciones a un cliente, le crea las tareas de los periodos que siguen vigentes."""
    e = ficha.empresa
    if not e.activa:
        return []
    feriados, creadas = festivos(), []
    for o in obligaciones:
        if not (o.activa and o.responsabilidad.activa):
            continue
        for periodo in periodos_vigentes(o, hoy):
            if Tarea.objects.filter(empresa=e, obligacion=o, periodo=periodo).exists():
                continue
            t = Tarea(organizacion=e.organizacion, empresa=e, obligacion=o, periodo=periodo,
                      analista=ficha.analista, revisor=ficha.revisor)
            calcular_fechas(t, feriados)
            if t.fecha_limite and t.fecha_limite < (hoy or timezone.localdate()):
                continue  # al cliente ya se le venció ese periodo con su dígito: no se crea vencida
            t.save()
            creadas.append(t)
    return creadas


def cerrar_no_procedentes(empresa, obligaciones, motivo=NO_PROCEDE):
    """Las tareas abiertas de obligaciones que ya no aplican quedan «No aplica» (se ven en el historial)."""
    abiertas = list(Tarea.objects.filter(empresa=empresa, obligacion__in=obligaciones, entregado=False)
                    .exclude(estado__in=Tarea.CIERRAN))
    fecha = timezone.localdate().strftime("%d/%m/%Y")
    for t in abiertas:
        t.estado = Tarea.Estado.NO_APLICA
        t.observaciones = f"{t.observaciones}\n{motivo} ({fecha}).".strip()
        t.save(update_fields=["estado", "observaciones", "actualizada"])
    return abiertas
