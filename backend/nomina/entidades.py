"""
Entidades de seguridad social y parafiscales, cada una con su auxiliar fija en el PUC de la nómina.

Kaizen crea estas auxiliares en todas las empresas (subcuenta + código de 2 dígitos) y los usuarios no las
crean, renombran ni desactivan: así todas las empresas usan el mismo código para la misma entidad.
Fuentes: listado de EPS de MinSalud (jun. 2025, Decreto 182 de 2026), directorio de ARL de MinSalud,
AFP y fondos de cesantías vigilados por la Superfinanciera, cajas de compensación de la Supersubsidio.
Para agregar una entidad: añádala AL FINAL de su lista (el código es la posición) y cree una migración que
llame a crear_auxiliares().
"""

import unicodedata

# subcuenta -> [(nombre de la auxiliar, alias con que se reconoce en la ficha del empleado)]
EPS = [
    ("NUEVA EPS", ["NUEVA EPS"]), ("EPS SANITAS", ["SANITAS"]), ("EPS SURA", ["SURA", "SURAMERICANA"]),
    ("SALUD TOTAL EPS", ["SALUD TOTAL"]), ("COMPENSAR EPS", ["COMPENSAR"]), ("FAMISANAR EPS", ["FAMISANAR"]),
    ("ALIANSALUD EPS", ["ALIANSALUD", "ALIAN SALUD", "COLMEDICA"]), ("SOS EPS", ["SOS", "SERVICIO OCCIDENTAL"]),
    ("COOSALUD EPS", ["COOSALUD"]), ("MUTUAL SER EPS", ["MUTUAL SER", "MUTUALSER"]), ("SALUD MIA EPS", ["SALUD MIA"]),
    ("CAPITAL SALUD EPS", ["CAPITAL SALUD"]), ("SAVIA SALUD EPS", ["SAVIA SALUD", "SAVIA"]),
    ("CAJACOPI EPS", ["CAJACOPI"]), ("EMSSANAR EPS", ["EMSSANAR"]), ("ASMET SALUD EPS", ["ASMET"]),
    ("EPS FAMILIAR DE COLOMBIA", ["FAMILIAR DE COLOMBIA"]), ("CAPRESOCA EPS", ["CAPRESOCA"]),
    ("COMFACHOCO EPS", ["COMFACHOCO EPS"]), ("COMFAORIENTE EPS", ["COMFAORIENTE EPS"]), ("DUSAKAWI EPSI", ["DUSAKAWI"]),
    ("ANAS WAYUU EPSI", ["ANAS WAYUU"]), ("MALLAMAS EPSI", ["MALLAMAS"]), ("PIJAOS SALUD EPSI", ["PIJAOS"]),
]
PENSION = [
    ("COLPENSIONES", ["COLPENSIONES", "ISS"]), ("PORVENIR", ["PORVENIR"]), ("PROTECCION", ["PROTECCION"]),
    ("COLFONDOS", ["COLFONDOS"]), ("SKANDIA", ["SKANDIA", "OLD MUTUAL"]),
]
CESANTIAS = [
    ("PORVENIR", ["PORVENIR"]), ("PROTECCION", ["PROTECCION"]), ("COLFONDOS", ["COLFONDOS"]),
    ("SKANDIA", ["SKANDIA", "OLD MUTUAL"]), ("FONDO NACIONAL DEL AHORRO", ["FONDO NACIONAL DEL AHORRO", "FNA"]),
]
ARL = [
    ("POSITIVA", ["POSITIVA"]), ("ARL SURA", ["SURA", "SURAMERICANA"]), ("SEGUROS BOLIVAR", ["BOLIVAR"]),
    ("COLMENA", ["COLMENA"]), ("AXA COLPATRIA", ["AXA", "COLPATRIA"]), ("SEGUROS DE VIDA ALFA", ["ALFA"]),
    ("MAPFRE", ["MAPFRE"]), ("HDI SEGUROS (ANTES LIBERTY)", ["HDI", "LIBERTY"]), ("LA EQUIDAD", ["EQUIDAD"]),
]
PARAFISCALES = [
    ("ICBF", ["ICBF"]), ("SENA", ["SENA"]),
    ("COMFAMA", ["COMFAMA"]), ("COMFENALCO ANTIOQUIA", ["COMFENALCO ANTIOQUIA"]), ("CAFAM", ["CAFAM"]),
    ("COLSUBSIDIO", ["COLSUBSIDIO"]), ("COMPENSAR", ["COMPENSAR"]), ("COMFACUNDI", ["COMFACUNDI"]),
    ("COMFANDI", ["COMFANDI"]), ("COMFENALCO VALLE", ["COMFENALCO VALLE"]), ("COMBARRANQUILLA", ["COMBARRANQUILLA"]),
    ("COMFAMILIAR ATLANTICO", ["COMFAMILIAR ATLANTICO"]), ("COMFENALCO CARTAGENA", ["COMFENALCO CARTAGENA"]),
    ("COMFAMILIAR CARTAGENA Y BOLIVAR", ["COMFAMILIAR CARTAGENA", "COMFAMILIAR BOLIVAR"]), ("COMFABOY", ["COMFABOY"]),
    ("CONFA CALDAS", ["CONFA"]), ("COMFACA", ["COMFACA"]), ("COMFACASANARE", ["COMFACASANARE"]),
    ("COMFACAUCA", ["COMFACAUCA"]), ("COMFACESAR", ["COMFACESAR"]), ("COMFACOR", ["COMFACOR"]),
    ("COMFACHOCO", ["COMFACHOCO"]), ("COMFAGUAJIRA", ["COMFAGUAJIRA"]), ("COMFAMILIAR HUILA", ["COMFAMILIAR HUILA", "COMFAMILIAR NEIVA"]),
    ("CAJAMAG", ["CAJAMAG"]), ("COFREM", ["COFREM"]), ("COMFAMILIAR NARINO", ["COMFAMILIAR NARINO"]),
    ("COMFANORTE", ["COMFANORTE"]), ("COMFAORIENTE", ["COMFAORIENTE"]), ("COMFAMILIAR PUTUMAYO", ["COMFAMILIAR PUTUMAYO"]),
    ("COMFENALCO QUINDIO", ["COMFENALCO QUINDIO"]), ("COMFAMILIAR RISARALDA", ["COMFAMILIAR RISARALDA"]),
    ("CAJASAN", ["CAJASAN"]), ("COMFENALCO SANTANDER", ["COMFENALCO SANTANDER"]), ("COMFASUCRE", ["COMFASUCRE"]),
    ("COMFATOLIMA", ["COMFATOLIMA"]), ("COMFENALCO TOLIMA", ["COMFENALCO TOLIMA"]), ("COMFIAR ARAUCA", ["COMFIAR"]),
    ("CAJASAI SAN ANDRES", ["CAJASAI"]), ("COMFAMILIAR GUAVIARE", ["COMFAMILIAR GUAVIARE"]),
]
CATALOGO = {"237005": EPS, "238030": PENSION, "251010": CESANTIAS, "237006": ARL, "237010": PARAFISCALES}
SUBCUENTAS = tuple(CATALOGO)
LISTAS = {"eps": EPS, "pension": PENSION, "cesantias": CESANTIAS, "arl": ARL,
          "caja": [x for x in PARAFISCALES if x[0] not in ("ICBF", "SENA")]}


def norm(t):
    t = unicodedata.normalize("NFKD", str(t or "")).encode("ascii", "ignore").decode().upper()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in t).split())


def codigo(subcuenta, nombre):
    """(código de 8 dígitos, nombre oficial) de la entidad escrita en la ficha, o None si no se reconoce."""
    texto = f" {norm(nombre)} "
    if not texto.strip():
        return None
    mejor = None
    for i, (oficial, alias) in enumerate(CATALOGO[subcuenta], start=1):
        for a in [oficial] + alias:
            if f" {norm(a)} " in texto and (mejor is None or len(a) > mejor[2]):
                mejor = (f"{subcuenta}{i:02d}", oficial, len(a))
    return mejor and mejor[:2]


def protegida(codigo_cuenta):
    """Las auxiliares de entidades (y sus subcuentas) son de Kaizen: no se crean, renombran ni desactivan a mano."""
    return str(codigo_cuenta)[:6] in SUBCUENTAS and len(str(codigo_cuenta)) >= 6


def crear_auxiliares(empresa_id, Cuenta):
    """Crea en la empresa las auxiliares que falten (si tiene el PUC). Cuenta = modelo CuentaPUC (o el histórico)."""
    subs = {c.codigo: c for c in Cuenta.objects.filter(empresa_id=empresa_id, codigo__in=SUBCUENTAS)}
    tiene = set(Cuenta.objects.filter(empresa_id=empresa_id, codigo__regex=r"^(" + "|".join(SUBCUENTAS) + r")\d{2}$")
                .values_list("codigo", flat=True))
    nuevas = [Cuenta(empresa_id=empresa_id, codigo=f"{s}{i:02d}", nombre=n, movimiento=True, activa=True)
              for s in subs for i, (n, _) in enumerate(CATALOGO[s], start=1) if f"{s}{i:02d}" not in tiene]
    Cuenta.objects.bulk_create(nuevas, batch_size=500)
    Cuenta.objects.filter(empresa_id=empresa_id, codigo__in=list(subs)).update(movimiento=False, activa=True)
    return len(nuevas)
