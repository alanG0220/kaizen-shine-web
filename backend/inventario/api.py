from empresas.modulos import COSTOS, ConModulo
from django.db.models import Exists, OuterRef, Q
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response

from empresas.models import es_admin_org, es_plataforma
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en

from decimal import Decimal

from .models import GrupoInventario, MovimientoInventario, ProductoEmpresa, catalogo_visible
from .servicios import activar


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def catalogo(request):
    """Catálogo visible para la organización, marcando qué está activo en la empresa activa."""
    e = empresa_activa(request)
    qs = catalogo_visible(e.organizacion).select_related("grupo", "unidad").annotate(
        activo_en_empresa=Exists(ProductoEmpresa.objects.filter(empresa=e, producto=OuterRef("pk"), activo=True))
    )
    p = request.query_params
    if p.get("grupo"):
        qs = qs.filter(Q(grupo_id=p["grupo"]) | Q(grupo__padre_id=p["grupo"]))
    if p.get("buscar"):
        qs = qs.filter(Q(nombre__icontains=p["buscar"]) | Q(sinonimos__icontains=p["buscar"]) | Q(codigo__icontains=p["buscar"]))
    if p.get("solo_activos") == "1":
        qs = qs.filter(activo_en_empresa=True)
    grupos = GrupoInventario.objects.filter(Q(organizacion__isnull=True) | Q(organizacion=e.organizacion))
    return Response({
        "grupos": [{"id": g.id, "codigo": g.codigo, "nombre": g.nombre, "materia_prima": g.es_materia_prima} for g in grupos],
        "productos": [
            {"id": x.id, "codigo": x.codigo, "nombre": x.nombre, "grupo": x.grupo.nombre, "grupo_id": x.grupo_id,
             "unidad": x.unidad.nombre, "tarifa_iva": x.tarifa_iva, "global": x.organizacion_id is None,
             "activo": x.activo_en_empresa}
            for x in qs[:1000]
        ],
    })


class ActivarEntrada(serializers.Serializer):
    productos = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    grupos = serializers.ListField(child=serializers.IntegerField(), required=False, default=list)
    activo = serializers.BooleanField(default=True)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def activar_productos(request):
    """Activa o desactiva productos/grupos en la empresa activa. Solo contador o administrador."""
    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador puede activar productos"}, status=403)
    d = ActivarEntrada(data=request.data)
    d.is_valid(raise_exception=True)
    return Response(activar(e, d.validated_data["productos"], d.validated_data["grupos"], d.validated_data["activo"]))


# ====================================================================== recetas y costos
@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
@parser_classes([MultiPartParser])
def importar_materias_primas(request):
    """Importa la hoja MATERIAS PRIMAS del FORMATO DE RECETAS (Excel) a la empresa activa."""
    from .recetas import importar_materias_primas as importar

    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador puede importar"}, status=403)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel del formato (.xlsx o .xlsm)"}, status=400)
    return Response(importar(archivo, e).__dict__)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
@parser_classes([MultiPartParser])
def importar_recetas(request):
    """Importa el formato «una hoja por receta» (BASE INGREDIENTES + hojas de platos y subrecetas)."""
    from dataclasses import asdict

    from .recetas_por_hoja import importar

    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador puede importar"}, status=403)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel de recetas (.xlsx o .xlsm)"}, status=400)
    if archivo.size > 15 * 1024 * 1024:
        return Response({"error": "El archivo supera 15 MB."}, status=400)
    return Response(asdict(importar(archivo, e)))


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
@parser_classes([MultiPartParser])
def importar_saldos_wo(request):
    """Saldos iniciales de inventario desde el informe de World Office. Sin «registrar» es solo la vista previa."""
    from dataclasses import asdict

    from .saldos_wo import importar

    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador carga los saldos iniciales"}, status=403)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel «Saldo de productos y valoración de inventarios» de World Office"}, status=400)
    r = importar(archivo, e, registrar=str(request.data.get("registrar", "")) in ("1", "true", "si"))
    return Response(asdict(r))


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def recetas(request):
    """Recetas de la empresa activa con su costo por porción y % de costo."""
    from .models import Receta
    from .recetas import ErrorCosteo, costear

    salida = []
    for r in Receta.objects.filter(empresa=empresa_activa(request)).exclude(estado="INA").select_related(
            "producto_resultado__producto__unidad"):
        try:
            c = costear(r)
            datos = {"costo_porcion": c.costo_porcion, "precio_sugerido": c.precio_sugerido,
                     "precio_carta": c.precio_carta, "costo_pct_carta": c.costo_pct_carta, "avisos": c.avisos}
        except ErrorCosteo as err:
            datos = {"error": str(err)}
        pr = r.producto_resultado
        salida.append({"id": r.id, "codigo": r.codigo, "nombre": r.nombre, "tipo": r.get_tipo_display(), "tipo_codigo": r.tipo,
                       "estado": r.get_estado_display(), **datos,
                       "produce": {"id": pr.id, "nombre": pr.producto.nombre, "unidad": pr.producto.unidad.nombre,
                                   "clase": pr.get_clase_display()} if pr else None})
    return Response(salida)


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def costeo_receta(request, pk):
    """Ficha de costo de una receta (líneas, subtotal, adicionales, CIF, precio sugerido, % de costo)."""
    from dataclasses import asdict

    from .models import Receta
    from .recetas import ErrorCosteo, costear

    r = Receta.objects.filter(empresa=empresa_activa(request), pk=pk).first()
    if r is None:
        return Response({"error": "Receta no encontrada"}, status=404)
    try:
        return Response(asdict(costear(r)))
    except ErrorCosteo as err:
        return Response({"error": str(err)}, status=400)


# ====================================================================== producción, ensambles y existencias
def _orden_json(o):
    return {
        "id": o.id, "numero": o.numero, "tipo": o.get_tipo_display(), "estado": o.estado,
        "estado_nombre": o.get_estado_display(), "receta": o.receta.nombre if o.receta_id else None,
        "producto": f"{o.producto_resultado.producto.codigo} {o.producto_resultado.producto.nombre}",
        "unidad": o.producto_resultado.producto.unidad.nombre, "cantidad_planeada": o.cantidad_planeada,
        "cantidad_real": o.cantidad_real, "merma_pct": o.merma_pct, "costo_estandar": o.costo_estandar,
        "costo_real": o.costo_total, "costo_unitario": o.costo_unitario,
        "componentes": [{"id": c.id, "producto": c.producto.producto.nombre, "unidad": c.producto.producto.unidad.nombre,
                         "cantidad_estandar": c.cantidad_estandar, "cantidad": c.cantidad, "desviacion_pct": c.desviacion_pct,
                         "costo_estandar": c.costo_estandar, "costo": c.costo}
                        for c in o.componentes.select_related("producto__producto__unidad")],
        "asiento": [{"etapa": a.etapa, "cuenta": f"{a.cuenta.codigo} {a.cuenta.nombre}" if a.cuenta_id else None,
                     "descripcion": a.descripcion, "debito": a.debito, "credito": a.credito}
                    for a in o.asiento.select_related("cuenta")],
    }


def _puede_operar(request, e):
    return rol_en(request, e) in ("ADM", "CON", "AUX")


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def ordenes_produccion(request):
    """GET: órdenes de la empresa. POST {receta, cantidad, notas}: nueva orden con la receta estándar."""
    from .models import OrdenProduccion, Receta
    from .produccion import ErrorProduccion, planear

    e = empresa_activa(request)
    if request.method == "GET":
        qs = OrdenProduccion.objects.filter(empresa=e).select_related("receta", "producto_resultado__producto__unidad")
        if request.query_params.get("estado"):
            qs = qs.filter(estado=request.query_params["estado"])
        return Response([_orden_json(o) for o in qs[:200]])
    if not _puede_operar(request, e):
        return Response({"error": "No tiene permiso para producir"}, status=403)
    receta = Receta.objects.filter(empresa=e, pk=request.data.get("receta")).first()
    if receta is None:
        return Response({"error": "Receta no encontrada"}, status=404)
    try:
        o = planear(receta, request.data.get("cantidad"), request.user, notas=request.data.get("notas", ""))
    except (ErrorProduccion, TypeError, ArithmeticError) as err:
        return Response({"error": str(err) or "Cantidad no válida"}, status=400)
    return Response(_orden_json(o), status=201)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def ejecutar_orden(request, pk, paso):
    """
    paso = iniciar: {ajustes: {componente_id: cantidad usada}, adicionales: [{producto, cantidad}]}
    paso = terminar: {cantidad_real}
    """
    from .models import OrdenProduccion
    from .produccion import ErrorProduccion, anular, iniciar, terminar

    e = empresa_activa(request)
    if not _puede_operar(request, e):
        return Response({"error": "No tiene permiso para producir"}, status=403)
    o = OrdenProduccion.objects.filter(empresa=e, pk=pk).first()
    if o is None:
        return Response({"error": "Orden no encontrada"}, status=404)
    try:
        if paso == "iniciar":
            productos = {p.id: p for p in ProductoEmpresa.objects.filter(empresa=e)}
            adicionales = [(productos[int(a["producto"])], a["cantidad"]) for a in request.data.get("adicionales", [])
                           if int(a["producto"]) in productos]
            r = iniciar(o, request.data.get("ajustes", {}), adicionales)
        elif paso == "terminar":
            r = terminar(o, request.data.get("cantidad_real"))
        elif paso == "anular":
            anular(o)
            return Response({**_orden_json(o), "avisos": []})
        else:
            return Response({"error": "Paso no válido"}, status=404)
    except (ErrorProduccion, KeyError, TypeError, ValueError, ArithmeticError) as err:
        return Response({"error": str(err) or "Datos no válidos"}, status=400)
    o.refresh_from_db()
    return Response({**_orden_json(o), "avisos": r.avisos})


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def ensamble(request):
    """{producto, cantidad, componentes: [{producto, cantidad por unidad}]}"""
    from .produccion import ErrorProduccion, ensamblar

    e = empresa_activa(request)
    if not _puede_operar(request, e):
        return Response({"error": "No tiene permiso para ensamblar"}, status=403)
    productos = {p.id: p for p in ProductoEmpresa.objects.filter(empresa=e).select_related("producto")}
    try:
        resultado = productos[int(request.data.get("producto"))]
        componentes = [(productos[int(c["producto"])], c["cantidad"]) for c in request.data.get("componentes", [])]
        r = ensamblar(resultado, request.data.get("cantidad"), componentes, request.user, notas=request.data.get("notas", ""))
    except KeyError:
        return Response({"error": "Producto no encontrado en esta empresa"}, status=404)
    except (ErrorProduccion, TypeError, ValueError, ArithmeticError) as err:
        return Response({"error": str(err) or "Datos no válidos"}, status=400)
    return Response({**_orden_json(r.orden), "avisos": r.avisos}, status=201)


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def existencias(request):
    """Existencias y valor por producto, con su clase (materia prima, en proceso, terminado…)."""
    from django.db.models import Sum

    e = empresa_activa(request)
    saldos = {r["producto"]: r["t"] for r in
              MovimientoInventario.objects.filter(empresa=e).values("producto").annotate(t=Sum("cantidad"))}
    salida = []
    qs = ProductoEmpresa.objects.filter(empresa=e).select_related("producto__unidad")
    # ?todos=1: también los productos activos sin movimientos (para elegir componentes de un ensamble)
    qs = qs.filter(Q(pk__in=saldos) | Q(activo=True)) if request.query_params.get("todos") == "1" else qs.filter(pk__in=saldos)
    for p in qs:
        cantidad = saldos.get(p.id, Decimal("0"))
        salida.append({"id": p.id, "codigo": p.producto.codigo, "nombre": p.producto.nombre, "clase": p.get_clase_display(),
                       "clase_codigo": p.clase,
                       "unidad": p.producto.unidad.nombre, "existencia": cantidad, "costo_promedio": p.costo_promedio,
                       "valor": (cantidad * p.costo_promedio).quantize(Decimal("1")), "negativa": cantidad < 0})
    return Response(sorted(salida, key=lambda x: x["codigo"]))


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def informes_costos(request):
    """
    Informes de gestión de costos: ?informe=resumen|menu|compras|inventario|tiempo|todos&desde&hasta&punto&cobertura.
    Resumen (food cost teórico y real, prime cost, punto de equilibrio), ingeniería de menú, precios de compra con su
    impacto en recetas, rotación con pedido sugerido y mermas, ventas por hora, día y canal con tiempos de cocina.
    """
    from datetime import date

    from pos.models import PuntoVenta

    from . import informes_restaurante as IR

    e = empresa_activa(request)
    hoy = date.today()
    try:
        desde = date.fromisoformat(request.query_params.get("desde") or hoy.replace(day=1).isoformat())
        hasta = date.fromisoformat(request.query_params.get("hasta") or hoy.isoformat())
    except ValueError:
        return Response({"error": "Fechas no válidas (AAAA-MM-DD)."}, status=400)
    if hasta < desde or (hasta - desde).days > 400:
        return Response({"error": "Elija un rango de máximo un año."}, status=400)
    punto = PuntoVenta.objects.filter(empresa=e, pk=request.query_params.get("punto")).first() if request.query_params.get("punto") else None
    informe = request.query_params.get("informe", "todos")
    if informe == "inventario":
        cobertura = int(request.query_params.get("cobertura") or 7)
        return Response(IR.rotacion(e, desde, hasta, max(1, min(cobertura, 90))))
    funciones = {"resumen": IR.resumen, "menu": IR.ingenieria_menu, "tiempo": IR.ventas_tiempo, "todos": IR.todos}
    if informe == "compras":
        return Response(IR.precios_compra(e, desde, hasta))
    if informe not in funciones:
        return Response({"error": "Informe no válido."}, status=400)
    datos = funciones[informe](e, desde, hasta, punto)
    if informe == "todos":
        datos["puntos"] = [{"id": p.id, "nombre": p.nombre} for p in PuntoVenta.objects.filter(empresa=e, activo=True)]
    return Response(datos)


# ====================================================================== ABC y toma física
def _fechas(request, dias=90):
    from datetime import date, timedelta

    hoy = date.today()
    desde = date.fromisoformat(request.query_params.get("desde") or (hoy - timedelta(days=dias - 1)).isoformat())
    hasta = date.fromisoformat(request.query_params.get("hasta") or hoy.isoformat())
    if hasta < desde or (hasta - desde).days > 400:
        raise ValueError("Elija un rango de máximo un año.")
    return desde, hasta


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def abc(request):
    """?desde&hasta (por defecto los últimos 90 días) — clasificación ABC y frecuencia de conteo sugerida."""
    from .toma_fisica import clasificacion_abc

    try:
        desde, hasta = _fechas(request)
    except ValueError as x:
        return Response({"error": str(x) if "rango" in str(x) else "Fechas no válidas (AAAA-MM-DD)."}, status=400)
    return Response(clasificacion_abc(empresa_activa(request), desde, hasta))


def _supervisa(request, e):
    return rol_en(request, e) in ("ADM", "CON")


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def tomas(request):
    """GET: tomas de la empresa. POST {bodega, grupos[], clases[], productos[], notas}: congela el teórico y abre el conteo."""
    from empresas.models import Bodega

    from . import toma_fisica as TF
    from .models import TomaFisica

    e = empresa_activa(request)
    if request.method == "GET":
        sup = _supervisa(request, e)
        datos = []
        for t in TomaFisica.objects.filter(empresa=e).select_related("bodega")[:50]:
            d = TF.informe(t, ver_teorico=sup or t.estado != TomaFisica.Estado.CONTEO)
            d.pop("filas")
            datos.append(d)
        defecto_f, defecto_s = TF.cuentas_por_defecto(e)
        return Response({"tomas": datos, "supervisa": sup,
                         "cuentas": {"faltante": str(defecto_f or ""), "sobrante": str(defecto_s or "")}})
    if not _supervisa(request, e):
        return Response({"error": "Solo el contador o el administrador abre una toma física."}, status=403)
    d = request.data
    bodega = Bodega.objects.filter(sede__empresa=e, pk=d.get("bodega")).first() if d.get("bodega") else None
    clases = [c for c in (d.get("clases") or []) if c in ("A", "B", "C")]
    try:
        t = TF.crear(e, request.user, bodega, grupos=[int(g) for g in d.get("grupos") or []], clases=clases,
                     productos=[int(p) for p in d.get("productos") or []], notas=d.get("notas") or "")
    except TF.ErrorToma as x:
        return Response({"error": str(x)}, status=400)
    return Response(TF.informe(t), status=201)


@api_view(["GET", "POST"])
@parser_classes([MultiPartParser, JSONParser])
@permission_classes([ConEmpresaActiva, ConModulo(COSTOS)])
def toma(request, pk, paso=""):
    """
    GET: la toma (a ciegas para quien solo cuenta). GET plantilla: Excel para contar.
    POST conteo {conteos:[{producto, contado, observacion}]} · importar (archivo) · quitar {producto} ·
    aplicar {cuenta_faltante, cuenta_sobrante} · anular.
    """
    from django.http import HttpResponse

    from empresas.models import CuentaPUC

    from . import toma_fisica as TF
    from .models import TomaFisica

    e = empresa_activa(request)
    t = TomaFisica.objects.filter(empresa=e, pk=pk).first()
    if t is None:
        return Response({"error": "La toma no existe."}, status=404)
    sup = _supervisa(request, e)
    ver = lambda: Response(TF.informe(t, ver_teorico=sup or t.estado != TomaFisica.Estado.CONTEO))  # noqa: E731
    if request.method == "GET":
        if paso == "plantilla":
            r = HttpResponse(TF.plantilla(t), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            r["Content-Disposition"] = f'attachment; filename="toma-{t.numero}.xlsx"'
            return r
        return ver()
    try:
        if paso == "conteo":
            TF.registrar_conteo(t, request.data.get("conteos") or [], request.user)
        elif paso == "importar":
            if "archivo" not in request.FILES:
                return Response({"error": "Adjunte la plantilla diligenciada."}, status=400)
            TF.importar(t, request.FILES["archivo"], request.user)
        elif paso in ("quitar", "aplicar", "anular"):
            if not sup:
                return Response({"error": "Solo el contador o el administrador puede hacerlo."}, status=403)
            if paso == "quitar":
                TF.quitar_linea(t, int(request.data.get("producto") or 0))
            elif paso == "anular":
                TF.anular(t)
            else:
                cuenta = lambda k: CuentaPUC.objects.filter(empresa=e, pk=request.data.get(k), movimiento=True).first() if request.data.get(k) else None  # noqa: E731
                TF.aplicar(t, request.user, cuenta("cuenta_faltante"), cuenta("cuenta_sobrante"))
        else:
            return Response({"error": "Acción no válida."}, status=400)
    except (TF.ErrorToma, TF.ErrorProduccion, ValueError, ArithmeticError) as x:
        return Response({"error": str(x)}, status=400)
    t.refresh_from_db()
    return ver()
