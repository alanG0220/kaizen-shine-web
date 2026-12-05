"""API del control de tareas. Es de la organización (la firma), no de una empresa cliente: solo personal interno."""
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from empresas.models import es_admin_org, es_cliente, es_plataforma, organizacion_de
from empresas.tenancy import empresa_activa

from . import servicios as S
from .importar import importar_control, leer_xlsx
from .models import Comentario, Integrante, Obligacion, Responsabilidad, Tarea

COLORES = {"PEN": "#c4c4c4", "PRE": "#fdab3d", "REV": "#579bfc", "DEV": "#e2445c", "PSP": "#a25ddc",
           "PAG": "#00c875", "ENT": "#037f4c", "NA": "#9699a6"}
COLORES_ALERTA = {S.Alerta.VENCIDA: "#e2445c", S.Alerta.HOY: "#ff642e", S.Alerta.SEMANA: "#fdab3d",
                  S.Alerta.A_TIEMPO: "#579bfc", S.Alerta.SIN_FECHA: "#9699a6", S.Alerta.CUMPLIDA: "#00c875"}


def organizacion(request):
    org = organizacion_de(request.user)
    if org is None and es_plataforma(request.user):
        e = empresa_activa(request, obligatoria=False)
        org = e.organizacion if e else None
    if org is None:
        raise NotFound("Seleccione una empresa de la organización.")
    return org


class PersonalDeLaFirma(BasePermission):
    message = "El control de tareas es del personal de la firma."

    def has_permission(self, request, view):
        return bool(request.user and request.user.is_authenticated and not es_cliente(request.user))


def puede_administrar(request, org):
    if es_plataforma(request.user) or es_admin_org(request.user):
        return True
    yo = S.integrante_de(request.user, org)
    return bool(yo and yo.rol in (Integrante.Rol.GERENTE, Integrante.Rol.JEFE_CALIDAD))


PERMISOS = [PersonalDeLaFirma]


def _persona(i):
    return {"id": i.id, "nombre": i.nombre, "rol": i.get_rol_display(),
            "iniciales": "".join(p[0] for p in i.nombre.split()[:2]).upper()} if i else None


def _tarea_json(t, hoy):
    al, dias = S.alerta(t, hoy)
    return {
        "id": t.id, "cliente": t.empresa.razon_social, "empresa_id": t.empresa_id, "nit": t.empresa.nit,
        "obligacion": t.obligacion.nombre, "abreviatura": t.obligacion.abreviatura,
        "tablero_id": t.obligacion.responsabilidad_id, "periodo": t.periodo,
        "analista": _persona(t.analista), "revisor": _persona(t.revisor),
        "fecha_limite": t.fecha_limite, "fecha_interna": t.fecha_interna, "dias": dias,
        "alerta": al, "alerta_color": COLORES_ALERTA[al],
        "estado": t.estado, "estado_nombre": t.get_estado_display(), "estado_color": COLORES[t.estado],
        "entregado": t.entregado, "cumplida": t.cumplida, "requiere_revision": t.obligacion.requiere_revision,
        "fecha_presentacion": t.fecha_presentacion, "numero_formulario": t.numero_formulario,
        "valor_pagado": t.valor_pagado, "revisado_por": _persona(t.revisado_por), "fecha_revision": t.fecha_revision,
        "soporte": t.soporte, "aviso_cliente": t.aviso_cliente, "observaciones": t.observaciones,
        "comentarios": getattr(t, "n_comentarios", None),
    }


def _tarea(request, pk):
    t = Tarea.objects.filter(pk=pk, organizacion=organizacion(request)).select_related(
        "empresa", "obligacion", "analista", "revisor", "revisado_por").first()
    if t is None:
        raise NotFound("Tarea no encontrada en su organización.")
    return t


@api_view(["GET"])
@permission_classes(PERMISOS)
def resumen(request):
    """Tableros con sus contadores, carga por analista y catálogos para la pantalla."""
    org, hoy = organizacion(request), timezone.localdate()
    general, por_tablero, por_analista = S.metricas(Tarea.objects.filter(organizacion=org), hoy)
    yo = S.integrante_de(request.user, org)
    return Response({
        "hoy": hoy, "general": general, "yo": _persona(yo), "administra": puede_administrar(request, org),
        "tableros": [{"id": r.id, "nombre": r.nombre, "color": r.color, "activa": r.activa,
                      **por_tablero.get(r.id, S._cerrar(S._vacio())),
                      "obligaciones": [{"id": o.id, "nombre": o.nombre, "activa": o.activa and r.activa}
                                       for o in r.obligaciones.all()]}
                     for r in Responsabilidad.objects.filter(organizacion=org).prefetch_related("obligaciones")],
        "equipo": [{**_persona(i), "activo": i.activo, **por_analista.get(i.id, S._cerrar(S._vacio()))}
                   for i in Integrante.objects.filter(organizacion=org)],
        "sin_analista": por_analista.get(None),
        "estados": [{"id": e.value, "nombre": e.label, "color": COLORES[e.value]} for e in Tarea.Estado],
        "alertas": [{"nombre": a, "color": COLORES_ALERTA[a]} for a in S.Alerta.ORDEN],
        "periodos": sorted(set(Tarea.objects.filter(organizacion=org).values_list("periodo", flat=True))),
    })


@api_view(["GET"])
@permission_classes(PERMISOS)
def lista(request):
    """Tareas con filtros: tablero, obligación, analista (o mias=1), estado, alerta, periodo y búsqueda."""
    org, hoy, q = organizacion(request), timezone.localdate(), request.query_params
    qs = Tarea.objects.filter(organizacion=org).select_related(
        "empresa", "obligacion", "analista", "revisor", "revisado_por")
    if q.get("tablero"):
        qs = qs.filter(obligacion__responsabilidad_id=q["tablero"])
    if q.get("obligacion"):
        qs = qs.filter(obligacion_id=q["obligacion"])
    if q.get("mias") == "1":
        yo = S.integrante_de(request.user, org)
        qs = qs.filter(Q(analista=yo) | Q(revisor=yo)) if yo else qs.none()
    elif q.get("analista"):
        qs = qs.filter(analista_id=q["analista"])
    if q.get("estado"):
        qs = qs.filter(estado__in=q["estado"].split(","))
    if q.get("periodo"):
        qs = qs.filter(periodo=q["periodo"])
    if q.get("buscar"):
        b = q["buscar"].strip()
        qs = qs.filter(Q(empresa__razon_social__icontains=b) | Q(empresa__nit__startswith=b) | Q(obligacion__nombre__icontains=b))
    if q.get("abiertas") == "1":
        qs = qs.filter(entregado=False).exclude(estado__in=Tarea.CIERRAN)
    filas = [_tarea_json(t, hoy) for t in qs[:2000]]
    if q.get("alerta"):
        filas = [f for f in filas if f["alerta"] in q["alerta"].split(",")]
    return Response(filas)


class CambioTarea(serializers.Serializer):
    estado = serializers.ChoiceField(choices=Tarea.Estado.choices, required=False)
    entregado = serializers.BooleanField(required=False)
    analista = serializers.IntegerField(required=False, allow_null=True)
    revisor = serializers.IntegerField(required=False, allow_null=True)
    fecha_limite = serializers.DateField(required=False, allow_null=True)
    fecha_presentacion = serializers.DateField(required=False, allow_null=True)
    numero_formulario = serializers.CharField(required=False, allow_blank=True, max_length=40)
    valor_pagado = serializers.DecimalField(max_digits=16, decimal_places=2, required=False, allow_null=True, min_value=0)
    soporte = serializers.URLField(required=False, allow_blank=True, max_length=500)
    aviso_cliente = serializers.ChoiceField(choices=Tarea.Aviso.choices, required=False)
    observaciones = serializers.CharField(required=False, allow_blank=True)


@api_view(["PATCH"])
@permission_classes(PERMISOS)
def cambiar(request, pk):
    t, org = _tarea(request, pk), organizacion(request)
    e = CambioTarea(data=request.data, partial=True)
    e.is_valid(raise_exception=True)
    d = dict(e.validated_data)
    try:
        with transaction.atomic():  # todo o nada
            for campo in ("analista", "revisor"):
                if campo in d:
                    valor = d.pop(campo)
                    persona = Integrante.objects.filter(pk=valor, organizacion=org).first() if valor else None
                    if valor and persona is None:
                        raise S.ErrorTareas("Esa persona no es del equipo.")
                    if getattr(t, f"{campo}_id") != (persona.id if persona else None):
                        setattr(t, campo, persona)
                        Comentario.objects.create(tarea=t, autor=request.user, texto=f"Asignó {campo}: {persona or 'nadie'}.")
            if "fecha_limite" in d:  # fecha ajustada a mano (prórroga, calendario especial)
                t.fecha_limite = d.pop("fecha_limite")
                t.fecha_interna = (S.restar_habiles(t.fecha_limite, t.obligacion.dias_internos, S.festivos())
                                   if t.fecha_limite else None)
            estado = d.pop("estado", None)
            entregado = d.pop("entregado", None)
            for campo, valor in d.items():
                setattr(t, campo, valor)
            t.save()
            if entregado is not None and entregado != t.entregado:
                S.marcar_entregado(t, entregado, request.user)
            if estado and estado != t.estado:
                S.cambiar_estado(t, estado, request.user)
    except S.ErrorTareas as err:
        return Response({"error": str(err)}, status=400)
    return Response(_tarea_json(_tarea(request, pk), timezone.localdate()))


@api_view(["POST"])
@permission_classes(PERMISOS)
def revisar(request, pk):
    t = _tarea(request, pk)
    try:
        S.revisar(t, request.user, request.data.get("aprobada", True) not in (False, "false", 0),
                  request.data.get("observacion", ""))
    except S.ErrorTareas as err:
        return Response({"error": str(err)}, status=400)
    return Response(_tarea_json(_tarea(request, pk), timezone.localdate()))


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def comentarios(request, pk):
    t = _tarea(request, pk)
    if request.method == "POST":
        texto = (request.data.get("texto") or "").strip()
        if not texto:
            return Response({"error": "Escriba el comentario."}, status=400)
        Comentario.objects.create(tarea=t, autor=request.user, texto=texto[:4000])
    historial = []
    for c in t.comentarios.select_related("autor"):
        autor = c.autor.get_full_name() or c.autor.get_username() if c.autor else "Sistema"
        historial.append({"id": c.id, "autor": autor, "texto": c.texto, "creado": c.creado})
    return Response(historial)


@api_view(["POST"])
@permission_classes(PERMISOS)
def generar(request):
    """Crea las tareas de un periodo nuevo para todos los clientes que tienen la obligación."""
    org = organizacion(request)
    if not puede_administrar(request, org):
        return Response({"error": "Solo la gerencia o el administrador generan periodos."}, status=403)
    o = Obligacion.objects.filter(pk=request.data.get("obligacion"), responsabilidad__organizacion=org).first()
    periodo = (request.data.get("periodo") or "").strip()
    if o is None or not periodo:
        return Response({"error": "Elija la obligación y escriba el periodo (ej. Diciembre 2026)."}, status=400)
    creadas, sin_fecha = S.generar_periodo(org, o, periodo)
    return Response({"creadas": len(creadas), "sin_fecha": sin_fecha})


@api_view(["POST"])
@permission_classes(PERMISOS)
@parser_classes([MultiPartParser])
def importar(request):
    """Importa el control de tareas descargado de Google Sheets como Excel (.xlsx)."""
    org = organizacion(request)
    if not puede_administrar(request, org):
        return Response({"error": "Solo la gerencia o el administrador importan el control."}, status=403)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith(".xlsx"):
        return Response({"error": "Adjunte el control descargado como Excel (.xlsx)."}, status=400)
    try:
        hojas = leer_xlsx(archivo)
    except Exception:  # archivo dañado o de otro formato
        return Response({"error": "No se pudo leer el archivo. Descárguelo de Google Sheets como Excel (.xlsx)."}, status=400)
    return Response(importar_control(org, hojas))


@api_view(["POST"])
@permission_classes(PERMISOS)
def calendario(request):
    """Carga los festivos y los vencimientos calculados por reglas para un año {anio}."""
    from . import calendario as C

    org = organizacion(request)
    if not puede_administrar(request, org):
        return Response({"error": "Solo la gerencia o el administrador cargan el calendario."}, status=403)
    try:
        anio = int(request.data.get("anio"))
        assert 2024 <= anio <= 2100
    except (TypeError, ValueError, AssertionError):
        return Response({"error": "Año no válido."}, status=400)
    return Response(C.cargar(org, anio))


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def avisos(request):
    """GET ?dias=7: vista previa de los avisos a clientes. POST {dias, empresas?}: los envía por correo."""
    from . import avisos as A

    org = organizacion(request)
    if not puede_administrar(request, org):
        return Response({"error": "Solo la gerencia o el administrador envían avisos a los clientes."}, status=403)
    datos = request.query_params if request.method == "GET" else request.data
    try:
        dias = max(1, min(int(datos.get("dias", 7)), 60))
    except (TypeError, ValueError):
        return Response({"error": "Días no válidos."}, status=400)
    if request.method == "GET":
        return Response(A.vista_previa(org, dias))
    solo = datos.get("empresas")
    return Response(A.enviar(org, request.user, dias, solo=set(map(int, solo)) if solo else None))
