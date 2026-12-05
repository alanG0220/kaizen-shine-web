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


class ConFirma(BasePermission):
    """Credenciales y resoluciones: las usa la facturación, el POS y también la contabilidad (documento soporte, RADIAN)."""
    message = "La empresa no tiene activa la contabilidad, la facturación electrónica ni el POS."

    def has_permission(self, request, view):
        return bool({"CONT", "FACT", "POS"} & set(activos(empresa_activa(request))))


PERMISOS_CONFIG = [ConEmpresaActiva, ConFirma]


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
@permission_classes(PERMISOS_CONFIG)
def resumen(request):
    e, c = _config(request)
    return Response(_resumen(e, c))


@api_view(["POST"])
@permission_classes(PERMISOS_CONFIG)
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
@permission_classes(PERMISOS_CONFIG)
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
@permission_classes(PERMISOS_CONFIG)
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
@permission_classes(PERMISOS_CONFIG)
def consultar(request, pk):
    d = _doc(request, pk)
    try:
        E.consultar(d)
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(d))


@api_view(["POST"])
@permission_classes(PERMISOS_CONFIG)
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
@permission_classes(PERMISOS_CONFIG)
def xml(request, pk):
    d = _doc(request, pk)
    r = HttpResponse(d.xml_firmado, content_type="application/xml")
    r["Content-Disposition"] = f'attachment; filename="{d.nombre_archivo}.xml"'
    return r


# --------------------------------------------------------------------------- facturas de venta y cuentas contables
CUENTAS_FE = ("cuenta_ingresos", "cuenta_devoluciones", "cuenta_cartera", "cuenta_contado", "cuenta_tarjeta", "cuenta_iva",
              "cuenta_inc")


def _cuentas_json(e, c):
    from .contable import sugerir_cuentas

    sug = sugerir_cuentas(e)
    texto = lambda x: f"{x.codigo} {x.nombre}" if x else ""  # noqa: E731
    return {k: {"id": getattr(c, f"{k}_id"), "texto": texto(getattr(c, k)), "sugerida": texto(sug[k]),
                "sugerida_id": sug[k].id if sug[k] else None} for k in CUENTAS_FE}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def cuentas(request):
    """Cuentas con las que se contabilizan las facturas de venta y sus notas. POST {campo: id de cuenta | null}."""
    from empresas.models import CuentaPUC

    e, c = _config(request, ("ADM", "CON") if request.method == "POST" else ("ADM", "CON", "AUX"))
    if request.method == "POST":
        for k in CUENTAS_FE:
            if k not in request.data:
                continue
            v = request.data[k]
            cuenta = CuentaPUC.objects.filter(empresa=e, pk=v, movimiento=True, activa=True).first() if v else None
            if v and cuenta is None:
                return Response({k: ["La cuenta no existe, no es de movimiento o está inactiva."]}, status=400)
            setattr(c, k, cuenta)
        c.save()
    return Response(_cuentas_json(e, c))


def _tarifas_permitidas(lineas):
    """Con una tabla nacional validada, solo se facturan las tarifas de IVA e impoconsumo que rigen hoy."""
    from tributario.alarmas import tarifas_para_facturar

    t = tarifas_para_facturar(date.today())
    if not t["validada"] or not (t["iva"] or t["inc"]):
        return None
    iva, inc = {x["tarifa"] for x in t["iva"]}, {x["tarifa"] for x in t["inc"]}
    for l in lineas:
        if l.iva and l.iva not in iva:
            return f"El IVA del {l.iva} % no está en las tarifas vigentes ({t['tabla']})."
        if l.inc and l.inc not in inc:
            return f"El impoconsumo del {l.inc} % no está en las tarifas vigentes ({t['tabla']})."
    return None


@api_view(["POST"])
@permission_classes(PERMISOS)
def factura(request):
    """Emite una factura electrónica de venta:
    {tercero, lineas: [{descripcion, cantidad, precio (sin impuestos), iva, inc, codigo}], forma_pago: 1 contado | 2 crédito,
     medio_pago, vence (AAAA-MM-DD, crédito), nota, resolucion (opcional)}."""
    from terceros.models import Tercero

    from .contable import parte_tercero
    from .models import TipoDocumentoElectronico

    e, c = _config(request, ("ADM", "CON", "AUX"))
    d = request.data
    t = Tercero.objects.filter(pk=d.get("tercero")).first()
    if t is None:
        return Response({"error": "Elija el cliente (tercero)."}, status=400)
    forma = str(d.get("forma_pago", "1"))
    if forma not in ("1", "2"):
        return Response({"error": "La forma de pago es 1 (contado) o 2 (crédito)."}, status=400)
    vence = str(d.get("vence") or "")
    if forma == "2":
        try:
            if date.fromisoformat(vence) < date.today():
                return Response({"error": "El vencimiento no puede ser anterior a hoy."}, status=400)
        except ValueError:
            return Response({"error": "Indique la fecha de vencimiento de la factura a crédito."}, status=400)
    rs = c.resoluciones.filter(tipo_documento=TipoDocumentoElectronico.FACTURA_VENTA, activa=True,
                               vigencia_desde__lte=date.today(), vigencia_hasta__gte=date.today())
    r = rs.filter(pk=d.get("resolucion")).first() if d.get("resolucion") else rs.order_by("-vigencia_hasta").first()
    if r is None:
        return Response({"error": "No hay una resolución de facturación electrónica vigente."}, status=400)
    try:
        lineas = _lineas(d.get("lineas"))
        if not lineas:
            return Response({"error": "Agregue al menos una línea."}, status=400)
        error = _tarifas_permitidas(lineas)
        if error:
            return Response({"error": error}, status=400)
        doc = E.emitir_factura(e, r, parte_tercero(t), lineas, forma_pago=forma, medio_pago=str(d.get("medio_pago") or "10")[:3],
                               vence=vence if forma == "2" else "", nota=str(d.get("nota", ""))[:500],
                               origen=f"fe.manual:{request.user.id}")
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(doc), status=201)


@api_view(["GET", "POST"])
@permission_classes(PERMISOS_CONFIG)
def clientes(request):
    """GET ?q=: busca clientes (terceros) por NIT o nombre. POST: crea uno con lo mínimo para facturarle."""
    from django.db.models import Q

    from empresas.plataforma import digito_verificacion
    from terceros.models import Tercero

    _config(request, ("ADM", "CON", "AUX"))
    if request.method == "GET":
        q = request.query_params.get("q", "").strip()
        if len(q) < 2:
            return Response([])
        qs = Tercero.objects.filter(Q(nit__startswith=q) | Q(nombre__icontains=q)).order_by("nombre")[:20]
        return Response([{"id": t.id, "nit": t.nit, "dv": t.dv, "nombre": t.nombre, "correo": t.correo} for t in qs])
    d = request.data
    nit = "".join(ch for ch in str(d.get("nit", "")) if ch.isdigit())
    nombre = " ".join(str(d.get("nombre", "")).split())
    if not nit or not nombre:
        return Response({"error": "Indique el NIT o cédula y el nombre del cliente."}, status=400)
    if Tercero.objects.filter(nit=nit).exists():
        return Response({"error": "Ese cliente ya existe: búsquelo por su NIT."}, status=400)
    juridica = str(d.get("tipo_persona", "1")) == "1"
    t = Tercero.objects.create(nit=nit, dv=digito_verificacion(nit) if juridica else "", nombre=nombre[:250],
                               tipo_persona="1" if juridica else "2", correo=str(d.get("correo", ""))[:254],
                               direccion=str(d.get("direccion", ""))[:200], municipio=str(d.get("municipio", ""))[:10],
                               telefono=str(d.get("telefono", ""))[:50])
    return Response({"id": t.id, "nit": t.nit, "dv": t.dv, "nombre": t.nombre, "correo": t.correo}, status=201)


# --------------------------------------------------------------------------- documento soporte
SUGERIDAS_DS = {"gasto": "519595", "por_pagar": "233595", "cuenta_retefuente": "236525", "cuenta_iva": "240810"}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS_CONFIG)
def documento_soporte(request):
    """GET: cuentas sugeridas y resoluciones de documento soporte. POST: emite el documento soporte de una compra a un no
    obligado a facturar: {tercero, lineas, forma_pago, medio_pago, no_residente, gasto, por_pagar, retefuente,
    cuenta_retefuente, cuenta_iva, nota, resolucion}."""
    from decimal import Decimal, InvalidOperation

    from contabilidad.activos import cuenta_de_movimiento
    from empresas.models import CuentaPUC
    from terceros.models import Tercero

    from .contable import parte_tercero
    from .models import TipoDocumentoElectronico

    e, c = _config(request, ("ADM", "CON", "AUX"))
    rs = c.resoluciones.filter(tipo_documento=TipoDocumentoElectronico.DOCUMENTO_SOPORTE, activa=True,
                               vigencia_desde__lte=date.today(), vigencia_hasta__gte=date.today())
    if request.method == "GET":
        sug = {k: cuenta_de_movimiento(e, v) for k, v in SUGERIDAS_DS.items()}
        return Response({"resoluciones": [{"id": r.id, "texto": f"{r.prefijo} {r.numero_resolucion} ({r.consecutivo_actual}/{r.hasta})"} for r in rs],
                         "sugeridas": {k: v and {"id": v.id, "texto": f"{v.codigo} {v.nombre}"} for k, v in sug.items()},
                         "documentos": [_doc_json(d) for d in DocumentoElectronico.objects.filter(
                             empresa=e, tipo=TipoDocumentoElectronico.DOCUMENTO_SOPORTE)[:50]]})
    d = request.data
    t = Tercero.objects.filter(pk=d.get("tercero")).first()
    if t is None:
        return Response({"error": "Elija el vendedor (no obligado a facturar)."}, status=400)
    r = rs.filter(pk=d.get("resolucion")).first() if d.get("resolucion") else rs.order_by("-vigencia_hasta").first()
    if r is None:
        return Response({"error": "No hay una resolución de documento soporte vigente. Regístrela en Facturación electrónica › "
                                  "Resoluciones (tipo «Documento soporte»)."}, status=400)
    try:
        retencion = Decimal(str(d.get("retefuente") or 0))
    except InvalidOperation:
        return Response({"error": "Retención no válida."}, status=400)
    contable = {}
    for k in ("gasto", "por_pagar", "cuenta_retefuente", "cuenta_iva"):
        if d.get(k):
            if not CuentaPUC.objects.filter(empresa=e, pk=d[k], movimiento=True, activa=True).exists():
                return Response({"error": f"La cuenta de {k.replace('_', ' ')} no es una cuenta de movimiento activa."}, status=400)
            contable[k] = int(d[k])
    contable["retefuente"] = str(retencion)
    try:
        lineas = _lineas(d.get("lineas"))
        if not lineas:
            return Response({"error": "Agregue al menos una línea."}, status=400)
        base = sum((l.base for l in lineas), Decimal(0))
        if retencion < 0 or retencion > base:
            return Response({"error": "La retención no puede ser negativa ni mayor que el valor de la compra."}, status=400)
        if retencion and "cuenta_retefuente" not in contable:
            return Response({"error": "Elija la cuenta de la retención en la fuente."}, status=400)
        doc = E.emitir_documento_soporte(e, r, parte_tercero(t), lineas, forma_pago=str(d.get("forma_pago") or "1"),
                                         medio_pago=str(d.get("medio_pago") or "10")[:3], no_residente=bool(d.get("no_residente")),
                                         nota=str(d.get("nota", ""))[:500], contable=contable, origen=f"fe.ds:{request.user.id}")
    except E.ErrorEmision as err:
        return Response({"error": str(err)}, status=400)
    return Response(_doc_json(doc), status=201)
