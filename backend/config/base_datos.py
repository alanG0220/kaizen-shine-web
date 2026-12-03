"""
Lee DATABASE_URL con tolerancia a errores de pegado y, si no sirve, explica por qué
sin mostrar la contraseña ni la cadena (para que el log de Render no filtre el secreto).
"""
import os
import re

import dj_database_url
from django.core.exceptions import ImproperlyConfigured


def limpiar(valor):
    v = (valor or "").strip().strip("'\"").strip()
    if v.upper().startswith("DATABASE_URL="):  # se pegó la línea completa del .env
        v = v.split("=", 1)[1].strip().strip("'\"").strip()
    # Supabase muestra la plantilla con [YOUR-PASSWORD]: si quedaron los corchetes alrededor de la contraseña, se quitan
    v = re.sub(r"^(postgres(?:ql)?://[^:/@]+:)\[([^\]@/]*)\](@)", r"\1\2\3", v, flags=re.I)
    return v


def problemas(v):
    """Lista de causas probables, sin revelar el contenido."""
    p = []
    if v.lower().startswith("psql"):
        p.append("se pegó el comando psql completo; use solo la cadena que empieza por postgresql://")
    if v.lower().startswith("jdbc:"):
        p.append("es la cadena JDBC; use la URI que empieza por postgresql://")
    elif not re.match(r"^postgres(ql)?://", v, re.I) and not v.startswith("sqlite"):
        p.append("no empieza por postgresql://")
    if "[" in v or "]" in v:
        p.append("tiene corchetes: quedó la plantilla [YOUR-PASSWORD] o los corchetes alrededor de la contraseña")
    if "<" in v or ">" in v:
        p.append("tiene los signos < > de la plantilla")
    if re.search(r"\s", v):
        p.append("tiene espacios o saltos de línea en medio")
    if v.count("@") > 1:
        p.append("tiene más de una @: la contraseña lleva @ y debe escribirse %40")
    if "#" in v or "?" in v.split("@")[0]:
        p.append("la contraseña lleva # o ?: deben escribirse %23 y %3F")
    if "://" in v and "@" not in v:
        p.append("falta usuario:contraseña@ antes del servidor")
    return p


def configuracion(base_dir):
    v = limpiar(os.environ.get("DATABASE_URL"))
    ssl = os.environ.get("DATABASE_SSL", "0") == "1"
    if not v:
        return dj_database_url.parse(f"sqlite:///{base_dir / 'db.sqlite3'}", conn_max_age=600)
    try:
        return dj_database_url.parse(v, conn_max_age=600, ssl_require=ssl)
    except Exception:  # ParseError u otro: nunca imprimir el valor
        causas = problemas(v) or ["revise que sea exactamente la URI del Session pooler de Supabase"]
        raise ImproperlyConfigured(
            "DATABASE_URL no es una URL válida (no se muestra para no exponer la contraseña). Causas probables: "
            + "; ".join(causas) + ". Formato esperado: postgresql://postgres.<proyecto>:<contraseña>@"
            "aws-0-us-east-1.pooler.supabase.com:5432/postgres"
        ) from None
