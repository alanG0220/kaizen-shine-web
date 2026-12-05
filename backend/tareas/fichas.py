"""
Fichas de clientes: lo que la firma necesita saber de cada cliente para atenderlo.

Analista y revisor, obligaciones (con ellas se generan las tareas de cada periodo), correo para avisos,
contacto y datos del servicio. Cualquiera del personal ve las fichas y corrige el contacto; las
asignaciones, las obligaciones y los honorarios los cambia la gerencia o el administrador.
"""
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from empresas.models import Empresa

from . import servicios as S
from .api import PERMISOS, _persona, organizacion, puede_administrar
from .models import FichaCliente, Integrante, Obligacion, Tarea

CONTACTO = ("correo_avisos", "contacto", "observaciones", "carpeta_drive")
BOVEDA = ("boveda_url",)  # solo el administrador de la firma (o la plataforma)
SERVICIO = ("tipo_persona", "regimen", "analista", "revisor", "obligaciones")
HONORARIOS = ("honorario_mensual", "cobro", "factura")


def _ficha(empresa):
    return FichaCliente.objects.get_or_create(empresa=empresa)[0]


def _empresa(request, pk):
    e = Empresa.objects.filter(pk=pk, organizacion=organizacion(request)).first()
    if e is None:
        raise NotFound("Cliente no encontrado en su organización.")
    return e


def _abiertas(empresa):
    return Tarea.objects.filter(empresa=empresa, entregado=False).exclude(estado__in=Tarea.CIERRAN)


def _es_admin(request):
    from empresas.models import es_admin_org, es_plataforma

    return es_plataforma(request.user) or es_admin_org(request.user)


def _boveda(request, f):
    return {"boveda_url": f.boveda_url, "ve_boveda": True} if _es_admin(request) else {"ve_boveda": False}


def _json(e, f, administra, detalle=False, hoy=None):
    datos = {
        "empresa_id": e.id, "cliente": e.razon_social, "nit": e.nit, "dv": e.dv, "activa": e.activa,
        "tipo_persona": f.tipo_persona, "regimen": f.regimen,
        "analista": _persona(f.analista), "revisor": _persona(f.revisor),
        "obligaciones": [o.id for o in f.obligaciones.all()] if f.pk else [],
        "correo_avisos": f.correo_avisos, "contacto": f.contacto, "observaciones": f.observaciones,
        "carpeta_drive": f.carpeta_drive, "manual_actualizado": f.manual_actualizado,
    }
    if administra:
        datos.update(honorario_mensual=f.honorario_mensual, cobro=f.cobro, factura=f.factura)
    if detalle:
        abiertas = _abiertas(e).select_related("obligacion", "analista")
        datos["tareas_abiertas"] = [
            {"id": t.id, "obligacion": t.obligacion.nombre, "periodo": t.periodo, "fecha_limite": t.fecha_limite,
             "estado": t.get_estado_display(), "alerta": S.alerta(t, hoy)[0], "analista": _persona(t.analista)}
            for t in abiertas.order_by("fecha_limite")[:200]]
    return datos


@api_view(["GET"])
@permission_classes(PERMISOS)
def lista(request):
    """Clientes de la firma con su ficha y cuántas tareas tienen abiertas y vencidas."""
    org, hoy = organizacion(request), timezone.localdate()
    administra = puede_administrar(request, org)
    empresas = (Empresa.objects.filter(organizacion=org)
                .annotate(abiertas=Count("tareas", filter=Q(tareas__entregado=False) & ~Q(tareas__estado__in=Tarea.CIERRAN)),
                          vencidas=Count("tareas", filter=Q(tareas__entregado=False, tareas__fecha_limite__lt=hoy)
                                         & ~Q(tareas__estado__in=Tarea.CIERRAN)))
                .order_by("-activa", "razon_social"))
    fichas = {f.empresa_id: f for f in FichaCliente.objects.filter(empresa__organizacion=org)
              .select_related("analista", "revisor").prefetch_related("obligaciones")}
    filas = []
    for e in empresas:
        f = fichas.get(e.id) or FichaCliente(empresa=e)
        fila = _json(e, f, administra)
        fila.update(abiertas=e.abiertas, vencidas=e.vencidas)
        filas.append(fila)
    return Response({"administra": administra, "clientes": filas,
                     "integrantes": [_persona(i) for i in Integrante.objects.filter(organizacion=org, activo=True)]})


class CambioFicha(serializers.Serializer):
    tipo_persona = serializers.CharField(max_length=20, allow_blank=True, required=False)
    regimen = serializers.CharField(max_length=20, allow_blank=True, required=False)
    analista = serializers.IntegerField(allow_null=True, required=False)
    revisor = serializers.IntegerField(allow_null=True, required=False)
    obligaciones = serializers.ListField(child=serializers.IntegerField(), required=False)
    correo_avisos = serializers.EmailField(allow_blank=True, required=False)
    contacto = serializers.CharField(max_length=120, allow_blank=True, required=False)
    observaciones = serializers.CharField(allow_blank=True, required=False)
    honorario_mensual = serializers.DecimalField(max_digits=14, decimal_places=2, allow_null=True, required=False,
                                                 min_value=0)
    cobro = serializers.CharField(max_length=20, allow_blank=True, required=False)
    factura = serializers.CharField(max_length=120, allow_blank=True, required=False)
    carpeta_drive = serializers.URLField(max_length=500, allow_blank=True, required=False)
    boveda_url = serializers.URLField(max_length=500, allow_blank=True, required=False)

    def validate_boveda_url(self, v):
        from urllib.parse import urlparse

        if v and (urlparse(v).scheme != "https" or not (urlparse(v).hostname or "").endswith(("bitwarden.com", "bitwarden.eu"))):
            raise serializers.ValidationError("Pegue el enlace de la carpeta en Bitwarden (https://vault.bitwarden.com/…).")
        return v
    reasignar_abiertas = serializers.BooleanField(default=False)
    cerrar_quitadas = serializers.BooleanField(default=True)


@api_view(["GET", "PATCH"])
@permission_classes(PERMISOS)
def detalle(request, pk):
    """GET: la ficha con sus tareas abiertas. PATCH: cambia la ficha; con reasignar_abiertas pasa
    el nuevo analista o revisor también a las tareas que siguen abiertas."""
    org, hoy = organizacion(request), timezone.localdate()
    e = _empresa(request, pk)
    administra = puede_administrar(request, org)
    f = _ficha(e)
    if request.method == "PATCH":
        s = CambioFicha(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        reasignar = d.pop("reasignar_abiertas")
        cerrar_quitadas = d.pop("cerrar_quitadas")
        if any(c in d for c in BOVEDA) and not _es_admin(request):
            return Response({"error": "El enlace a las claves solo lo maneja el administrador."}, status=403)
        restringidos = [c for c in d if c in SERVICIO + HONORARIOS]
        if restringidos and not administra:
            return Response({"error": "Las asignaciones, obligaciones y honorarios los cambia la gerencia o el administrador."},
                            status=403)
        errores = {}
        for rol in ("analista", "revisor"):
            if d.get(rol) is not None:
                d[rol] = Integrante.objects.filter(pk=d[rol], organizacion=org).first()
                if d[rol] is None:
                    errores[rol] = ["No es integrante de la firma."]
        if "obligaciones" in d:
            ids = set(d["obligaciones"])
            obligaciones = list(Obligacion.objects.filter(pk__in=ids, responsabilidad__organizacion=org)
                                .select_related("responsabilidad"))
            if len(obligaciones) != len(ids):
                errores["obligaciones"] = ["Hay obligaciones que no son de la firma."]
            d["obligaciones"] = obligaciones
        if errores:
            return Response(errores, status=400)
        cambios = {"tareas_creadas": 0, "tareas_no_aplica": 0}
        with transaction.atomic():
            obligaciones = d.pop("obligaciones", None)
            for campo, valor in d.items():
                setattr(f, campo, valor)
            f.save()
            if obligaciones is not None:
                antes = set(f.obligaciones.all())
                f.obligaciones.set(obligaciones)
                agregadas = [o for o in obligaciones if o not in antes]
                quitadas = [o for o in antes if o not in set(obligaciones)]
                cambios["tareas_creadas"] = len(S.crear_tareas_vigentes(f, agregadas, hoy))
                if quitadas and cerrar_quitadas:
                    cambios["tareas_no_aplica"] = len(S.cerrar_no_procedentes(e, quitadas))
            if reasignar:
                cambio = {rol: d[rol] for rol in ("analista", "revisor") if rol in d}
                if cambio:
                    _abiertas(e).update(**cambio)
        f = FichaCliente.objects.select_related("analista", "revisor").get(pk=f.pk)
        return Response({**_json(e, f, administra, detalle=True, hoy=hoy), **cambios, **_boveda(request, f)})
    return Response({**_json(e, f, administra, detalle=True, hoy=hoy), **_boveda(request, f)})
