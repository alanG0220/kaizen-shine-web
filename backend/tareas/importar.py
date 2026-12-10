"""
Importa el CONTROL_DE_TAREAS_KAIZEN (Google Sheets descargado como .xlsx): equipo, obligaciones,
calendario y festivos, clientes con sus responsabilidades, y tareas. Se puede correr varias veces:
actualiza lo que existe y no duplica.
"""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.utils import timezone

from empresas import modulos
from empresas.models import Empresa

from . import servicios as S
from .models import Festivo, FichaCliente, Integrante, Obligacion, Responsabilidad, Tarea, Vencimiento

# Tableros en el orden del MENÚ del control, con colores de estado estilo tablero.
TABLEROS = [
    ("Retención en la fuente", "#579bfc"), ("IVA", "#a25ddc"), ("Régimen SIMPLE", "#00c875"),
    ("Impuestos Bogotá", "#fdab3d"), ("Renta, exógena y otras", "#e2445c"), ("Seguridad social (PILA)", "#0086c0"),
    ("Nómina electrónica", "#9cd326"), ("Contabilidad mensual", "#ff642e"), ("Supersalud", "#037f4c"),
    ("MinTIC y CRC", "#784bd1"),
]
SIN_REVISION = {"Contabilidad mensual", "Seguridad social (PILA)", "Nómina electrónica"}
FECHA_INTERNA_YA = {"Contabilidad mensual"}  # su calendario ya es la fecha interna de Kaizen
ROLES = {"gerente": "GER", "jefe de calidad": "JCA", "revisor": "REV", "analista": "ANA"}
ESTADOS = {e.label.lower(): e.value for e in Tarea.Estado}
AVISOS = {a.label.lower(): a.value for a in Tarea.Aviso}
CONTABILIDAD = ["Facturación y ventas", "Causación de compras", "Egresos (pagos)", "Conciliaciones bancarias"]


# --------------------------------------------------------------------------- lectura
def leer_xlsx(archivo):
    import openpyxl

    wb = openpyxl.load_workbook(archivo, read_only=True, data_only=True)
    return {ws.title.strip(): [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}


def _txt(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _fecha(v):
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    t = _txt(v)
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t)
    return date(int(m[3]), int(m[2]), int(m[1])) if m else None


def _pesos(v):
    if isinstance(v, (int, float, Decimal)):
        return Decimal(str(v))
    t = re.sub(r"[^\d,]", "", _txt(v)).replace(",", ".")
    try:
        return Decimal(t) if t else None
    except InvalidOperation:
        return None


def _si(v):
    return _txt(v).lower() in ("sí", "si", "true", "1", "x", "verdadero")


def _tabla(filas, primera):
    """Busca la fila de encabezado (la que tiene `primera`) y devuelve dicts por columna."""
    for i, f in enumerate(filas):
        cab = [_txt(c) for c in f]
        if primera in cab:
            inicio = cab.index(primera)
            nombres = cab[inicio:]
            for g in filas[i + 1:]:
                fila = [g[j] if j < len(g) else None for j in range(inicio, inicio + len(nombres))]
                if any(_txt(c) for c in fila):
                    yield dict(zip(nombres, fila))
            return


# --------------------------------------------------------------------------- importación
@transaction.atomic
def importar_control(organizacion, hojas, hoy=None):
    r = {"integrantes": 0, "obligaciones": 0, "vencimientos": 0, "festivos": 0, "clientes_nuevos": 0,
         "clientes_actualizados": 0, "tareas_nuevas": 0, "tareas_actualizadas": 0, "fechas_recuperadas": 0,
         "avisos": []}
    aviso = lambda t: t not in r["avisos"] and len(r["avisos"]) < 60 and r["avisos"].append(t)

    # Equipo
    equipo = {}
    for f in _tabla(hojas.get("EQUIPO", []), "Nombre"):
        nombre = _txt(f.get("Nombre"))
        if not nombre:
            continue
        i, _ = Integrante.objects.update_or_create(organizacion=organizacion, nombre=nombre, defaults={
            "rol": ROLES.get(_txt(f.get("Rol")).lower(), "ANA"), "correo": _txt(f.get("Correo")),
            "activo": _txt(f.get("Activo")).lower() != "no"})
        equipo[nombre.lower()] = i
        r["integrantes"] += 1

    def persona(nombre):
        nombre = _txt(nombre)
        if not nombre:
            return None
        if nombre.lower() not in equipo:
            equipo[nombre.lower()], _ = Integrante.objects.get_or_create(organizacion=organizacion, nombre=nombre)
            aviso(f"«{nombre}» no estaba en EQUIPO: se creó como analista.")
        return equipo[nombre.lower()]

    # Tableros y obligaciones (GUIA: columnas Obligaciones / Responsabilidad / Abreviatura)
    tableros = {}
    for orden, (nombre, color) in enumerate(TABLEROS):
        tableros[nombre.lower()], _ = Responsabilidad.objects.get_or_create(
            organizacion=organizacion, nombre=nombre, defaults={"color": color, "orden": orden})
    calendario = list(_tabla(hojas.get("CALENDARIO", []), "Clave"))
    claves = {}
    for f in calendario:
        claves.setdefault(_txt(f.get("Obligación")), set()).add(_txt(f.get("Último dígito")))

    obligaciones = {}
    for f in _tabla(hojas.get("GUIA", []), "Obligaciones"):
        nombre, tablero = _txt(f.get("Obligaciones")), _txt(f.get("Responsabilidad"))
        if not nombre or not tablero:
            continue
        resp = tableros.get(tablero.lower())
        if resp is None:
            resp = tableros[tablero.lower()] = Responsabilidad.objects.create(
                organizacion=organizacion, nombre=tablero, orden=len(tableros))
        c = claves.get(nombre, set())
        calculo = ("PIL" if nombre.startswith("PILA") else "TOD" if c and c <= {"Todos"} else "DIG")
        o, _ = Obligacion.objects.update_or_create(responsabilidad=resp, nombre=nombre, defaults={
            "abreviatura": _txt(f.get("Abreviatura")), "calculo": calculo,
            "requiere_revision": resp.nombre not in SIN_REVISION,
            "dias_internos": 0 if resp.nombre in FECHA_INTERNA_YA else 3})
        obligaciones[nombre.lower()] = o
        r["obligaciones"] += 1

    def obligacion(nombre):
        o = obligaciones.get(_txt(nombre).lower())
        if o is None and _txt(nombre):
            aviso(f"La obligación «{_txt(nombre)}» no está en la GUIA: se omitieron sus filas.")
        return o

    # Calendario y festivos
    for f in calendario:
        o, fecha = obligacion(f.get("Obligación")), _fecha(f.get("Fecha límite"))
        if o and fecha:
            Vencimiento.objects.update_or_create(
                obligacion=o, periodo=_txt(f.get("Periodo")), clave=_txt(f.get("Último dígito")) or "Todos",
                defaults={"fecha": fecha, "fuente": _txt(f.get("Fuente"))[:200]})
            r["vencimientos"] += 1
        fest = _fecha(f.get("Festivos (Colombia)"))
        if fest:
            r["festivos"] += Festivo.objects.get_or_create(fecha=fest)[1]

    # Clientes
    fichas = {}
    for f in _tabla(hojas.get("CLIENTES", []), "Cliente"):
        nit, nombre = S.solo_digitos(f.get("NIT")), _txt(f.get("Cliente"))
        if not nit:
            aviso(f"El cliente «{nombre}» no tiene NIT: no se importó.")
            continue
        programa = "SIIGO" if "siigo" in _txt(f.get("Programa contable")).lower() else "WO"
        empresa = Empresa.objects.filter(organizacion=organizacion, nit=nit).first()
        if empresa is None:
            empresa = Empresa.objects.create(organizacion=organizacion, nit=nit, razon_social=nombre,
                                             programa_contable=programa)
            r["clientes_nuevos"] += 1
        else:
            r["clientes_actualizados"] += 1
        empresa.dv = _txt(f.get("DV"))[:1] or empresa.dv
        empresa.regimen_simple = _txt(f.get("Régimen")).upper() == "SIMPLE"
        empresa.agente_retencion = _si(f.get("Agente de retención"))
        empresa.activa = _txt(f.get("Estado")).lower() in ("", "activo")
        empresa.save()
        # Módulos según los servicios de la hoja (solo agrega: no quita lo que ya tenga contratado)
        servicios = []
        if _si(f.get("Contabilidad mensual")) or empresa.programa_contable == Empresa.Programa.KAIZEN:
            servicios.append(modulos.CONTABILIDAD)
        if _si(f.get("Liquidación de nómina")) or _si(f.get("Nómina electrónica")):
            servicios.append(modulos.NOMINA)
        if modulos.agregar(empresa, servicios):
            r["modulos_activados"] = r.get("modulos_activados", 0) + 1
        ficha, _ = FichaCliente.objects.update_or_create(empresa=empresa, defaults={
            "tipo_persona": _txt(f.get("Tipo"))[:20], "regimen": _txt(f.get("Régimen"))[:20],
            "analista": persona(f.get("Analista responsable")), "revisor": persona(f.get("Revisor")),
            "correo_avisos": _txt(f.get("Correo del cliente (avisos)")), "contacto": _txt(f.get("Contacto del cliente"))[:120],
            "observaciones": _txt(f.get("Observaciones")), "honorario_mensual": _pesos(f.get("Honorario mensual vigente")),
            "cobro": _txt(f.get("Cobro del servicio"))[:20], "factura": _txt(f.get("Factura (quién)"))[:120]})
        # Obligaciones que se desprenden de sus responsabilidades
        nombres = []
        iva = _txt(f.get("IVA")).lower()
        nombres += ["IVA bimestral"] if "bimestral" in iva else ["IVA cuatrimestral"] if "cuatrimestral" in iva else \
            ["IVA anual SIMPLE"] if "anual" in iva else []
        nombres += ["Retención en la fuente"] if _si(f.get("Agente de retención")) else []
        nombres += ["ReteICA Bogotá"] if _si(f.get("ReteICA Bogotá")) else []
        nombres += ["Anticipo SIMPLE"] if _si(f.get("Anticipo SIMPLE")) else []
        nombres += ["PILA (seguridad social)"] if _si(f.get("Seguridad social (PILA)")) else []
        nombres += ["Nómina electrónica"] if _si(f.get("Nómina electrónica")) else []
        nombres += CONTABILIDAD if _si(f.get("Contabilidad mensual")) else []
        nombres += ["Liquidación de nómina"] if _si(f.get("Liquidación de nómina")) else []
        nombres += ["Supersalud"] if _si(f.get("Supersalud")) else []
        nombres += ["Contraprestación MinTIC", "Contribución CRC"] if _si(f.get("Telecomunicaciones (MinTIC y CRC)")) else []
        ficha.obligaciones.add(*[o for o in (obligaciones.get(n.lower()) for n in nombres) if o])
        fichas[nit] = ficha
        fichas[nombre.lower()] = ficha

    # Entregas marcadas en las listas de chequeo (pueden no coincidir con TAREAS: se unen)
    entregadas = set()
    for nombre_hoja, filas in hojas.items():
        if nombre_hoja in ("TAREAS", "CALENDARIO", "CLIENTES"):
            continue
        for f in _tabla(filas, "Clave"):
            if "Entregado" in f and _si(f.get("Entregado")):
                entregadas.add(_txt(f.get("Clave")).lower())

    # Tareas
    feriados = S.festivos()
    for f in _tabla(hojas.get("TAREAS", []), "N°"):
        cliente, nit = _txt(f.get("Cliente")), S.solo_digitos(f.get("NIT"))
        ficha = fichas.get(nit) or fichas.get(cliente.lower())
        o = obligacion(f.get("Obligación"))
        if o is None:
            continue
        if ficha is None:
            aviso(f"«{cliente}» está en TAREAS pero no en CLIENTES: se omitieron sus tareas.")
            continue
        periodo = _txt(f.get("Periodo"))
        estado = ESTADOS.get(_txt(f.get("Estado")).lower(), "PEN")
        entregado = _si(f.get("Entregado")) or f"{cliente}|{o.nombre}|{periodo}".lower() in entregadas
        marca = f.get("Fecha y hora de la marca")
        marca = marca if isinstance(marca, datetime) else None
        presentacion = _fecha(f.get("Fecha de presentación"))
        t, nueva = Tarea.objects.get_or_create(organizacion=organizacion, empresa=ficha.empresa, obligacion=o,
                                               periodo=periodo)
        t.analista = persona(f.get("Analista")) or ficha.analista
        t.revisor = persona(f.get("Revisor asignado")) or ficha.revisor
        t.fecha_limite = _fecha(f.get("Fecha límite legal"))
        sin_fecha = t.fecha_limite is None
        S.calcular_fechas(t, feriados)  # el dígito sale del NIT: se recuperan las «Sin fecha»
        r["fechas_recuperadas"] += sin_fecha and t.fecha_limite is not None
        t.estado, t.entregado = estado, entregado
        t.fecha_presentacion = presentacion
        t.numero_formulario = _txt(f.get("N° de formulario"))[:40]
        t.valor_pagado = _pesos(f.get("Valor pagado"))
        t.revisado_por = persona(f.get("Revisado por"))
        t.fecha_revision = _fecha(f.get("Fecha de revisión"))
        t.soporte = _txt(f.get("Soporte (enlace)"))[:500]
        t.aviso_cliente = AVISOS.get(_txt(f.get("Aviso al cliente")).lower(), "PEN")
        t.observaciones = _txt(f.get("Observaciones"))
        if t.cumplida:
            t.cumplida_en = t.cumplida_en or (timezone.make_aware(marca) if marca else None)
        else:
            t.cumplida_en = None
        t.save()  # importación histórica: no se exige la revisión retroactiva
        r["tareas_nuevas" if nueva else "tareas_actualizadas"] += 1
        ficha.obligaciones.add(o) if estado != "NA" else None
    return r
