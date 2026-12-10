"""
Eventos RADIAN en lote: acuse, recibo del bien/servicio, aceptación o reclamo.

El envío lo hace el software de facturación de la empresa (propio de Kaizen como
Proveedor Tecnológico, o el de un PT contratado). Este módulo valida, arma el lote,
lo envía por medio de un Enviador intercambiable y deja la trazabilidad.
"""
import uuid
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from documentos.models import Documento

from .models import EventoRADIAN

T = EventoRADIAN.Tipo
PREVIOS = {T.ACUSE: [], T.RECIBO_BIEN: [T.ACUSE], T.ACEPTACION: [T.ACUSE, T.RECIBO_BIEN], T.RECLAMO: [T.ACUSE, T.RECIBO_BIEN]}
EXCLUYENTES = {T.ACEPTACION: T.RECLAMO, T.RECLAMO: T.ACEPTACION}
# "Todo el ciclo": lo que el contador espera en la mayoría de facturas a crédito
CICLO_COMPLETO = [T.ACUSE, T.RECIBO_BIEN, T.ACEPTACION]


class Enviador:
    """Interfaz con el software de facturación. Devuelve (aceptado, cude, mensaje)."""

    def __init__(self, empresa):
        self.empresa = empresa

    def enviar(self, evento: EventoRADIAN):
        raise NotImplementedError


class EnviadorPendiente(Enviador):
    """PENDIENTE (Mateo): firmar el ApplicationResponse y enviarlo con el software de la empresa."""

    def enviar(self, evento):
        return False, "", "El software de facturación para eventos RADIAN aún no está configurado."


class EnviadorDIAN(Enviador):
    """Firma el ApplicationResponse con el certificado de la empresa y lo envía con SendEventUpdateStatus."""

    def enviar(self, evento):
        from django.utils import timezone as tz

        from .motor import emision as M
        from .motor import eventos as EV
        from .motor import firma as F
        from .motor import soap as SO
        from .motor.ubl import nombre_archivo

        config = getattr(self.empresa, "config_fe", None)
        falta = M.faltantes(config) if config else ["configuración de facturación electrónica"]
        if falta:
            return False, "", "Falta: " + ", ".join(falta) + "."
        doc = evento.documento
        if doc.tercero is None:
            return False, "", "La factura no tiene el emisor (proveedor) identificado."
        ambiente = config.ambiente
        ahora = tz.localtime()
        persona = EV.persona_desde_texto(evento.recibido_por) if evento.tipo == T.RECIBO_BIEN else None
        from .contable import parte_tercero

        ev = EV.Evento(numero=str(evento.pk), codigo=evento.tipo, fecha=f"{ahora:%Y-%m-%d}", hora=f"{ahora:%H:%M:%S}-05:00",
                       genera=M.parte_empresa(self.empresa), recibe=parte_tercero(doc.tercero),
                       factura_id=f"{doc.prefijo}{doc.numero}", cufe=doc.cufe, concepto_reclamo=evento.motivo_reclamo,
                       persona=persona)
        try:
            raiz, cude = EV.armar(ev, config.software_id, M.pin(config), ambiente, getattr(config, "nit_software", None) or None)
            cert = M.certificado(config)
            xml = F.bytes_xml(F.firmar(raiz, cert))
            nombre = nombre_archivo("ar", self.empresa.nit, ahora.year, evento.pk)
            r = SO.enviar_evento(f"z{nombre[2:]}.zip", M._zip(f"{nombre}.xml", xml), cert, ambiente)
        except (ValueError, M.ErrorEmision, SO.ErrorDIAN) as e:
            return False, "", str(e)
        mensaje = " · ".join(x for x in (r.codigo, r.descripcion, r.mensaje, *r.errores[:3]) if x) or "Sin respuesta"
        return r.valido, cude, mensaje


class EnviadorFalso(Enviador):
    def enviar(self, evento):
        return True, f"cude-{evento.tipo}-{evento.documento.cufe[:8]}", "Procesado correctamente"


@dataclass
class ResultadoLote:
    lote: str
    enviados: int = 0
    rechazados: int = 0
    omitidos: list = field(default_factory=list)
    avisos: list = field(default_factory=list)


def _vigentes(doc):
    return set(EventoRADIAN.objects.filter(documento=doc).exclude(estado__in=["REC", "ERR"]).values_list("tipo", flat=True))


def validar(doc, tipo):
    """Devuelve el motivo por el que NO se puede enviar el evento, o None si se puede."""
    if doc.tipo != Documento.Tipo.FACTURA:
        return "solo aplica a facturas de venta"
    if doc.forma_pago != "2":
        return "no es a crédito (RADIAN aplica a facturas a crédito)"
    # Sin XML también se puede: el evento solo usa el CUFE, el número, el emisor y la forma de pago, que trae
    # el listado de la DIAN. Para el recibo y la aceptación se avisa (ver enviar_lote).
    hechos = _vigentes(doc)
    if tipo in hechos:
        return "ya enviado"
    if EXCLUYENTES.get(tipo) in hechos:
        return "ya tiene " + ("reclamo" if tipo == T.ACEPTACION else "aceptación")
    faltan = [p for p in PREVIOS[tipo] if p not in hechos]
    if faltan:
        return "primero debe enviarse: " + ", ".join(T(p).label for p in faltan)
    return None


def enviar_lote(empresa, documentos, tipos, usuario, recibido_por="", motivo_reclamo=""):
    """
    Envía en lote los eventos `tipos` (en orden) para cada documento de la empresa.
    Ej. tipos=CICLO_COMPLETO hace acuse, recibo y aceptación de una vez.
    """
    config = getattr(empresa, "config_fe", None)
    if config is None:
        raise ValueError("La empresa no tiene configurado el software de facturación electrónica (RADIAN).")
    if T.RECLAMO in tipos and not motivo_reclamo:
        raise ValueError("El reclamo requiere un motivo.")
    if T.RECIBO_BIEN in tipos:
        from .motor.eventos import persona_desde_texto

        if persona_desde_texto(recibido_por) is None:
            raise ValueError("El recibo del bien o servicio requiere el nombre y el número de documento de quien recibe "
                             "(por ejemplo «Ana Pérez 52123456»).")
    enviador = import_string(getattr(settings, "RADIAN_ENVIADOR", "facturacion_electronica.radian.EnviadorDIAN"))(empresa)
    r = ResultadoLote(lote=uuid.uuid4().hex[:12])
    for doc in documentos.filter(empresa=empresa):
        for tipo in tipos:
            motivo = validar(doc, tipo)
            if motivo:
                r.omitidos.append(f"{doc.prefijo}{doc.numero} · {T(tipo).label}: {motivo}")
                if motivo != "ya enviado":
                    break  # no seguir con los siguientes eventos de esta factura
                continue
            if not doc.tiene_xml and tipo in (T.RECIBO_BIEN, T.ACEPTACION):
                r.avisos.append(f"{doc.prefijo}{doc.numero} · {T(tipo).label}: enviado sin XML (solo con el listado); "
                                "confirme que recibió el bien o el servicio y que la factura está correcta.")
            with transaction.atomic():
                ev = EventoRADIAN.objects.create(
                    documento=doc, tipo=tipo, creado_por=usuario, lote=r.lote,
                    recibido_por=recibido_por if tipo == T.RECIBO_BIEN else "",
                    motivo_reclamo=motivo_reclamo if tipo == T.RECLAMO else "",
                )
            ok, cude, msg = enviador.enviar(ev)
            ev.estado = EventoRADIAN.Estado.ENVIADO if ok else EventoRADIAN.Estado.RECHAZADO
            ev.cude, ev.mensaje, ev.enviado = cude, msg[:250], timezone.now()
            ev.save()
            if ok:
                r.enviados += 1
            else:
                r.rechazados += 1
                r.omitidos.append(f"{doc.prefijo}{doc.numero} · {T(tipo).label}: {msg}")
                break
    from actividad.models import registrar

    registrar(usuario, "radian", empresa=empresa, cantidad=r.enviados,
              detalle=f"RADIAN lote {r.lote}: {r.enviados} enviados, {r.rechazados} rechazados")
    return r


# ---------------- API ----------------
from rest_framework import serializers  # noqa: E402
from rest_framework.decorators import api_view, permission_classes  # noqa: E402

from empresas.modulos import CONTABILIDAD, ConModulo  # noqa: E402
from rest_framework.response import Response  # noqa: E402

from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en  # noqa: E402


class LoteEntrada(serializers.Serializer):
    documentos = serializers.ListField(child=serializers.IntegerField(), min_length=1, max_length=500)
    tipos = serializers.ListField(child=serializers.ChoiceField(choices=T.choices), required=False)
    ciclo_completo = serializers.BooleanField(default=False)
    recibido_por = serializers.CharField(required=False, allow_blank=True, max_length=150)
    motivo_reclamo = serializers.ChoiceField(choices=EventoRADIAN.MotivoReclamo.choices, required=False)


@api_view(["POST"])
@permission_classes([ConEmpresaActiva, ConModulo(CONTABILIDAD)])
def lote_radian(request):
    """Envía eventos RADIAN en lote para documentos de la empresa activa. Solo contador o administrador."""
    e = empresa_activa(request)
    if rol_en(request, e) not in ("ADM", "CON"):
        return Response({"error": "Solo el contador o un administrador envía eventos RADIAN"}, status=403)
    d = LoteEntrada(data=request.data)
    d.is_valid(raise_exception=True)
    tipos = CICLO_COMPLETO if d.validated_data["ciclo_completo"] else d.validated_data.get("tipos") or []
    if not tipos:
        return Response({"error": "Indique los eventos o ciclo_completo"}, status=400)
    tipos = sorted(set(tipos), key=lambda t: ["030", "032", "031", "033"].index(t))
    try:
        r = enviar_lote(e, Documento.objects.filter(pk__in=d.validated_data["documentos"]), tipos, request.user,
                        d.validated_data.get("recibido_por", ""), d.validated_data.get("motivo_reclamo", ""))
    except ValueError as err:
        return Response({"error": str(err)}, status=400)
    return Response(r.__dict__)
