"""Reporte de productividad por usuario en un rango de fechas."""
from collections import defaultdict
from datetime import datetime, time

from django.contrib.auth import get_user_model
from django.db.models import Avg, Count, F, Q, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from .models import Evento, SesionTrabajo, TiempoEmpresa

# Acciones que cuentan como documento trabajado
ACCIONES_DOC = ["ver", "corregir", "revisado", "aprobar", "pendiente"]
META_SEG_POR_DOCUMENTO = 90  # meta del proyecto: menos de 1,5 minutos por factura


def _rango(desde, hasta):
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(desde, time.min), tz),
        timezone.make_aware(datetime.combine(hasta, time.max), tz),
    )


def productividad(desde, hasta, usuarios=None, empresas=None, por_empresa=False):
    ini, fin = _rango(desde, hasta)
    User = get_user_model()
    sesiones = SesionTrabajo.objects.filter(inicio__range=(ini, fin))
    eventos = Evento.objects.filter(momento__range=(ini, fin))
    if usuarios is not None:
        sesiones = sesiones.filter(usuario__in=usuarios)
        eventos = eventos.filter(usuario__in=usuarios)
    if empresas is not None:
        eventos = eventos.filter(empresa__in=empresas) if por_empresa else eventos.filter(
            Q(empresa__in=empresas) | Q(empresa__isnull=True)
        )

    if por_empresa:
        # Solo el tiempo que el usuario tuvo esta empresa seleccionada
        tiempos = {
            r["usuario"]: r
            for r in TiempoEmpresa.objects.filter(sesion__in=sesiones, empresa__in=empresas)
            .values(usuario=F("sesion__usuario"))
            .annotate(conectado=Sum("segundos_conectado"), activo=Sum("segundos_activo"), sesiones=Count("sesion", distinct=True))
        }
    else:
        tiempos = {
            r["usuario"]: r
            for r in sesiones.values("usuario").annotate(
                conectado=Sum("segundos_conectado"), activo=Sum("segundos_activo"), sesiones=Count("id")
            )
        }
    por_accion = defaultdict(dict)
    for r in eventos.values("usuario", "accion").annotate(n=Sum("cantidad")):
        por_accion[r["usuario"]][r["accion"]] = r["n"]
    docs = {
        r["usuario"]: r
        for r in eventos.filter(accion__in=ACCIONES_DOC, documento__isnull=False)
        .values("usuario")
        .annotate(distintos=Count("documento", distinct=True), prom=Avg("duracion_seg"))
    }
    dias = {
        r["usuario"]: r["d"]
        for r in sesiones.annotate(dia=TruncDate("inicio")).values("usuario").annotate(d=Count("dia", distinct=True))
    }

    filas = []
    ids = set(tiempos) | set(por_accion)
    for u in User.objects.filter(id__in=ids).order_by("username"):
        t = tiempos.get(u.id, {})
        a = por_accion.get(u.id, {})
        d = docs.get(u.id, {})
        conectado = t.get("conectado") or 0
        activo = t.get("activo") or 0
        trabajados = d.get("distintos") or 0
        horas_activas = activo / 3600
        prom = d.get("prom")
        filas.append(
            {
                "usuario_id": u.id,
                "usuario": u.get_username(),
                "nombre": u.get_full_name() or u.get_username(),
                "dias_conectado": dias.get(u.id, 0),
                "sesiones": t.get("sesiones") or 0,
                "horas_conectado": round(conectado / 3600, 2),
                "horas_activo": round(horas_activas, 2),
                "porcentaje_activo": round(100 * activo / conectado, 1) if conectado else 0,
                "documentos_cargados": a.get("cargar", 0),
                "documentos_trabajados": trabajados,
                "aprobados": a.get("aprobar", 0),
                "corregidos": a.get("corregir", 0),
                "pendientes_marcados": a.get("pendiente", 0),
                "exportaciones": a.get("exportar", 0),
                "documentos_por_hora_activa": round(trabajados / horas_activas, 1) if horas_activas else 0,
                "seg_promedio_por_documento": round(prom) if prom else None,
                "cumple_meta": (prom is not None and prom <= META_SEG_POR_DOCUMENTO),
            }
        )
    return {
        "desde": str(desde), "hasta": str(hasta), "por_empresa": por_empresa,
        "meta_seg_por_documento": META_SEG_POR_DOCUMENTO, "usuarios": filas,
    }
