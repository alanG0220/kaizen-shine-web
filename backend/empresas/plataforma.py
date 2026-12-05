"""
Administración desde la app: organizaciones, empresas y usuarios (sin entrar al panel /admin/).

- Operador de la plataforma (Kaizen, superusuario): todas las organizaciones; crea organizaciones.
- Administrador de una organización: solo la suya; crea empresas y usuarios dentro de sus límites del plan.
- Los demás no entran.
"""
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as ErrorModelo
from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from .modulos import CATALOGO as CATALOGO_MODULOS
from .modulos import CONTABILIDAD
from .modulos import agregar as activar_modulos
from .modulos import quitar as desactivar_modulos
from .models import (Acceso, Empresa, ModuloEmpresa, Organizacion, PerfilUsuario, es_admin_org, es_plataforma,
                     organizacion_de)

User = get_user_model()
PESOS_DV = [3, 7, 13, 17, 19, 23, 29, 37, 41, 43, 47, 53, 59, 67, 71]
CODIGOS_MODULO = {m.codigo for m in CATALOGO_MODULOS}


def digito_verificacion(nit):
    """Dígito de verificación DIAN (módulo 11)."""
    digitos = [int(c) for c in str(nit) if c.isdigit()][::-1]
    if not digitos or len(digitos) > len(PESOS_DV):
        return ""
    r = sum(d * p for d, p in zip(digitos, PESOS_DV)) % 11
    return str(r if r < 2 else 11 - r)


def _organizaciones(request):
    if es_plataforma(request.user):
        return Organizacion.objects.all()
    if es_admin_org(request.user):
        return Organizacion.objects.filter(pk=organizacion_de(request.user).pk)
    raise PermissionDenied("Solo el administrador de la organización o de la plataforma.")


def _org(request, pk):
    o = _organizaciones(request).filter(pk=pk).first()
    if o is None:
        raise NotFound("Organización no encontrada.")
    return o


def _guardar(obj):
    try:
        obj.full_clean()
    except ErrorModelo as e:
        raise serializers.ValidationError(getattr(e, "message_dict", None) or {"error": e.messages})
    obj.save()
    return obj


def _usuario_json(u):
    perfil = getattr(u, "perfil", None)
    return {"id": u.id, "usuario": u.username, "nombre": u.get_full_name(), "correo": u.email, "activo": u.is_active,
            "tipo": perfil.tipo if perfil else None, "admin_organizacion": bool(perfil and perfil.admin_organizacion),
            "empresa_cliente": perfil.empresa_cliente_id if perfil else None,
            "accesos": [{"empresa": a.empresa_id, "rol": a.rol} for a in u.accesos.all()]}


def _empresa_json(e):
    return {"id": e.id, "nit": e.nit, "dv": e.dv, "razon_social": e.razon_social, "programa_contable": e.programa_contable,
            "activa": e.activa, "agente_retencion": e.agente_retencion, "gran_contribuyente": e.gran_contribuyente,
            "autorretenedor": e.autorretenedor, "regimen_simple": e.regimen_simple,
            "agente_retencion_iva": e.agente_retencion_iva,
            "responsabilidades": [c for c in e.responsabilidades.split(",") if c],
            "rut_fecha": (e.datos_rut or {}).get("fecha_formulario", ""),
            "modulos": sorted(m.modulo for m in e.modulos.all() if m.activo)}


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def resumen(request):
    orgs = _organizaciones(request).prefetch_related("empresas__modulos", "usuarios__usuario__accesos")
    return Response({
        "plataforma": es_plataforma(request.user),
        "catalogo_modulos": [{"codigo": m.codigo, "nombre": m.nombre} for m in CATALOGO_MODULOS],
        "planes": [{"id": v, "nombre": n} for v, n in Organizacion.Plan.choices],
        "programas": [{"id": v, "nombre": n} for v, n in Empresa.Programa.choices],
        "roles": [{"id": v, "nombre": n} for v, n in Acceso.Rol.choices],
        "organizaciones": [{
            "id": o.id, "nombre": o.nombre, "nit": o.nit, "plan": o.plan, "activa": o.activa,
            "max_empresas": o.max_empresas, "max_usuarios": o.max_usuarios, "exigir_segundo_factor": o.exigir_segundo_factor,
            "empresas": [_empresa_json(e) for e in sorted(o.empresas.all(), key=lambda e: e.razon_social) if not e.es_plantilla],
            "usuarios": [_usuario_json(p.usuario) for p in sorted(o.usuarios.all(), key=lambda p: p.usuario.username)],
        } for o in orgs.order_by("nombre")],
    })


# --------------------------------------------------------------------------- organizaciones
class OrganizacionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Organizacion
        fields = ["nombre", "nit", "plan", "max_empresas", "max_usuarios", "exigir_segundo_factor", "activa"]


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def crear_organizacion(request):
    if not es_plataforma(request.user):
        raise PermissionDenied("Solo el operador de la plataforma crea organizaciones.")
    s = OrganizacionSerializer(data=request.data)
    s.is_valid(raise_exception=True)
    base = slugify(s.validated_data["nombre"])[:40] or "org"
    slug, n = base, 2
    while Organizacion.objects.filter(slug=slug).exists():
        slug, n = f"{base}-{n}", n + 1
    with transaction.atomic():
        o = _guardar(Organizacion(slug=slug, **s.validated_data))
        # El operador queda vinculado a su primera organización (la firma): así ve Tareas y Productividad
        if not hasattr(request.user, "perfil"):
            PerfilUsuario.objects.create(usuario=request.user, organizacion=o, admin_organizacion=True)
    return Response({"id": o.id}, status=201)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def editar_organizacion(request, pk):
    o = _org(request, pk)
    s = OrganizacionSerializer(o, data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    if not es_plataforma(request.user):  # el administrador de la organización no cambia su plan ni sus límites
        for campo in ("plan", "max_empresas", "max_usuarios", "activa", "nit"):
            s.validated_data.pop(campo, None)
    for k, v in s.validated_data.items():
        setattr(o, k, v)
    _guardar(o)
    return Response({"id": o.id})


# --------------------------------------------------------------------------- empresas
class EmpresaEntrada(serializers.Serializer):
    organizacion = serializers.IntegerField()
    nit = serializers.RegexField(r"^\d{5,15}$", error_messages={"invalid": "Solo números, sin dígito de verificación."})
    dv = serializers.CharField(max_length=1, required=False, allow_blank=True)
    razon_social = serializers.CharField(max_length=200)
    programa_contable = serializers.ChoiceField(choices=Empresa.Programa.choices)
    agente_retencion = serializers.BooleanField(default=True)
    gran_contribuyente = serializers.BooleanField(default=False)
    autorretenedor = serializers.BooleanField(default=False)
    regimen_simple = serializers.BooleanField(default=False)
    agente_retencion_iva = serializers.BooleanField(default=False)
    responsabilidades = serializers.ListField(child=serializers.RegexField(r"^\d{1,2}$"), required=False)
    datos_rut = serializers.DictField(required=False)
    modulos = serializers.ListField(child=serializers.ChoiceField(choices=sorted(CODIGOS_MODULO)), required=False)
    predeterminados = serializers.BooleanField(default=True)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def crear_empresa(request):
    s = EmpresaEntrada(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    o = _org(request, d.pop("organizacion"))
    if o.empresas.filter(es_plantilla=False).count() >= o.max_empresas:
        return Response({"error": f"El plan permite {o.max_empresas} empresas. Pida a Kaizen ampliar el límite."}, status=400)
    if o.empresas.filter(nit=d["nit"]).exists():
        return Response({"nit": ["Esta organización ya tiene una empresa con ese NIT."]}, status=400)
    calculado = digito_verificacion(d["nit"])
    if d.get("dv") and d["dv"] != calculado:
        return Response({"dv": [f"El dígito de verificación de ese NIT es {calculado}."]}, status=400)
    modulos, predeterminados = d.pop("modulos", []), d.pop("predeterminados")
    if d.get("programa_contable") == Empresa.Programa.KAIZEN:
        modulos = [*modulos, CONTABILIDAD]  # llevar la contabilidad en Kaizen es el módulo de contabilidad
    d["dv"] = calculado
    d["responsabilidades"] = ",".join(sorted({c.zfill(2) for c in d.pop("responsabilidades", [])}))
    d["datos_rut"] = _datos_rut(d.pop("datos_rut", None))
    with transaction.atomic():
        e = _guardar(Empresa(organizacion=o, **d))
        ModuloEmpresa.objects.bulk_create([ModuloEmpresa(empresa=e, modulo=m) for m in sorted(set(modulos))])
        if e.programa_contable == Empresa.Programa.KAIZEN:
            from .puc import aplicar

            aplicar(e)  # PUC comercial hasta subcuenta; las auxiliares las crea la empresa
        if predeterminados:
            from .impuestos import crear_predeterminados
            from .tipos_documento import crear_tipos

            crear_predeterminados(e)
            crear_tipos(e, None)
    return Response(_empresa_json(e), status=201)


# Solo se guardan estas claves del RUT leído (nada del archivo en sí).
_CLAVES_RUT = ("tipo_contribuyente", "nombre_comercial", "direccion", "departamento", "municipio", "correo", "telefono",
               "ciiu_principal", "ciiu_principal_desde", "ciiu_secundaria", "otras_actividades", "representante_legal",
               "fecha_formulario")


def _datos_rut(datos):
    return {k: datos[k] for k in _CLAVES_RUT if datos and k in datos}


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def leer_rut(request):
    """Lee el PDF del RUT y devuelve los datos para prellenar el formulario. No guarda nada."""
    from .rut import RutIlegible, leer

    archivo = request.FILES.get("archivo")
    if archivo is None:
        return Response({"archivo": ["Adjunte el RUT en PDF."]}, status=400)
    if archivo.size > 5 * 1024 * 1024:
        return Response({"archivo": ["El archivo supera 5 MB."]}, status=400)
    try:
        datos = leer(archivo.read())
    except RutIlegible as exc:
        return Response({"archivo": [str(exc)]}, status=400)
    if datos["nit"]:
        calculado = digito_verificacion(datos["nit"])
        datos["dv_valido"] = not datos["dv"] or datos["dv"] == calculado
        datos["dv"] = datos["dv"] or calculado
    existentes = Empresa.objects.filter(nit=datos["nit"], organizacion__in=_organizaciones(request), es_plantilla=False)
    datos["empresas_existentes"] = [{"id": e.id, "organizacion": e.organizacion_id, "razon_social": e.razon_social}
                                    for e in existentes]
    return Response(datos)


class EmpresaCambio(serializers.Serializer):
    razon_social = serializers.CharField(max_length=200, required=False)
    programa_contable = serializers.ChoiceField(choices=Empresa.Programa.choices, required=False)
    activa = serializers.BooleanField(required=False)
    agente_retencion = serializers.BooleanField(required=False)
    gran_contribuyente = serializers.BooleanField(required=False)
    autorretenedor = serializers.BooleanField(required=False)
    regimen_simple = serializers.BooleanField(required=False)
    agente_retencion_iva = serializers.BooleanField(required=False)
    responsabilidades = serializers.ListField(child=serializers.RegexField(r"^\d{1,2}$"), required=False)
    datos_rut = serializers.DictField(required=False)
    modulos = serializers.ListField(child=serializers.ChoiceField(choices=sorted(CODIGOS_MODULO)), required=False)


def _cambiar_modulos(e, modulos):
    """Activa los módulos pedidos y desactiva los demás (quedan en el historial con su fecha de fin)."""
    activar_modulos(e, modulos)
    desactivar_modulos(e, set(e.modulos.filter(activo=True).values_list("modulo", flat=True)) - set(modulos))


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def editar_empresa(request, pk):
    e = Empresa.objects.filter(pk=pk, organizacion__in=_organizaciones(request), es_plantilla=False).first()
    if e is None:
        raise NotFound("Empresa no encontrada.")
    s = EmpresaCambio(data=request.data)
    s.is_valid(raise_exception=True)
    d = dict(s.validated_data)
    modulos = d.pop("modulos", None)
    if modulos is not None and not es_plataforma(request.user):
        return Response({"error": "Los módulos que contrata cada empresa los activa Kaizen."}, status=403)
    if "responsabilidades" in d:
        d["responsabilidades"] = ",".join(sorted({c.zfill(2) for c in d["responsabilidades"]}))
    if "datos_rut" in d:
        d["datos_rut"] = _datos_rut(d["datos_rut"])
    if modulos is not None:
        with transaction.atomic():
            _cambiar_modulos(e, modulos)
    paso_a_kaizen = d.get("programa_contable") == Empresa.Programa.KAIZEN and e.programa_contable != Empresa.Programa.KAIZEN
    for k, v in d.items():
        setattr(e, k, v)
    _guardar(e)
    if paso_a_kaizen:
        from .puc import aplicar

        aplicar(e)
        activar_modulos(e, [CONTABILIDAD])
    return Response(_empresa_json(e))


class ModulosEnBloque(serializers.Serializer):
    empresas = serializers.ListField(child=serializers.IntegerField(), min_length=1)
    agregar = serializers.ListField(child=serializers.ChoiceField(choices=sorted(CODIGOS_MODULO)), required=False, default=list)
    quitar = serializers.ListField(child=serializers.ChoiceField(choices=sorted(CODIGOS_MODULO)), required=False, default=list)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def modulos_en_bloque(request):
    """Agrega o quita módulos a varias empresas a la vez (solo Kaizen)."""
    if not es_plataforma(request.user):
        return Response({"error": "Los módulos que contrata cada empresa los activa Kaizen."}, status=403)
    s = ModulosEnBloque(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    if not d["agregar"] and not d["quitar"]:
        return Response({"error": "Elija qué módulos agregar o quitar."}, status=400)
    empresas = list(Empresa.objects.filter(pk__in=d["empresas"], organizacion__in=_organizaciones(request), es_plantilla=False))
    with transaction.atomic():
        for e in empresas:
            activar_modulos(e, d["agregar"])
            desactivar_modulos(e, set(d["quitar"]) - set(d["agregar"]))
    return Response({"empresas": len(empresas)})


# --------------------------------------------------------------------------- usuarios
class AccesoEntrada(serializers.Serializer):
    empresa = serializers.IntegerField()
    rol = serializers.ChoiceField(choices=Acceso.Rol.choices)


class UsuarioEntrada(serializers.Serializer):
    organizacion = serializers.IntegerField(required=False)
    usuario = serializers.RegexField(r"^[\w.@+-]{3,150}$", required=False)
    clave = serializers.CharField(required=False, write_only=True, trim_whitespace=False)
    nombre = serializers.CharField(max_length=150, required=False, allow_blank=True)
    apellido = serializers.CharField(max_length=150, required=False, allow_blank=True)
    correo = serializers.EmailField(required=False, allow_blank=True)
    tipo = serializers.ChoiceField(choices=PerfilUsuario.Tipo.choices, required=False)
    admin_organizacion = serializers.BooleanField(required=False)
    empresa_cliente = serializers.IntegerField(required=False, allow_null=True)
    accesos = AccesoEntrada(many=True, required=False)
    activo = serializers.BooleanField(required=False)


def _aplicar_usuario(u, perfil, o, d):
    if "nombre" in d:
        u.first_name = d["nombre"]
    if "apellido" in d:
        u.last_name = d["apellido"]
    if "correo" in d:
        u.email = d["correo"]
    if "activo" in d:
        u.is_active = d["activo"]
    u.save()
    if "tipo" in d:
        perfil.tipo = d["tipo"]
    if "admin_organizacion" in d:
        perfil.admin_organizacion = d["admin_organizacion"]
    if "empresa_cliente" in d:
        ec = d["empresa_cliente"]
        perfil.empresa_cliente = o.empresas.filter(pk=ec).first() if ec else None
        if ec and perfil.empresa_cliente is None:
            raise serializers.ValidationError({"empresa_cliente": ["No es de esta organización."]})
    if perfil.tipo == PerfilUsuario.Tipo.INTERNO:
        perfil.empresa_cliente = None
    try:
        perfil.save()  # valida: cliente con su empresa, cliente no administrador…
    except ErrorModelo as e:
        raise serializers.ValidationError({"error": e.messages})
    if "accesos" in d:
        empresas = {x.id: x for x in o.empresas.all()}
        if any(a["empresa"] not in empresas for a in d["accesos"]):
            raise serializers.ValidationError({"accesos": ["Hay empresas que no son de esta organización."]})
        Acceso.objects.filter(usuario=u).delete()
        if perfil.tipo == PerfilUsuario.Tipo.INTERNO:
            Acceso.objects.bulk_create([Acceso(usuario=u, empresa=empresas[a["empresa"]], rol=a["rol"]) for a in d["accesos"]])


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def crear_usuario(request):
    s = UsuarioEntrada(data=request.data)
    s.is_valid(raise_exception=True)
    d = s.validated_data
    if not d.get("organizacion") or not d.get("usuario") or not d.get("clave"):
        return Response({"error": "Organización, usuario y clave son obligatorios."}, status=400)
    o = _org(request, d["organizacion"])
    if o.usuarios.count() >= o.max_usuarios:
        return Response({"error": f"El plan permite {o.max_usuarios} usuarios. Pida a Kaizen ampliar el límite."}, status=400)
    if User.objects.filter(username__iexact=d["usuario"]).exists():
        return Response({"usuario": ["Ese nombre de usuario ya existe."]}, status=400)
    nuevo = User(username=d["usuario"], email=d.get("correo", ""))
    try:
        validate_password(d["clave"], nuevo)
    except ErrorModelo as e:
        return Response({"clave": e.messages}, status=400)
    with transaction.atomic():
        nuevo.set_password(d["clave"])
        nuevo.save()
        perfil = PerfilUsuario(usuario=nuevo, organizacion=o, tipo=d.get("tipo", PerfilUsuario.Tipo.INTERNO))
        _aplicar_usuario(nuevo, perfil, o, d)
    return Response(_usuario_json(nuevo), status=201)


@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def editar_usuario(request, pk):
    perfil = PerfilUsuario.objects.filter(usuario_id=pk, organizacion__in=_organizaciones(request)).select_related(
        "usuario", "organizacion").first()
    if perfil is None or (perfil.usuario.is_superuser and not es_plataforma(request.user)):
        raise NotFound("Usuario no encontrado.")
    if perfil.usuario_id == request.user.id and request.data.get("activo") is False:
        return Response({"error": "No puede desactivarse a sí mismo."}, status=400)
    s = UsuarioEntrada(data=request.data, partial=True)
    s.is_valid(raise_exception=True)
    d = {k: v for k, v in s.validated_data.items() if k not in ("organizacion", "usuario", "clave")}
    with transaction.atomic():
        _aplicar_usuario(perfil.usuario, perfil, perfil.organizacion, d)
    return Response(_usuario_json(perfil.usuario))
