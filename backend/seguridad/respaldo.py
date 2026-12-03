"""
Respaldo y restauración de una empresa (inquilino).

El sistema descubre solo qué tablas pertenecen a una empresa: cualquier modelo con una cadena de llaves
foráneas que llegue a Empresa (empresa, punto_venta__empresa, venta__punto_venta__empresa…). Así, un
modelo nuevo entra al respaldo sin tocar este archivo.

- exportar(empresa): todos sus registros, en orden de dependencias.
- verificar(datos): que cada referencia apunte a algo del respaldo o que ya exista en la base
  (usuarios, catálogo global, organización). Es lo que garantiza que la restauración funcione.
- restaurar(datos): carga el respaldo en una base donde esa empresa no existe.
No incluye el historial de cambios (simple_history) ni los archivos (XML, soportes), que van aparte.
"""
from collections import defaultdict

from django.apps import apps
from django.core import serializers
from django.db import connection, transaction
from django.utils import timezone

from empresas.models import Empresa

FORMATO = "kaizen-respaldo-1"
EXCLUIR_APPS = {"admin", "auth", "contenttypes", "sessions", "simple_history"}


def _modelos():
    for m in apps.get_models():
        if m._meta.app_label in EXCLUIR_APPS or m._meta.proxy or not m._meta.managed:
            continue
        if m.__name__.startswith("Historical"):
            continue
        yield m


def rutas():
    """{modelo: ruta de filtro hacia la empresa}, por la cadena de llaves foráneas más corta."""
    ruta = {Empresa: "pk"}
    pendientes = [m for m in _modelos() if m is not Empresa]
    cambio = True
    while cambio:
        cambio = False
        for m in list(pendientes):
            for f in m._meta.get_fields():
                if not (f.many_to_one or f.one_to_one) or not f.concrete or f.related_model is None:
                    continue
                destino = f.related_model
                if destino in ruta and destino is not m:
                    ruta[m] = f.name if destino is Empresa else f"{f.name}__{ruta[destino]}"
                    pendientes.remove(m)
                    cambio = True
                    break
    return ruta


def _orden(modelos):
    """Orden de dependencias: primero lo referenciado, luego lo que referencia."""
    hecho, salida = set(), []

    def visitar(m, pila=()):
        if m in hecho or m in pila:
            return
        for f in m._meta.get_fields():
            if (f.many_to_one or f.one_to_one) and f.concrete and f.related_model in modelos:
                visitar(f.related_model, (*pila, m))
        hecho.add(m)
        salida.append(m)

    for m in modelos:
        visitar(m)
    return salida


def exportar(empresa):
    r = rutas()
    objetos, conteo = [], {}
    for m in _orden(list(r)):
        filtro = {r[m] if r[m] != "pk" else "pk": empresa.pk}
        qs = m._default_manager.filter(**filtro).distinct().order_by("pk")
        lista = list(qs)
        if lista:
            objetos.extend(serializers.serialize("python", lista))
            conteo[m._meta.label] = len(lista)
    for o in objetos:  # JSON simple
        o["fields"] = {k: (str(v) if not isinstance(v, (int, float, bool, str, list, dict, type(None))) else v)
                       for k, v in o["fields"].items()}
    return {"formato": FORMATO, "creado": timezone.now().isoformat(), "empresa": {"id": empresa.pk, "nit": empresa.nit,
            "razon_social": empresa.razon_social}, "conteo": conteo, "objetos": objetos}


def verificar(datos):
    """Referencias que no están ni en el respaldo ni en la base. Vacío = se puede restaurar."""
    if datos.get("formato") != FORMATO:
        return ["El archivo no es un respaldo de Kaizen."]
    presentes = defaultdict(set)
    for o in datos["objetos"]:
        presentes[o["model"]].add(str(o["pk"]))
    faltan = set()
    for o in datos["objetos"]:
        m = apps.get_model(o["model"])
        for f in m._meta.get_fields():
            if not f.concrete or f.related_model is None:
                continue
            valores = o["fields"].get(f.name)
            if valores in (None, "", []):
                continue
            destino = f.related_model._meta.label_lower
            for v in (valores if f.many_to_many else [valores]):
                if str(v) in presentes[destino]:
                    continue
                if not f.related_model._default_manager.filter(pk=v).exists():
                    faltan.add(f"{m._meta.label}.{f.name} → {f.related_model._meta.label} #{v}")
    return sorted(faltan)[:100]


def restaurar(datos):
    """Carga el respaldo. Se niega si la empresa ya existe o si faltan referencias."""
    if Empresa.objects.filter(pk=datos.get("empresa", {}).get("id")).exists():
        raise ValueError("La empresa del respaldo ya existe en esta base: no se sobrescribe.")
    faltan = verificar(datos)
    if faltan:
        raise ValueError("Faltan referencias: " + "; ".join(faltan[:10]))
    with transaction.atomic(), connection.constraint_checks_disabled():
        guardados = 0
        for obj in serializers.deserialize("python", datos["objetos"]):
            obj.save()
            guardados += 1
    connection.check_constraints()
    return guardados
