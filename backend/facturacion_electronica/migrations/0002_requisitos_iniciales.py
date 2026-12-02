"""Precarga los requisitos de habilitación como Proveedor Tecnológico (Res. DIAN 000165/2023, art. 55)."""
from django.db import migrations

REQUISITOS = [
    ("CONST", "Sociedad constituida en Colombia e inscrita en el RUT", "O sucursal de sociedad extranjera.", False),
    ("OBJETO", "Objeto social incluye generación, transmisión, expedición, entrega y recepción de factura electrónica",
     "Incluye notas débito y crédito e instrumentos derivados. Debe mantenerse mientras sea PT.", False),
    ("PATRIM", "Patrimonio contable mínimo de 20.000 UVT",
     "Y propiedad, planta y equipo de al menos 10.000 UVT ubicados en Colombia. Validar contra la UVT del año.", True),
    ("ISO27001", "Certificación ISO 27001",
     "Si no se tiene al solicitar, compromiso de obtenerla dentro de los 18 meses siguientes a la notificación.", False),
    ("CONTING", "Plan de contingencia firmado por el representante legal", "Actualización anual.", True),
    ("FE_PROPIA", "Estar habilitado como facturador electrónico", "Kaizen debe facturar electrónicamente sus propias operaciones.", False),
    ("INFRA", "Documentación de infraestructura física, tecnológica, de seguridad y arquitectura del servicio",
     "Actualización anual.", True),
    ("ANS", "Niveles de servicio: incidentes por criticidad con tiempos de respuesta máximo, mínimo y promedio", "", False),
    ("PQRSF", "Canal de PQRSF con trazabilidad y personal formado en atención al cliente", "Disponible para revisión de la DIAN.", False),
    ("PERSONAL", "Personal profesional (contable, económico, derecho o tecnología) con conocimiento en UBL, XML y XSD", "", True),
    ("PUBLIC", "Autorización para publicar razón social, NIT y correo en el registro de la DIAN", "", False),
    ("SOCIOS", "Información de representantes, junta directiva, socios y accionistas",
     "Actualizar a más tardar el 30 de abril de cada año.", True),
    ("PRUEBAS", "Pruebas tecnológicas del software superadas", "Después de la visita de verificación de la DIAN.", False),
    ("RENOV", "Renovación de la habilitación", "Vigencia 5 años; solicitar al menos 3 meses antes del vencimiento.", False),
]


def cargar(apps, schema_editor):
    R = apps.get_model("facturacion_electronica", "RequisitoHabilitacion")
    for i, (cod, req, det, anual) in enumerate(REQUISITOS, start=1):
        R.objects.update_or_create(
            codigo=cod, defaults={"requisito": req, "detalle": det, "actualizacion_anual": anual, "orden": i}
        )


class Migration(migrations.Migration):
    dependencies = [("facturacion_electronica", "0001_initial")]
    operations = [migrations.RunPython(cargar, migrations.RunPython.noop)]
