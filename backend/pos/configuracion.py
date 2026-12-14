"""
Configuración del POS desde la app (sin entrar al admin): un editor genérico por recurso.

Cada recurso declara su modelo, cómo llega a la empresa y qué campos se editan. Al guardar:
- toda llave foránea se verifica contra la empresa activa (no se puede apuntar a datos de otra empresa);
- se ejecutan las validaciones del modelo (full_clean): cuenta 28 de propinas, resolución del tipo
  correcto, zona del mismo punto, etc.;
- borrar algo en uso responde con un mensaje claro (mejor desactivarlo).
"""
from django.core.exceptions import ValidationError as ErrorDjango
from django.db import transaction
from django.db.models import ProtectedError
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from empresas.models import Bodega, CuentaPUC, FormaPago, Sede, TipoComprobante
from empresas.modulos import POS, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en
from facturacion_electronica.models import ConfiguracionEmisor, ResolucionNumeracion, TipoDocumentoElectronico
from inventario.models import ProductoEmpresa, Receta, UnidadMedida

from .models import (
    CategoriaCarta, Domicilio, GrupoSeleccion, Impresora, Impuesto, IntegracionDomicilios, ItemCarta, ListaPrecios, Mesa,
    Modo,
    OpcionSeleccion, Plataforma, PrecioLista, PuntoVenta, RutaImpresion, SeleccionItem, Zona,
)

# Cómo llega cada modelo a su empresa (para filtrar y para validar referencias)
EMPRESA_DE = {
    PuntoVenta: "empresa", Zona: "punto_venta__empresa", Mesa: "punto_venta__empresa",
    Impresora: "punto_venta__empresa", RutaImpresion: "punto_venta__empresa", CategoriaCarta: "empresa",
    ItemCarta: "empresa", ListaPrecios: "empresa", PrecioLista: "lista__empresa", GrupoSeleccion: "empresa", OpcionSeleccion: "grupo__empresa", SeleccionItem: "item__empresa",
    ResolucionNumeracion: "emisor__empresa", IntegracionDomicilios: "punto_venta__empresa",
    CuentaPUC: "empresa", Sede: "empresa", Bodega: "sede__empresa", TipoComprobante: "empresa",
    FormaPago: "empresa", ProductoEmpresa: "empresa", Receta: "empresa",
}

RECURSOS = {
    "sedes": (Sede, ["nombre", "centro_costo", "municipio"]),
    "bodegas": (Bodega, ["sede", "nombre", "codigo_programa"]),
    "puntos": (PuntoVenta, [
        "nombre", "sede", "bodega", "facturacion", "resolucion", "tipo_comprobante", "maneja_inventario",
        "es_restaurante", "propina_sugerida", "cuenta_propinas", "recargo_domicilio_modo", "recargo_domicilio",
        "domicilio_por_defecto", "cuenta_recargo_domicilio", "cuenta_domicilio_propio", "cuenta_ingresos",
        "cuenta_inventario", "cuenta_costo", "lista_mesa", "lista_llevar", "lista_domicilio", "hora_apertura",
        "hora_cierre", "activo"]),
    "resoluciones": (ResolucionNumeracion, [
        "tipo_documento", "numero_resolucion", "fecha_resolucion", "prefijo", "desde", "hasta", "vigencia_desde",
        "vigencia_hasta", "activa"]),
    "zonas": (Zona, ["punto_venta", "nombre", "orden", "activa"]),
    "mesas": (Mesa, ["punto_venta", "zona", "nombre", "capacidad", "orden", "activa"]),
    "categorias": (CategoriaCarta, ["nombre", "orden"]),
    "carta": (ItemCarta, ["categoria", "nombre", "codigo", "precio", "tarifa_inc", "tarifa_iva", "impuesto_mesa",
                          "impuesto_llevar", "impuesto_domicilio", "receta", "producto", "favorito", "activo"]),
    "listas": (ListaPrecios, ["nombre", "activa"]),
    "precios-lista": (PrecioLista, ["lista", "item", "precio"]),
    "grupos": (GrupoSeleccion, ["nombre", "obligatorio", "minimo", "maximo"]),
    "opciones": (OpcionSeleccion, ["grupo", "nombre", "ajuste_precio", "producto", "receta", "cantidad", "unidad",
                                   "por_defecto", "orden"]),
    "selecciones-item": (SeleccionItem, ["item", "grupo", "orden"]),
    "impresoras": (Impresora, ["punto_venta", "nombre", "uso", "conexion", "direccion", "ancho_papel", "copias", "activa"]),
    "rutas": (RutaImpresion, ["punto_venta", "categoria", "impresora"]),
    "plataformas": (IntegracionDomicilios, ["punto_venta", "plataforma", "id_tienda", "secreto_credenciales",
                                            "forma_pago", "activa"]),
}
SOLO_LECTURA = {"resoluciones": ["consecutivo_actual"], "plataformas": ["ultima_sincronizacion"]}
CONFIGURA = ("ADM", "CON")


def _con_valor_por_defecto(modelo):
    """Campos que no aceptan vacío pero tienen valor por defecto (propina, recargo…): si el formulario los manda vacíos,
    se deja el valor que ya tenían (o el por defecto) en lugar de fallar con «no puede ser nulo»."""
    return {f.name for f in modelo._meta.concrete_fields if not f.null and f.has_default()}


def _serializador(modelo, campos, extra):
    meta = type("Meta", (), {"model": modelo, "fields": ["id", *campos, *extra], "read_only_fields": extra})
    por_defecto = _con_valor_por_defecto(modelo)

    def to_internal_value(self, data):
        if hasattr(data, "copy"):
            data = data.copy()
            for k in [k for k in data if k in por_defecto and data.get(k) in (None, "")]:
                data.pop(k)
        return serializers.ModelSerializer.to_internal_value(self, data)

    return type(f"{modelo.__name__}Config", (serializers.ModelSerializer,), {"Meta": meta, "to_internal_value": to_internal_value})


def _qs(modelo, empresa):
    return modelo.objects.filter(**{EMPRESA_DE[modelo]: empresa})


def _validar_referencias(instancia, empresa):
    for f in instancia._meta.concrete_fields:
        if f.many_to_one and f.related_model in EMPRESA_DE:
            valor = getattr(instancia, f.attname)
            if valor is not None and not _qs(f.related_model, empresa).filter(pk=valor).exists():
                raise ErrorDjango({f.name: "No existe en esta empresa."})


def _guardar(instancia, empresa):
    if hasattr(instancia, "empresa_id") and "empresa" in [f.name for f in instancia._meta.fields]:
        instancia.empresa = empresa
    if isinstance(instancia, ResolucionNumeracion) and not instancia.emisor_id:
        instancia.emisor, _ = ConfiguracionEmisor.objects.get_or_create(empresa=empresa)
    _validar_referencias(instancia, empresa)
    instancia.full_clean()
    instancia.save()
    return instancia


def _mensaje(e):
    if hasattr(e, "message_dict"):
        return {k if k != "__all__" else "error": v for k, v in e.message_dict.items()}
    return {"error": " ".join(e.messages)}


@api_view(["GET", "POST"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def recurso(request, nombre):
    e = empresa_activa(request)
    if rol_en(request, e) not in CONFIGURA:
        return Response({"error": "Solo el administrador o el contador configuran el POS."}, status=403)
    if nombre not in RECURSOS:
        return Response({"error": "Recurso no encontrado."}, status=404)
    modelo, campos = RECURSOS[nombre]
    S = _serializador(modelo, campos, SOLO_LECTURA.get(nombre, []))
    if request.method == "GET":
        qs = _qs(modelo, e)
        for filtro in ("punto_venta", "grupo", "item", "lista"):
            if request.query_params.get(filtro) and filtro in campos:
                qs = qs.filter(**{f"{filtro}_id": request.query_params[filtro]})
        return Response(S(qs.order_by("pk"), many=True).data)
    s = S(data=request.data)
    s.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            obj = _guardar(modelo(**s.validated_data), e)
    except ErrorDjango as err:
        return Response(_mensaje(err), status=400)
    return Response(S(obj).data, status=201)


@api_view(["GET", "PATCH", "DELETE"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def recurso_detalle(request, nombre, pk):
    e = empresa_activa(request)
    if rol_en(request, e) not in CONFIGURA:
        return Response({"error": "Solo el administrador o el contador configuran el POS."}, status=403)
    if nombre not in RECURSOS:
        return Response({"error": "Recurso no encontrado."}, status=404)
    modelo, campos = RECURSOS[nombre]
    obj = _qs(modelo, e).filter(pk=pk).first()
    if obj is None:
        return Response({"error": "No encontrado en esta empresa."}, status=404)
    S = _serializador(modelo, campos, SOLO_LECTURA.get(nombre, []))
    if request.method == "GET":
        return Response(S(obj).data)
    if request.method == "DELETE":
        try:
            obj.delete()
        except ProtectedError:
            return Response({"error": "No se puede borrar porque ya está en uso (ventas, cuentas o turnos). "
                                      "Desactívelo en su lugar."}, status=400)
        return Response(status=204)
    s = S(obj, data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    for campo, valor in s.validated_data.items():
        setattr(obj, campo, valor)
    try:
        with transaction.atomic():
            _guardar(obj, e)
    except ErrorDjango as err:
        return Response(_mensaje(err), status=400)
    return Response(S(obj).data)


def _choices(c):
    return [{"id": v, "nombre": n} for v, n in c.choices]


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def catalogos(request):
    """Todo lo que los formularios ofrecen para elegir, de la empresa activa, en una sola consulta."""
    e = empresa_activa(request)
    if rol_en(request, e) not in CONFIGURA:
        return Response({"error": "Solo el administrador o el contador configuran el POS."}, status=403)
    nombre = lambda qs, f=lambda o: str(o): [{"id": o.id, "nombre": f(o)} for o in qs]
    return Response({
        "sedes": nombre(Sede.objects.filter(empresa=e)),
        "bodegas": nombre(Bodega.objects.filter(sede__empresa=e)),
        "cuentas": nombre(CuentaPUC.objects.filter(empresa=e, movimiento=True, activa=True).order_by("codigo"),
                          lambda c: f"{c.codigo} {c.nombre}"),
        "tipos_comprobante": nombre(TipoComprobante.objects.filter(empresa=e, clase__in=["POS", "FV"]),
                                    lambda t: f"{t.clase} · {t.nombre}"),
        "formas_pago": nombre(FormaPago.objects.filter(empresa=e)),
        "recetas": nombre(Receta.objects.filter(empresa=e).exclude(estado="INA"), lambda r: f"{r.codigo} {r.nombre}"),
        "productos": nombre(ProductoEmpresa.objects.filter(empresa=e, activo=True).select_related("producto"),
                            lambda p: f"{p.producto.codigo} {p.producto.nombre}"),
        "unidades": nombre(UnidadMedida.objects.all(), lambda u: u.nombre),
        "facturacion": _choices(PuntoVenta.Facturacion), "modo": _choices(Modo), "domicilio": _choices(Domicilio),
        "uso_impresora": _choices(Impresora.Uso), "conexion_impresora": _choices(Impresora.Conexion),
        "plataforma": _choices(Plataforma), "impuesto": _choices(Impuesto),
        "listas": nombre(ListaPrecios.objects.filter(empresa=e)),
        "tipo_documento": [x for x in _choices(TipoDocumentoElectronico) if x["id"] in ("20", "01")],
    })


# --------------------------------------------------------------------------- carga masiva de la carta
def _puede(request):
    e = empresa_activa(request)
    if rol_en(request, e) not in CONFIGURA:
        return e, Response({"error": "Solo el administrador o el contador configuran el POS."}, status=403)
    return e, None


def _inc(request):
    from decimal import Decimal, InvalidOperation

    try:
        return Decimal(str(request.data.get("impoconsumo", "8")))
    except InvalidOperation:
        return Decimal("8")


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def carta_importar(request):
    from .importar_carta import importar_excel

    e, negado = _puede(request)
    if negado:
        return negado
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte la carta en Excel (.xlsx). Puede descargar la plantilla."}, status=400)
    return Response(importar_excel(archivo, e, _inc(request)).dict())


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def carta_desde_recetas(request):
    from .importar_carta import desde_recetas

    e, negado = _puede(request)
    if negado:
        return negado
    categoria = str(request.data.get("categoria") or "Platos")[:80]
    return Response(desde_recetas(e, categoria, _inc(request)).dict())


@api_view(["GET"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def carta_plantilla(request):
    from django.http import HttpResponse

    from .importar_carta import plantilla

    r = HttpResponse(plantilla(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    r["Content-Disposition"] = 'attachment; filename="plantilla-carta-kaizen.xlsx"'
    return r


# --------------------------------------------------------------------------- resoluciones desde la DIAN
@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(POS)])
def resoluciones_sincronizar(request):
    """
    Trae de la DIAN los rangos autorizados al NIT y al software de la empresa y actualiza las resoluciones.
    {agregar: [{numero_resolucion, prefijo, tipo}]} crea los rangos nuevos con el tipo elegido.
    """
    from facturacion_electronica.sincronizar_rangos import SinConexionDIAN, consultar, sincronizar

    e, negado = _puede(request)
    if negado:
        return negado
    agregar = {(str(x.get("numero_resolucion")), str(x.get("prefijo") or "")): str(x.get("tipo"))
               for x in request.data.get("agregar") or []}
    try:
        _, rangos = consultar(e)
        return Response(sincronizar(e, rangos, agregar))
    except SinConexionDIAN as x:
        return Response({"error": str(x)}, status=400)
    except ValueError as x:
        return Response({"error": str(x)}, status=400)
