"""
Expediente del cliente: manual operativo, bitácora de seguimiento y carpeta de Drive, junto a la ficha y las tareas.

El manual operativo que la firma ya tiene en Word (MP-001…) se importa: se leen la información general, los
responsables, los documentos que entrega el cliente, los procedimientos paso a paso, las particularidades, las fechas,
los accesos, las observaciones, los indicadores y el control de cambios. LAS CONTRASEÑAS NO SE GUARDAN: de cada acceso
solo quedan la plataforma, el usuario y el responsable; la clave va en un gestor de contraseñas.
"""
import io
import re
import zipfile
from datetime import date, timedelta

from django.db import models, transaction
from django.utils import timezone
from lxml import etree
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from empresas.models import Empresa

from .api import PERMISOS, _persona, organizacion, puede_administrar
from .models import FichaCliente, Integrante, SeguimientoCliente

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SECCIONES = ("responsables", "documentos", "procedimientos", "particularidades", "fechas", "accesos", "observaciones",
             "indicadores", "cambios")
CLAVES_GENERALES = {
    "NOMBRE DE LA EMPRESA": "empresa", "NIT": "nit", "ACTIVIDAD ECONOMICA": "actividad", "REPRESENTANTE LEGAL": "representante_legal",
    "PERSONA DE CONTACTO": "contacto", "CARGO": "cargo_contacto", "CELULAR": "celular", "CORREO ELECTRONICO": "correo",
    "DIRECCION": "direccion",
}
CABECERA = {"CODIGO": "codigo", "VERSION": "version", "FECHA DE ELABORACION": "fecha", "ELABORO": "elaboro", "REVISO": "reviso",
            "APROBO": "aprobo"}
PALABRAS_CLAVE = ("CONTRASE", "CLAVE", "PASSWORD", "PIN")


def _norm(t):
    import unicodedata

    t = "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", t).strip().strip(":").upper()


def _texto(nodo):
    return "".join(t.text or "" for t in nodo.iter(f"{W}t")).strip()


def _bloques(contenido):
    """Párrafos y tablas del cuerpo, en orden: ("p", texto) o ("t", [[celdas]])."""
    with zipfile.ZipFile(io.BytesIO(contenido)) as z:
        raiz = etree.fromstring(z.read("word/document.xml"))
    cuerpo = raiz.find(f"{W}body")
    for el in cuerpo:
        if el.tag == f"{W}p":
            t = _texto(el)
            if t:
                yield "p", t
        elif el.tag == f"{W}tbl":
            filas = [[_texto(c) for c in fila.iter(f"{W}tc")] for fila in el.iter(f"{W}tr")]
            yield "t", [f for f in filas if any(f)]


def _tabla(filas, columnas):
    """Filas de una tabla como dicts con las columnas pedidas (la primera fila son los títulos)."""
    titulos = [_norm(x) for x in filas[0]]
    salida = []
    for f in filas[1:]:
        d = {}
        for clave, nombres in columnas.items():
            j = next((i for i, t in enumerate(titulos) if any(t.startswith(n) for n in nombres)), None)
            d[clave] = f[j].strip() if j is not None and j < len(f) else ""
        if any(d.values()):
            salida.append(d)
    return salida


def leer_manual(contenido):
    """Convierte el manual operativo en Word (.docx) en el manual estructurado del expediente."""
    m = {"general": {}, "cabecera": {}, "software": "", "periodicidad": "", "responsables": [], "documentos": [],
         "procedimientos": [], "particularidades": [], "fechas": [], "accesos": [], "observaciones": [], "indicadores": [],
         "cambios": [], "otros": []}
    bloques = list(_bloques(contenido))
    pendiente, seccion, titulo_proc = None, None, ""
    descartadas = 0
    for tipo, valor in bloques:
        if tipo == "p":
            n = _norm(valor)
            sin_num = re.sub(r"^\d+\s*\\?\.?\s*", "", n)
            if pendiente:
                m["general"][pendiente] = valor.strip()
                pendiente = None
                continue
            par = re.match(r"^(C[OÓ]DIGO|VERSI[OÓ]N|FECHA DE ELABORACI[OÓ]N|ELABOR[OÓ]|REVIS[OÓ]|APROB[OÓ])\s*:\s*(.+)$", valor.strip(), re.I)
            if par:
                m["cabecera"][CABECERA[_norm(par.group(1))]] = par.group(2).strip()
                continue
            if sin_num in CLAVES_GENERALES and not m["general"].get(CLAVES_GENERALES[sin_num]):
                pendiente = CLAVES_GENERALES[sin_num]
                continue
            if valor.strip().startswith(("☒", "☑", "■")):
                opcion = valor.strip()[1:].strip()
                if seccion == "software_marca":
                    m["software"] = opcion
                else:
                    m["periodicidad"] = opcion
                continue
            if valor.strip().startswith("☐"):
                continue
            if "SOFTWARE UTILIZADO" in n:
                seccion = "software_marca"
                continue
            if "PERIODICIDAD" in n:
                seccion = "periodicidad_marca"
                continue
            if "PARTICULARIDADES" in sin_num:
                seccion = "particularidades"
                continue
            if "OBSERVACIONES" in sin_num:
                seccion = "observaciones"
                continue
            if sin_num.startswith(("CONTROL DE CAMBIOS", "INDICADORES", "FECHAS IMPORTANTES", "CLAVES", "RESPONSABLES",
                                   "DOCUMENTOS QUE", "PROCEDIMIENTO", "INFORMACION", "OBJETIVO", "ALCANCE")):
                seccion = "titulo"
                continue
            if seccion in ("particularidades", "observaciones"):
                if valor.lower().startswith(("dir.", "tel.")):
                    continue
                m[seccion].append(valor.strip())
            elif seccion == "titulo" or seccion is None:
                titulo_proc = valor.strip()  # puede ser el nombre del procedimiento que sigue
            continue
        filas = valor
        if not filas or len(filas) < 2:
            continue
        t = [_norm(x) for x in filas[0]]
        if "PASO" in t and "ACTIVIDAD" in t:
            m["procedimientos"].append({"nombre": titulo_proc or f"Procedimiento {len(m['procedimientos']) + 1}",
                                        "pasos": _tabla(filas, {"paso": ["PASO"], "actividad": ["ACTIVIDAD"], "responsable": ["RESPONSABLE"],
                                                                "evidencia": ["EVIDENCIA"]})})
            titulo_proc = ""
        elif "CARGO" in t and "NOMBRE" in t:
            m["responsables"] += _tabla(filas, {"cargo": ["CARGO"], "nombre": ["NOMBRE"], "funcion": ["FUNCION"]})
        elif "DOCUMENTO" in t and "FRECUENCIA" in t:
            m["documentos"] += _tabla(filas, {"documento": ["DOCUMENTO"], "frecuencia": ["FRECUENCIA"], "responsable": ["RESPONSABLE"],
                                              "medio": ["MEDIO"]})
        elif "PLATAFORMA" in t:
            descartadas += sum(1 for x in t if any(p in x for p in PALABRAS_CLAVE))
            m["accesos"] += _tabla(filas, {"plataforma": ["PLATAFORMA"], "usuario": ["USUARIO"], "responsable": ["RESPON"]})
        elif "INDICADOR" in t:
            m["indicadores"] += _tabla(filas, {"indicador": ["INDICADOR"], "meta": ["META"]})
        elif "VERSION" in t and "DESCRIPCION" in t:
            m["cambios"] += _tabla(filas, {"version": ["VERSION"], "fecha": ["FECHA"], "descripcion": ["DESCRIPCION"], "responsable": ["RESPONSABLE"]})
        elif "ACTIVIDAD" in t and "FECHA" in t:
            m["fechas"] += _tabla(filas, {"actividad": ["ACTIVIDAD"], "fecha": ["FECHA"]})
        else:
            m["otros"].append(filas)
    for a in m["accesos"]:
        a["clave"] = "En el gestor de contraseñas"
    m["contrasenas_descartadas"] = bool(descartadas)
    return m


def limpiar(manual):
    """Nunca se guarda una contraseña, aunque llegue en el manual editado a mano."""
    manual = dict(manual or {})
    accesos = []
    for a in manual.get("accesos") or []:
        accesos.append({k: str(v)[:200] for k, v in (a or {}).items()
                        if k in ("plataforma", "usuario", "responsable") and not any(p in _norm(k) for p in PALABRAS_CLAVE)}
                       | {"clave": "En el gestor de contraseñas"})
    manual["accesos"] = accesos
    return manual


def _empresa(request, pk):
    e = Empresa.objects.filter(pk=pk, organizacion=organizacion(request)).first()
    if e is None:
        raise NotFound("Cliente no encontrado en su organización.")
    return e


def _ficha(e):
    return FichaCliente.objects.get_or_create(empresa=e)[0]


@api_view(["GET", "PUT"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def manual(request, pk):
    e = _empresa(request, pk)
    f = _ficha(e)
    if request.method == "PUT":
        f.manual = limpiar(request.data.get("manual"))
        f.manual_actualizado = timezone.now()
        f.save(update_fields=["manual", "manual_actualizado"])
    return Response({"cliente": e.razon_social, "nit": e.nit, "manual": f.manual, "actualizado": f.manual_actualizado,
                     "carpeta_drive": f.carpeta_drive})


@api_view(["POST"])
@permission_classes(PERMISOS)
@parser_classes([MultiPartParser, FormParser])
def importar_manual(request, pk):
    """Lee el manual operativo en Word (.docx). Con «registrar» lo guarda en el expediente (reemplaza el anterior)."""
    e = _empresa(request, pk)
    archivo = request.FILES.get("archivo")
    if archivo is None or not archivo.name.lower().endswith(".docx"):
        return Response({"error": "Adjunte el manual operativo en Word (.docx)."}, status=400)
    try:
        m = leer_manual(archivo.read())
    except (zipfile.BadZipFile, KeyError, etree.XMLSyntaxError):
        return Response({"error": "No pude leer el documento. Guárdelo como .docx (Word) e intente de nuevo."}, status=400)
    avisos = []
    if m.get("contrasenas_descartadas"):
        avisos.append("El manual traía contraseñas: no se guardaron. Muévalas a un gestor de contraseñas y bórrelas del Word en Drive.")
    nit = re.sub(r"\D", "", m["general"].get("nit", ""))
    if nit and nit[:9] != e.nit[:9]:
        avisos.append(f"El NIT del manual ({nit}) no coincide con el del cliente ({e.nit}).")
    if str(request.data.get("registrar", "")).lower() in ("1", "true", "si"):
        f = _ficha(e)
        f.manual = limpiar(m)
        f.manual_actualizado = timezone.now()
        f.save(update_fields=["manual", "manual_actualizado"])
    return Response({"manual": limpiar(m), "avisos": avisos})


def _seg_json(s):
    return {"id": s.id, "tipo": s.tipo, "tipo_nombre": s.get_tipo_display(), "texto": s.texto, "compromiso": s.compromiso,
            "fecha_compromiso": s.fecha_compromiso, "responsable": _persona(s.responsable), "cumplido": s.cumplido,
            "usuario": (s.usuario.get_full_name() or s.usuario.get_username()) if s.usuario_id else "", "creado": s.creado,
            "vencido": bool(s.fecha_compromiso and not s.cumplido and s.fecha_compromiso < timezone.localdate())}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def seguimiento(request, pk):
    e = _empresa(request, pk)
    if request.method == "POST":
        d = request.data
        texto = str(d.get("texto") or "").strip()
        if not texto:
            return Response({"texto": ["Escriba qué pasó."]}, status=400)
        tipo = d.get("tipo") if d.get("tipo") in SeguimientoCliente.Tipo.values else SeguimientoCliente.Tipo.NOTA
        fecha = None
        if d.get("fecha_compromiso"):
            try:
                fecha = date.fromisoformat(str(d["fecha_compromiso"]))
            except ValueError:
                return Response({"fecha_compromiso": ["Fecha no válida."]}, status=400)
        resp = Integrante.objects.filter(pk=d.get("responsable"), organizacion=organizacion(request)).first() if d.get("responsable") else None
        s = SeguimientoCliente.objects.create(empresa=e, tipo=tipo, texto=texto[:4000], compromiso=str(d.get("compromiso") or "")[:300],
                                              fecha_compromiso=fecha, responsable=resp, usuario=request.user)
        return Response(_seg_json(s), status=201)
    qs = SeguimientoCliente.objects.filter(empresa=e).select_related("responsable", "usuario")
    return Response([_seg_json(s) for s in qs[:300]])


@api_view(["PATCH"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def seguimiento_cumplido(request, pk):
    s = SeguimientoCliente.objects.filter(pk=pk, empresa__organizacion=organizacion(request)).first()
    if s is None:
        raise NotFound()
    s.cumplido = bool(request.data.get("cumplido", True))
    s.save(update_fields=["cumplido"])
    return Response(_seg_json(s))


@api_view(["POST"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser, MultiPartParser])
@transaction.atomic
def carpetas(request):
    """Vincula la carpeta de Drive de cada cliente: [{nombre: «CLIENTE SAS - 901234567», url}] o un Excel con esas dos
    columnas. El NIT se toma del nombre de la carpeta (como están en «ARCHIVO CLIENTES KAIZEN»)."""
    org = organizacion(request)
    if not puede_administrar(request, org):
        return Response({"error": "Lo hace la gerencia o el administrador."}, status=403)
    filas = request.data.get("carpetas") if isinstance(request.data.get("carpetas"), list) else []
    archivo = request.FILES.get("archivo") if hasattr(request, "FILES") else None
    if archivo is not None:
        import openpyxl

        ws = openpyxl.load_workbook(archivo, read_only=True, data_only=True).worksheets[0]
        filas = [{"nombre": str(r[0] or ""), "url": str(r[1] or "")} for r in ws.iter_rows(values_only=True) if r and r[0] and r[1]]
    vinculadas, sin_cliente = [], []
    for c in filas:
        nombre, url = str(c.get("nombre", "")), str(c.get("url", "")).strip()
        nits = re.findall(r"\d{6,10}", nombre)
        if not url.startswith("https://drive.google.com/") or not nits:
            continue
        e = Empresa.objects.filter(organizacion=org, nit=nits[-1][:10]).first() or Empresa.objects.filter(organizacion=org, nit=nits[-1][:9]).first()
        if e is None:
            sin_cliente.append(nombre)
            continue
        f = _ficha(e)
        f.carpeta_drive = url[:500]
        f.save(update_fields=["carpeta_drive"])
        vinculadas.append(e.razon_social)
    return Response({"vinculadas": vinculadas, "sin_cliente": sin_cliente})


# --- Rutina mensual y entregas del cliente (desde el manual) -----------------------------------

def _paso_json(p):
    return {"id": p.id, "procedimiento": p.procedimiento, "actividad": p.actividad, "responsable": p.responsable,
            "evidencia": p.evidencia, "hecho": p.hecho, "hecho_en": p.hecho_en,
            "hecho_por": (p.hecho_por.get_full_name() or p.hecho_por.get_username()) if p.hecho_por_id else ""}


def _entrega_json(e, hoy):
    return {"id": e.id, "documento": e.documento, "frecuencia": e.get_frecuencia_display(), "medio": e.medio, "desde": e.desde,
            "hasta": e.hasta, "esperado": e.esperado, "recibido": e.recibido, "recibido_en": e.recibido_en, "avisos": e.avisos,
            "atrasado": not e.recibido and e.esperado <= hoy}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def rutina(request, pk):
    """GET ?periodo=AAAA-MM: los pasos del mes (se crean desde el manual al abrir) y las entregas del cliente.
    POST {periodo}: regenera los pasos desde el manual actual, conservando los hechos."""
    from . import rutina as R
    from .models import EntregaCliente, PasoRutina

    e = _empresa(request, pk)
    f = _ficha(e)
    try:
        periodo = R.mes(request.data.get("periodo") if request.method == "POST" else request.query_params.get("periodo"))
    except (ValueError, TypeError):
        return Response({"periodo": ["Use AAAA-MM."]}, status=400)
    R.generar_rutina(f, periodo, regenerar=request.method == "POST")
    hoy = timezone.localdate()
    R.asegurar_entregas(f, hoy)
    fin = periodo.replace(day=28) + timedelta(days=4)
    entregas = EntregaCliente.objects.filter(empresa=e).filter(
        models.Q(desde__lt=fin, hasta__gte=periodo) | models.Q(recibido=False, esperado__lte=hoy))
    return Response({
        "periodo": f"{periodo:%Y-%m}", "tiene_manual": bool(f.manual), "avance": R.avance(e, periodo),
        "pasos": [_paso_json(p) for p in PasoRutina.objects.filter(empresa=e, periodo=periodo).select_related("hecho_por").order_by("orden", "id")],
        "entregas": [_entrega_json(x, hoy) for x in entregas.order_by("-desde", "documento")[:200]],
        "documentos_sin_frecuencia": [str(d.get("documento")) for d in (f.manual or {}).get("documentos") or []
                                      if d.get("documento") and not R.frecuencia(d.get("frecuencia"))],
    })


@api_view(["PATCH"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def paso_hecho(request, pk):
    from .models import PasoRutina

    p = PasoRutina.objects.filter(pk=pk, empresa__organizacion=organizacion(request)).first()
    if p is None:
        raise NotFound()
    p.hecho = bool(request.data.get("hecho", True))
    p.hecho_por, p.hecho_en = (request.user, timezone.now()) if p.hecho else (None, None)
    p.save(update_fields=["hecho", "hecho_por", "hecho_en"])
    return Response(_paso_json(p))


@api_view(["PATCH"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def entrega_recibida(request, pk):
    from .models import EntregaCliente

    x = EntregaCliente.objects.filter(pk=pk, empresa__organizacion=organizacion(request)).first()
    if x is None:
        raise NotFound()
    x.recibido = bool(request.data.get("recibido", True))
    x.recibido_por, x.recibido_en = (request.user, timezone.now()) if x.recibido else (None, None)
    x.save(update_fields=["recibido", "recibido_por", "recibido_en"])
    return Response(_entrega_json(x, timezone.localdate()))


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def recordatorios(request):
    """GET: a quién se le recordaría hoy la información pendiente. POST {empresas?}: enviar (gerencia/administrador)."""
    from . import rutina as R

    org = organizacion(request)
    if request.method == "GET":
        return Response(R.vista_previa(org))
    if not puede_administrar(request, org):
        return Response({"error": "Lo hace la gerencia o el administrador."}, status=403)
    solo = request.data.get("empresas")
    return Response(R.recordar(org, solo=set(map(int, solo)) if isinstance(solo, list) else None))


# --- Informe mensual al cliente --------------------------------------------------------------

def _informe_json(inf, datos):
    from .informe import html

    return {"id": inf.id if inf else None, "periodo": datos["periodo"], "estado": inf.estado if inf else "BOR",
            "observaciones": inf.observaciones if inf else "", "emitido_en": inf.emitido_en if inf else None,
            "enviado_a": inf.enviado_a if inf else "", "enviado_en": inf.enviado_en if inf else None,
            "datos": datos, "html": html(datos)}


@api_view(["GET", "POST"])
@permission_classes(PERMISOS)
@parser_classes([JSONParser])
def informe(request, pk):
    """GET ?periodo=AAAA-MM: el informe (borrador recalculado o el emitido, congelado).
    POST {periodo, observaciones, accion: guardar | emitir | enviar | reabrir}."""
    import json

    from django.core.serializers.json import DjangoJSONEncoder

    from . import informe as I
    from . import rutina as R
    from .models import InformeMensual

    e = _empresa(request, pk)
    datos_in = request.data if request.method == "POST" else request.query_params
    try:
        periodo = R.mes(datos_in.get("periodo"))
    except (ValueError, TypeError):
        return Response({"periodo": ["Use AAAA-MM."]}, status=400)
    inf = InformeMensual.objects.filter(empresa=e, periodo=periodo).first()
    if request.method == "GET":
        if inf and inf.estado == InformeMensual.Estado.EMITIDO:
            return Response(_informe_json(inf, inf.datos))
        return Response(_informe_json(inf, I.calcular(e, periodo, inf.observaciones if inf else "")))

    accion = datos_in.get("accion", "guardar")
    if inf and inf.estado == InformeMensual.Estado.EMITIDO and accion not in ("enviar", "reabrir"):
        return Response({"error": "El informe ya fue emitido. Reábralo para cambiarlo."}, status=400)
    if accion == "reabrir":
        if not inf or not puede_administrar(request, organizacion(request)):
            return Response({"error": "Lo reabre la gerencia o el administrador."}, status=403)
        inf.estado = InformeMensual.Estado.BORRADOR
        inf.save(update_fields=["estado"])
        return Response(_informe_json(inf, I.calcular(e, periodo, inf.observaciones)))
    inf = inf or InformeMensual(empresa=e, periodo=periodo)
    if inf.estado == InformeMensual.Estado.BORRADOR:
        inf.observaciones = str(datos_in.get("observaciones", inf.observaciones) or "")[:5000]
    if accion in ("emitir", "enviar") and inf.estado == InformeMensual.Estado.BORRADOR:
        inf.datos = json.loads(json.dumps(I.calcular(e, periodo, inf.observaciones), cls=DjangoJSONEncoder))
        inf.estado, inf.emitido_en, inf.emitido_por = InformeMensual.Estado.EMITIDO, timezone.now(), request.user
    inf.save()
    if accion == "enviar":
        ficha = _ficha(e)
        correo = (ficha.correo_avisos or "").strip()
        if not correo:
            return Response({"error": "El cliente no tiene correo para avisos en su ficha."}, status=400)
        from config.correo import enviar_correo

        responder = ficha.analista.correo if ficha.analista and ficha.analista.correo else None
        texto = f"Informe mensual de {e.razon_social} — {I.nombre_mes(periodo)}. Ábralo en un cliente de correo que muestre HTML."
        if not enviar_correo(correo, f"Kaizen · Informe de {I.nombre_mes(periodo)} — {e.razon_social}", I.html(inf.datos), texto,
                             responder_a=responder, idempotencia=f"informe-{inf.id}-{timezone.now():%Y%m%d%H%M}"):
            return Response({"error": "No se pudo enviar el correo. Intente más tarde."}, status=502)
        inf.enviado_a, inf.enviado_en = correo, timezone.now()
        inf.save(update_fields=["enviado_a", "enviado_en"])
        SeguimientoCliente.objects.create(empresa=e, tipo=SeguimientoCliente.Tipo.CORREO, usuario=request.user,
                                          texto=f"Informe mensual de {I.nombre_mes(periodo)} enviado a {correo}.", cumplido=True)
    datos = inf.datos if inf.estado == InformeMensual.Estado.EMITIDO else I.calcular(e, periodo, inf.observaciones)
    return Response(_informe_json(inf, datos))


@api_view(["GET"])
@permission_classes(PERMISOS)
def informes(request, pk):
    from .models import InformeMensual

    e = _empresa(request, pk)
    return Response([{"id": i.id, "periodo": f"{i.periodo:%Y-%m}", "estado": i.get_estado_display(), "emitido_en": i.emitido_en,
                      "enviado_a": i.enviado_a, "enviado_en": i.enviado_en} for i in InformeMensual.objects.filter(empresa=e)[:36]])
