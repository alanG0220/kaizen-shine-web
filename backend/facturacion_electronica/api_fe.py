"""API de facturación electrónica propia: credenciales, resoluciones, set de pruebas y documentos."""
from datetime import date

from django.http import HttpResponse
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from empresas.modulos import activos
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en

from .models import Ambiente, ConfiguracionEmisor, DocumentoElectronico, ResolucionNumeracion
from .motor import emision as E
from .motor.firma import ErrorCertificado


class ConFacturacion(BasePermission):
    message = "La empresa no tiene activo el módulo de facturación electrónica ni el POS."

    def has_permission(self, request, view):
        return bool({"FACT", "POS"} & set(activos(empresa_activa(request))))


PERMISOS = [ConEmpresaActiva, ConFacturacion]


def _config(request, roles=("ADM", "CON", "AUX")):
    e = empresa_activa(request)
    if rol_en(request, e) not in roles:
        raise PermissionDenied("La facturación electrónica la configura el administrador o el contador.")
    return e, ConfiguracionEmisor.objects.get_or_create(empresa=e)[0]


def _doc_json(d):
    return {"id": d.id, "tipo": d.get_tipo_display(), "numero": f"{d.prefijo}{d.numero}", "fecha": d.fecha,
            "adquirente": f"{d.adquirente_documento} {d.adquirente_nombre}", "total": d.total, "cufe": d.cufe,
            "estado": d.estado, "estado_nombre": d.get_estado_display(), "ambiente": d.get_ambiente_display(),
            "set_pruebas": d.set_pruebas, "respuesta": d.respuesta, "errores": d.errores.splitlines(),
            "codigo_tipo": d.tipo, "referencia": d.referencia and f"{d.referencia.prefijo}{d.referencia.numero}",
            "concepto": d.concepto}


def _resumen(e, c):
    return {
        "estado": c.estado, "estado_nombre": c.get_estado_display(), "ambiente": c.ambiente,
        "ambiente_nombre": c.get_ambiente_display(), "software_id": c.software_id, "tiene_pin": bool(c.pin_cifrado),
        "test_set_id": c.test_set_id, "certificado": c.certificado_cifrado and {"titular": c.certificado_titular, "vence": c.certificado_vence},
        "faltantes": E.faltantes(c),
        "resoluciones": [{"id": r.id, "tipo": r.get_tipo_documento_display(), "numero": r.numero_resolucion, "prefijo": r.prefijo,
                          "desde": r.desde, "hasta": r.hasta, "vigencia_hasta": r.vigencia_hasta, "actual": r.consecutivo_actual,
                          "tiene_clave": bool(r.clave_tecnica_cifrada), "activa": r.activa}
                         for r in c.resoluciones.all().order_by("-activa", "-vigencia_hasta")],
        "documentos": [_doc_json(d) for d in DocumentoElectronico.objects.filter(empresa=e)[:50]],
    }


@api_view(["GET"])
@permission_classes(PERMISOS)
def resumen(request):
    e, c = _config(request)
    return Response(_resumen(e, c))


@api_view(["POST"])
@permission_classes(PERMISOS)
def credenciales(request):
    """Multipart: software_id, pin, test_set_id y el certificado, de una de dos formas: archivo (.p12) y clave,
    o llave (.key generada con la CSR) + certificado (.cer/.crt/.p7b que entrega la entidad) [+ clave_llave].
    Lo secreto nunca se devuelve."""
    from .motor.firma import armar_p12

    e, c = _config(request, ("ADM", "CON"))
    d = request.data
    archivo, llave, cert = (request.FILES.get(k) for k in ("archivo", "llave", "certificado"))
    try:
        p12, clave = (archivo.read(), d.get("clave", "")) if archivo else (None, "")
        if not archivo and (llave or cert):
            if not (llave and cert):
                return Response({"error": "Adjunte la llave privada (.key) y el certificado (.cer) juntos."}, status=400)
            p12, clave = armar_p12(llave.read(), cert.read(), d.get("clave_llave", ""))
        E.guardar_credenciales(c, software_id=d.get("software_id") or None, pin=d.get("pin") or None,
                               p12=p12, clave_p12=clave, test_set_id=d.get("test_set_id") or None)
    except ErrorCertificado as err:
        return Response({"error": str(err)}, status=400)
    return Response(_resumen(e, c))


@api_view(["POST"])
@permission_classes(PERMISOS)
def resolucion(request):
    """Crea o actualiza una resolución de numeración con su clave técnica (cifrada)."""
    e, c = _config(request, ("ADM", "CON"))
    d = request.data
    try:
        r = ResolucionNumeracion.objects.filter(emisor=c, pk=d.get("id")).first() if d.get("id") else ResolucionNumeracion(emisor=c)
        if r is None:
            raise NotFound("Resolución no encontrada.")
        for campo in ("tipo_documento", "numero_resolucion", "fecha_resolucion", "prefijo", "vigencia_desde", "vigencia_hasta"):
            if campo in d:
                setattr(r, campo, d[campo])
        for campo in ("desde", "hasta"):
            if campo in d:
                setattr(r, campo, int(d[campo]))
        if d.get("clave_tecnica"):
            r.clave_tecnica_cifrada = E.cifrar(d["clave_tecnica"].strip())
        if "activa" in d:
            r.activa = bool(d["activa"])
        r.full_clean()
        r.save()
    except (ValueError, TypeError):
        return Response({"error": "Revise los números del rango."}, status=400)
    except Exception as err:  # noqa: BLE001 — ValidationError del modelo
        if hasattr(err, "message_dict"):
            return Response(err.message_dict, status=400)
        raise
    return Response(_resumen(e, c))


@api_view(["POST"])
@permission_classes(PERMISOS)
def ambiente(request):
    """Pasar a producción: solo el administrador, y solo con todo listo."""
    e, c = _config(request, ("ADM",))
    nuevo = request.data.get("ambiente")
    if nuevo not in Ambiente.values:
        return Response({"error": "Ambiente no válido."}, status=400)
    if nuevo == Ambiente.PRODUCCION:
        if E.faltantes(c):
            return Response({"error": "Falta: " + ", ".join(E.faltantes(c)) + "."}, status=400)
        if not c.resoluciones.filter(activa=True, tipo_documento="01", vigencia_hasta__gte=date.today()).exists():
            return Response({"error": "Falta una resolución de facturación vigente con su clave técnica."}, status=400)
        c.estado = ConfiguracionEmisor.Estado.PRODUCCION
    c.ambiente = nuevo
    c.save()
    return Response(_resumen(e, c))


@api_view(["POST"])
@permission_classes(PERMISOS)
def set_pruebas(request):
    e, c = _config(request, ("ADM", "CON"))
    try:
        cantidad = max(1, min(int(request.data.get("cantidad", 8)), 30))
        notas = max(0, min(int(request.data.get("notas", 0)), cantidad))
        docs = E.set_de_pruebas(e, cantidad, notas)
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    c.estado = ConfiguracionEmisor.Estado.SET_PRUEBAS
    c.save(update_fields=["estado"])
    return Response({"enviados": len(docs), "errores": [d.errores for d in docs if d.estado == "ERR"], **_resumen(e, c)})


def _doc(request, pk):
    e, c = _config(request)
    d = DocumentoElectronico.objects.filter(empresa=e, pk=pk).first()
    if d is None:
        raise NotFound("Documento no encontrado.")
    return d


@api_view(["POST"])
@permission_classes(PERMISOS)
def consultar(request, pk):
    d = _doc(request, pk)
    try:
        E.consultar(d)
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(d))


@api_view(["POST"])
@permission_classes(PERMISOS)
def reenviar(request, pk):
    d = _doc(request, pk)
    if d.estado == DocumentoElectronico.Estado.ACEPTADO:
        return Response({"error": "El documento ya fue aceptado."}, status=400)
    try:
        E.transmitir(d)
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(d))


def _lineas(datos):
    from decimal import Decimal, InvalidOperation

    from .motor import ubl as U

    lineas = []
    try:
        for i, l in enumerate(datos or [], 1):
            lineas.append(U.Linea(str(l.get("descripcion") or f"Línea {i}")[:300], Decimal(str(l.get("cantidad", 1))),
                                  Decimal(str(l["precio"])), codigo=str(l.get("codigo", ""))[:50],
                                  iva=Decimal(str(l.get("iva", 0))), inc=Decimal(str(l.get("inc", 0)))))
    except (KeyError, InvalidOperation, TypeError, AttributeError):
        raise E.ErrorEmision("Cada línea necesita al menos el precio unitario sin impuestos (y cantidad, IVA o INC si aplica).")
    if any(l.cantidad <= 0 or l.precio < 0 for l in lineas):
        raise E.ErrorEmision("Las cantidades deben ser mayores que cero y los precios no pueden ser negativos.")
    return lineas


@api_view(["POST"])
@permission_classes(PERMISOS)
def nota(request, pk):
    """Nota crédito o débito sobre una factura: {clase: NC|ND, concepto, descripcion, lineas: [...]}."""
    _config(request, ("ADM", "CON"))
    d = _doc(request, pk)
    try:
        n = E.emitir_nota(d, str(request.data.get("clase", "")).upper(), str(request.data.get("concepto", "")),
                          _lineas(request.data.get("lineas")), str(request.data.get("descripcion", ""))[:500],
                          origen=f"fe.manual:{request.user.id}")
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(n), status=201)


@api_view(["GET"])
@permission_classes(PERMISOS)
def conceptos(request):
    from .motor import ubl as U

    return Response({"NC": U.CONCEPTOS_NC, "ND": U.CONCEPTOS_ND})


@api_view(["GET"])
@permission_classes(PERMISOS)
def xml(request, pk):
    d = _doc(request, pk)
    r = HttpResponse(d.xml_firmado, content_type="application/xml")
    r["Content-Disposition"] = f'attachment; filename="{d.nombre_archivo}.xml"'
    return r
