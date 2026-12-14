"""API de nómina (módulo NOM). Todo se limita a la empresa activa (X-Empresa); el cliente no entra."""
import calendar
from datetime import date

from django.core.exceptions import ValidationError as ErrorModelo
from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from empresas.models import Sede
from empresas.modulos import NOMINA, ConModulo
from empresas.tenancy import ConEmpresaActiva, empresa_activa, rol_en

from . import entidades as ENT
from . import liquidar as L
from . import reglas as R
from .models import (Concepto, ConfiguracionNomina, Empleado, Liquidacion, Novedad, ParametroAnual,
                     Periodo)

PERMISOS = [ConEmpresaActiva, ConModulo(NOMINA)]
OPERA = ("ADM", "CON", "AUX")  # empleados y novedades
APRUEBA = ("ADM", "CON")  # aprobar, contabilizar y configurar


def _rol(request, roles=OPERA):
    e = empresa_activa(request)
    if rol_en(request, e) not in roles:
        raise PermissionDenied("Esta acción de nómina es del administrador o el contador." if roles == APRUEBA
                               else "La nómina la maneja el equipo contable de la empresa.")
    return e


def _obj(modelo, empresa, pk, campo="empresa"):
    o = modelo.objects.filter(pk=pk, **{campo: empresa}).first()
    if o is None:
        raise NotFound("No encontrado en esta empresa.")
    return o


def _guardar(obj):
    try:
        obj.full_clean()
    except ErrorModelo as e:
        raise serializers.ValidationError(e.message_dict if hasattr(e, "message_dict") else {"error": e.messages})
    obj.save()
    return obj


def _opciones(choices):
    return [{"id": v, "nombre": n} for v, n in choices]


# --------------------------------------------------------------------------- resumen y configuración
@api_view(["GET"])
@permission_classes(PERMISOS)
def resumen(request):
    return Response(_resumen(request, _rol(request)))


def _esquema_cuentas():
    """Cuentas fijas de la nómina (no se editan): gasto por área y pasivo por concepto con auxiliar por entidad."""
    gastos = [{"concepto": Concepto(c).label, "adm": "5105" + s, "ven": "5205" + s, "cos": "7205" + s}
              for c, s in L.SUBCUENTA_GASTO.items() if c != "VAP"]
    por_entidad = {"SAP": "una auxiliar por EPS", "PEP": "una auxiliar por fondo de pensión", "ARP": "auxiliar de la ARL",
                   "PAP": "auxiliar por caja, ICBF y SENA", "CEP": "una auxiliar por fondo de cesantías"}
    pasivos = [{"concepto": Concepto(c).label, "cuenta": f"{cod} {L.NOMBRE_PASIVO[cod]}", "auxiliar": por_entidad.get(c, "")}
               for c, cod in L.PASIVO.items()]
    return {"gastos": gastos, "pasivos": pasivos}


def _resumen(request, e):
    hoy = date.today()
    p = ParametroAnual.objects.filter(anio=hoy.year).first()
    config = ConfiguracionNomina.objects.get_or_create(empresa=e)[0]
    return {
        "puede_aprobar": rol_en(request, e) in APRUEBA,
        "parametros": p and {"anio": p.anio, "salario_minimo": p.salario_minimo, "auxilio_transporte": p.auxilio_transporte,
                             "uvt": p.uvt, "horas_semana": R.horas_semana(hoy), "recargo_dominical": R.recargo_dominical(hoy) * 100},
        "config": {"exonerada_aportes": config.exonerada_aportes, "arl": config.arl, "caja": config.caja},
        "esquema_cuentas": _esquema_cuentas(),
        "entidades": {k: [n for n, _ in v] for k, v in ENT.LISTAS.items()},
        "sedes": [{"id": s.id, "nombre": str(s)} for s in Sede.objects.filter(empresa=e)],
        "opciones": {"tipo_documento": _opciones(Empleado.TipoDocumento.choices), "contrato": _opciones(Empleado.Contrato.choices),
                     "clase_riesgo": _opciones(Empleado.Riesgo.choices), "area": _opciones(Empleado.Area.choices), "novedad": _opciones(Novedad.Tipo.choices),
                     "horas": Novedad.HORAS, "dias": Novedad.DIAS},
        "periodos": [_periodo_corto(x) for x in Periodo.objects.filter(empresa=e)[:36]],
    }


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([MultiPartParser])
def importar_empleados(request):
    """GET: plantilla. POST multipart {archivo, registrar, actualizar}: carga de empleados desde Excel."""
    from django.http import HttpResponse

    from . import importar as I

    e = _rol(request, APRUEBA)
    if request.method == "GET":
        r = HttpResponse(I.plantilla(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = 'attachment; filename="plantilla-empleados-kaizen.xlsx"'
        return r
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith((".xlsx", ".xlsm")):
        return Response({"error": "Adjunte el Excel de empleados (.xlsx)."}, status=400)
    si = lambda k: str(request.data.get(k, "")).lower() in ("1", "true", "si")  # noqa: E731
    return Response(I.importar(e, archivo, registrar=si("registrar"), actualizar=si("actualizar")).dict())


@api_view(["POST"])
@permission_classes(PERMISOS)
def leer_adres(request):
    """Interpreta el resultado de ADRES que la persona pegó (Kaizen no consulta ADRES: tiene captcha)."""
    from . import adres

    _rol(request)  # quien crea empleados
    texto = str(request.data.get("texto") or "")
    if len(texto) > 20000:
        return Response({"error": "El texto es demasiado largo."}, status=400)
    return Response(adres.leer(texto, request.data.get("documento") or ""))


@api_view(["PUT"])
@permission_classes(PERMISOS)
def configuracion(request):
    e = _rol(request, APRUEBA)
    config = ConfiguracionNomina.objects.get_or_create(empresa=e)[0]
    if "exonerada_aportes" in request.data:
        config.exonerada_aportes = bool(request.data["exonerada_aportes"])
    for campo in ("arl", "caja"):
        if campo in request.data:
            setattr(config, campo, " ".join(str(request.data[campo] or "").split())[:80])
    config.save()
    return Response(_resumen(request, e))


# --------------------------------------------------------------------------- empleados
class EmpleadoSerializer(serializers.ModelSerializer):
    nombre = serializers.CharField(read_only=True)
    cuenta_bancaria = serializers.SerializerMethodField()

    class Meta:
        model = Empleado
        exclude = ["empresa"]

    def get_cuenta_bancaria(self, obj):
        from contabilidad.models import CuentaBancariaTercero
        from terceros.models import Tercero

        t = Tercero.objects.filter(nit=obj.documento).first()
        c = t and CuentaBancariaTercero.objects.filter(empresa=obj.empresa, tercero=t, principal=True).first()
        return {"banco": c.banco, "tipo": c.tipo, "numero": c.numero} if c else None


def _guardar_cuenta(request, obj):
    """La cuenta para pagarle va en la misma ficha: {banco, tipo_cuenta, numero_cuenta}."""
    from .documentos import ErrorDocumento, guardar_cuenta

    if request.data.get("numero_cuenta"):
        try:
            guardar_cuenta(obj, request.data.get("banco"), request.data.get("tipo_cuenta") or "AHO", request.data["numero_cuenta"])
        except ErrorDocumento as x:
            raise serializers.ValidationError({"numero_cuenta": [str(x)]})


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
def empleados(request):
    e = _rol(request)
    if request.method == "GET":
        qs = Empleado.objects.filter(empresa=e)
        if request.query_params.get("activos") == "1":
            qs = qs.filter(activo=True)
        return Response(EmpleadoSerializer(qs, many=True).data)
    s = EmpleadoSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    if s.validated_data.get("sede") and s.validated_data["sede"].empresa_id != e.id:
        raise serializers.ValidationError({"sede": ["No es de esta empresa."]})
    if Empleado.objects.filter(empresa=e, documento=s.validated_data["documento"]).exists():
        raise serializers.ValidationError({"documento": ["Ya hay un empleado con ese documento."]})
    with transaction.atomic():
        obj = _guardar(Empleado(empresa=e, **s.validated_data))
        _guardar_cuenta(request, obj)
    return Response(EmpleadoSerializer(obj).data, status=201)


@api_view(["GET", "PATCH"])
@permission_classes(PERMISOS)
def empleado(request, pk):
    e = _rol(request)
    obj = _obj(Empleado, e, pk)
    if request.method == "PATCH":
        s = EmpleadoSerializer(obj, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        if s.validated_data.get("sede") and s.validated_data["sede"].empresa_id != e.id:
            raise serializers.ValidationError({"sede": ["No es de esta empresa."]})
        for k, v in s.validated_data.items():
            setattr(obj, k, v)
        _guardar(obj)
        _guardar_cuenta(request, obj)
    return Response(EmpleadoSerializer(obj).data)


# --------------------------------------------------------------------------- periodos
def _periodo_corto(p):
    return {"id": p.id, "tipo": p.tipo, "desde": p.desde, "hasta": p.hasta, "estado": p.estado,
            "estado_nombre": p.get_estado_display(), "nombre": str(p)}


class NuevoPeriodo(serializers.Serializer):
    tipo = serializers.ChoiceField(choices=Periodo.Tipo.choices)
    anio = serializers.IntegerField(min_value=2024, max_value=2100)
    mes = serializers.IntegerField(min_value=1, max_value=12)
    quincena = serializers.IntegerField(min_value=1, max_value=2, required=False)


@api_view(["POST"])
@permission_classes(PERMISOS)
def periodos(request):
    """Crea el periodo de un mes o una quincena: {tipo, anio, mes, quincena}."""
    e = _rol(request)
    s = NuevoPeriodo(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    ultimo = calendar.monthrange(d["anio"], d["mes"])[1]
    if d["tipo"] == Periodo.Tipo.MENSUAL:
        desde, hasta = date(d["anio"], d["mes"], 1), date(d["anio"], d["mes"], ultimo)
    else:
        q = d.get("quincena") or 1
        desde, hasta = (date(d["anio"], d["mes"], 1), date(d["anio"], d["mes"], 15)) if q == 1 else \
                       (date(d["anio"], d["mes"], 16), date(d["anio"], d["mes"], ultimo))
    if Periodo.objects.filter(empresa=e, desde__lte=hasta, hasta__gte=desde).exists():
        return Response({"error": "Ya existe un periodo de nómina que cubre esas fechas."}, status=400)
    if R.parametros(hasta.year, falla=False) is None:
        return Response({"error": f"Faltan los parámetros de nómina de {hasta.year} (salario mínimo, auxilio y UVT)."}, status=400)
    p = Periodo.objects.create(empresa=e, tipo=d["tipo"], desde=desde, hasta=hasta)
    return Response(_periodo_corto(p), status=201)


def _novedad_json(n):
    return {"id": n.id, "empleado": n.empleado_id, "empleado_nombre": n.empleado.nombre, "tipo": n.tipo,
            "tipo_nombre": n.get_tipo_display(), "fecha": n.fecha, "cantidad": n.cantidad, "valor": n.valor,
            "descripcion": n.descripcion}


@api_view(["GET", "DELETE"])
@permission_classes(PERMISOS)
def periodo(request, pk):
    e = _rol(request)
    p = _obj(Periodo, e, pk)
    if request.method == "DELETE":
        if p.estado == Periodo.Estado.APROBADO:
            return Response({"error": "Un periodo aprobado no se borra."}, status=400)
        p.delete()
        return Response(status=204)
    return Response(_detalle(p))


def _detalle(p):
    liqs = list(p.liquidaciones.select_related("empleado"))
    datos = {**_periodo_corto(p), "avisos": [a for a in p.avisos.splitlines() if a],
             "novedades": [_novedad_json(n) for n in p.novedades.select_related("empleado")],
             "liquidaciones": [{"id": l.id, "empleado": l.empleado_id, "nombre": l.empleado.nombre, "documento": l.empleado.documento,
                                "dias": l.dias, "ibc": l.ibc, "devengado": l.devengado, "deducido": l.deducido, "neto": l.neto,
                                "aportes": l.aportes, "provisiones": l.provisiones, "costo": l.costo} for l in liqs]}
    datos["totales"] = {k: sum(x[k] for x in datos["liquidaciones"]) for k in
                        ("devengado", "deducido", "neto", "aportes", "provisiones", "costo")}
    if p.estado == Periodo.Estado.APROBADO:
        movs, faltan = list(p.movimientos.select_related("cuenta")), []
    elif p.estado == Periodo.Estado.LIQUIDADO:
        movs, faltan = L.asiento(p)
    else:
        movs, faltan = [], []
    datos["asiento"] = [{"cuenta": str(m.cuenta) if m.cuenta else getattr(m, "etiqueta", None), "descripcion": m.descripcion,
                         "debito": m.debito, "credito": m.credito} for m in movs]
    datos["faltan_cuentas"] = faltan
    return datos


class NovedadSerializer(serializers.ModelSerializer):
    class Meta:
        model = Novedad
        fields = ["empleado", "tipo", "fecha", "cantidad", "valor", "descripcion"]


def _abierto(p):
    if p.estado == Periodo.Estado.APROBADO:
        raise serializers.ValidationError({"error": "El periodo ya está aprobado: no admite cambios."})


@api_view(["POST"])
@permission_classes(PERMISOS)
def novedades(request, pk):
    e = _rol(request)
    p = _obj(Periodo, e, pk)
    _abierto(p)
    s = NovedadSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    if s.validated_data["empleado"].empresa_id != e.id:
        raise serializers.ValidationError({"empleado": ["No es de esta empresa."]})
    fecha = s.validated_data.get("fecha")
    if fecha and not (p.desde <= fecha <= p.hasta):
        raise serializers.ValidationError({"fecha": ["Debe estar dentro del periodo."]})
    n = _guardar(Novedad(periodo=p, **s.validated_data))
    if p.estado == Periodo.Estado.LIQUIDADO:
        p.estado = Periodo.Estado.BORRADOR  # hay que volver a liquidar
        p.save(update_fields=["estado"])
    return Response(_novedad_json(n), status=201)


@api_view(["DELETE"])
@permission_classes(PERMISOS)
def novedad(request, pk):
    e = _rol(request)
    n = _obj(Novedad, e, pk, "periodo__empresa")
    _abierto(n.periodo)
    p = n.periodo
    n.delete()
    if p.estado == Periodo.Estado.LIQUIDADO:
        p.estado = Periodo.Estado.BORRADOR
        p.save(update_fields=["estado"])
    return Response(status=204)


@api_view(["POST"])
@permission_classes(PERMISOS)
def liquidar(request, pk):
    e = _rol(request)
    p = _obj(Periodo, e, pk)
    try:
        L.liquidar(p)
    except (L.ErrorNomina, ErrorModelo) as err:
        return Response({"error": str(err.messages[0] if hasattr(err, "messages") else err)}, status=400)
    return Response(_detalle(Periodo.objects.get(pk=p.pk)))


@api_view(["POST"])
@permission_classes(PERMISOS)
def aprobar(request, pk):
    e = _rol(request, APRUEBA)
    p = _obj(Periodo, e, pk)
    try:
        L.aprobar(p, request.user)
    except L.ErrorNomina as err:
        return Response({"error": str(err)}, status=400)
    return Response(_detalle(Periodo.objects.get(pk=p.pk)))


@api_view(["GET"])
@permission_classes(PERMISOS)
def desprendible(request, pk):
    """Comprobante de pago de un empleado en un periodo."""
    e = _rol(request)
    l = _obj(Liquidacion, e, pk, "periodo__empresa")
    emp = l.empleado
    return Response({
        "id": l.id, "empresa": e.razon_social, "nit": e.nit, "periodo": str(l.periodo), "empleado": emp.nombre, "documento": emp.documento,
        "cargo": emp.cargo, "salario": emp.salario, "dias": l.dias, "ibc": l.ibc,
        "lineas": [{"clase": x.clase, "descripcion": x.descripcion, "cantidad": x.cantidad, "base": x.base, "valor": x.valor}
                   for x in l.lineas.all()],
        "devengado": l.devengado, "deducido": l.deducido, "neto": l.neto, "aportes": l.aportes,
        "provisiones": l.provisiones, "costo": l.costo,
    })


@api_view(["GET"])
@permission_classes(PERMISOS)
def contrato_empleado(request, pk):
    """Contrato individual de trabajo en Word (borrador para revisar y firmar) con los datos de la ficha."""
    from django.http import HttpResponse

    from .contrato import ContratoNoDisponible, generar

    e = _rol(request)
    obj = _obj(Empleado, e, pk)
    try:
        contenido = generar(obj)
    except ContratoNoDisponible as x:
        return Response({"error": str(x)}, status=400)
    r = HttpResponse(contenido, content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    r["Content-Disposition"] = f'attachment; filename="contrato-{obj.documento}.docx"'
    return r


# --------------------------------------------------------------------------- desprendibles, impresión y pago
def _pdf(contenido, nombre):
    from django.http import HttpResponse

    r = HttpResponse(contenido, content_type="application/pdf")
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r


@api_view(["GET"])
@permission_classes(PERMISOS)
def desprendible_pdf(request, pk):
    from .documentos import desprendible_pdf as generar

    e = _rol(request)
    l = _obj(Liquidacion, e, pk, "periodo__empresa")
    return _pdf(generar(l), f"desprendible-{l.periodo.hasta:%Y%m%d}-{l.empleado.documento}.pdf")


@api_view(["GET"])
@permission_classes(PERMISOS)
def nomina_pdf(request, pk):
    from .documentos import ErrorDocumento, nomina_pdf as generar

    e = _rol(request)
    p = _obj(Periodo, e, pk)
    try:
        return _pdf(generar(p), f"nomina-{p.desde:%Y%m%d}-{p.hasta:%Y%m%d}.pdf")
    except ErrorDocumento as x:
        return Response({"error": str(x)}, status=400)


@api_view(["POST"])
@permission_classes(PERMISOS)
def enviar_desprendibles(request, pk):
    from .documentos import enviar_desprendibles as enviar

    e = _rol(request)
    p = _obj(Periodo, e, pk)
    if not p.liquidaciones.exists():
        return Response({"error": "Primero liquide el periodo."}, status=400)
    return Response(enviar(p))


@api_view(["POST"])
@permission_classes(PERMISOS)
def archivo_pago_nomina(request, pk):
    """{formato, fecha_pago}: archivo plano del banco con el neto de cada empleado."""
    from django.http import HttpResponse

    from contabilidad.models import FormatoArchivoPago

    from .documentos import ErrorDocumento, archivo_pago

    e = _rol(request)
    p = _obj(Periodo, e, pk)
    if p.estado != Periodo.Estado.APROBADO:
        return Response({"error": "Apruebe la nómina antes de generar el archivo de pago."}, status=400)
    f = FormatoArchivoPago.objects.filter(empresa=e, pk=request.data.get("formato"), activo=True).first()
    if f is None:
        return Response({"error": "Elija el formato del banco (se crean en Contabilidad › Pagos programados)."}, status=400)
    try:
        fecha_pago = date.fromisoformat(str(request.data.get("fecha_pago") or date.today()))
        contenido, nombre = archivo_pago(p, f, fecha_pago, int(request.data.get("secuencia") or 1))
    except (ErrorDocumento, ValueError) as x:
        return Response({"error": str(x)}, status=400)
    except Exception as x:  # noqa: BLE001 — errores del formato del banco
        from contabilidad.archivos_pago import ErrorArchivo

        if isinstance(x, ErrorArchivo):
            return Response({"error": str(x)}, status=400)
        raise
    r = HttpResponse(contenido, content_type="text/plain; charset=latin-1")
    r["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return r


# --------------------------------------------------------------------------- prestaciones, vacaciones y contratos
def _corte(request):
    try:
        return date.fromisoformat(request.query_params.get("corte") or request.data.get("corte") or date.today().isoformat())
    except (ValueError, AttributeError):
        raise serializers.ValidationError({"error": "Fecha de corte no válida."})


@api_view(["GET"])
@permission_classes(PERMISOS)
def prestaciones(request):
    """?tipo=prima|cesantias|vacaciones&corte=AAAA-MM-DD[&formato=xlsx]"""
    from django.http import HttpResponse

    from . import prestaciones as PR
    from .documentos import excel_tabla

    e = _rol(request)
    corte, tipo = _corte(request), request.query_params.get("tipo", "prima")
    try:
        if tipo == "vacaciones":
            d = PR.libro_vacaciones(e, corte)
            cols = [("empleado", "Empleado", None), ("documento", "Documento", None), ("ingreso", "Ingreso", "DD/MM/YYYY"),
                    ("dias_trabajados", "Días trabajados", "0"), ("causados", "Días causados", "0.00"),
                    ("disfrutados", "Días disfrutados", "0.00"), ("pendientes", "Días pendientes", "0.00"),
                    ("valor_pendiente", "Valor pendiente", "#,##0")]
            titulo = f"Libro de vacaciones al {corte:%d/%m/%Y}"
        elif tipo in ("prima", "cesantias"):
            d = PR.prestaciones_empresa(e, tipo, corte)
            cols = [("empleado", "Empleado", None), ("documento", "Documento", None), ("dias", "Días", "0"), ("base", "Base", "#,##0"),
                    ("valor", "Prima" if tipo == "prima" else "Cesantías", "#,##0")]
            if tipo == "cesantias":
                cols += [("intereses", "Intereses (12 %)", "#,##0"), ("fondo", "Fondo de cesantías", None)]
            titulo = f"{'Prima de servicios' if tipo == 'prima' else 'Cesantías e intereses'} del {d['desde']:%d/%m/%Y} al {corte:%d/%m/%Y}"
        else:
            return Response({"error": "Tipo no válido."}, status=400)
    except (PR.ErrorPrestaciones, ErrorModelo) as x:  # p. ej. faltan los parámetros del año
        return Response({"error": " ".join(getattr(x, "messages", [str(x)]))}, status=400)
    if request.query_params.get("formato") == "xlsx":
        r = HttpResponse(excel_tabla(titulo, e, cols, d["filas"]),
                         content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        r["Content-Disposition"] = f'attachment; filename="{tipo}-{corte}.xlsx"'
        return r
    return Response({**d, "titulo": titulo})


@api_view(["GET"])
@permission_classes(PERMISOS)
def contratos(request):
    from .prestaciones import MOTIVOS, contratos as lista

    e = _rol(request)
    return Response({"contratos": lista(e), "motivos": [{"id": k, "nombre": v} for k, v in MOTIVOS.items()]})


@api_view(["POST"])
@permission_classes(PERMISOS)
def liquidacion_contrato(request, pk):
    """{retiro, motivo, dias_salario, vacaciones, formato: pdf|json, registrar_retiro}"""
    from .documentos import liquidacion_contrato_pdf
    from .prestaciones import ErrorPrestaciones, liquidar_contrato

    e = _rol(request)
    obj = _obj(Empleado, e, pk)
    d = request.data
    try:
        retiro = date.fromisoformat(str(d.get("retiro")))
        r = liquidar_contrato(obj, retiro, str(d.get("motivo") or ""), int(d.get("dias_salario") or 0), bool(d.get("vacaciones", True)))
    except (ErrorPrestaciones, ValueError, ErrorModelo) as x:
        return Response({"error": " ".join(getattr(x, "messages", [str(x)])) or "Datos no válidos."}, status=400)
    if d.get("registrar_retiro"):
        from contabilidad.servicios import ErrorContable

        from .prestaciones import contabilizar_liquidacion

        try:
            with transaction.atomic():
                comp = contabilizar_liquidacion(obj, r, request.user)
                obj.fecha_retiro, obj.activo = retiro, False
                obj.save(update_fields=["fecha_retiro", "activo"])
        except ErrorContable as x:
            return Response({"error": f"No se registró el retiro: {x}"}, status=400)
        r["comprobante"] = f"{comp.clase}-{comp.numero}" if comp else None
    if d.get("formato") == "pdf":
        return _pdf(liquidacion_contrato_pdf(e, r), f"liquidacion-{obj.documento}-{retiro}.pdf")
    return Response(r)
