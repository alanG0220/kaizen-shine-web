"""Sincronización de resoluciones con la DIAN (GetNumberingRange). Respuesta ficticia, sin red."""
from datetime import date
from unittest import mock

from django.test import TestCase

from config import pruebas as P
from facturacion_electronica.models import ConfiguracionEmisor, ResolucionNumeracion
from facturacion_electronica.motor import soap
from facturacion_electronica.sincronizar_rangos import sincronizar

RESPUESTA = b"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body>
<GetNumberingRangeResponse xmlns="http://wcf.dian.colombia"><GetNumberingRangeResult
 xmlns:b="http://schemas.datacontract.org/2004/07/NumberRangeResponseList">
<b:OperationCode>100</b:OperationCode><b:OperationDescription>Accion completada OK</b:OperationDescription>
<b:ResponseList>
<c:NumberRangeResponse xmlns:c="http://schemas.datacontract.org/2004/07/NumberRangeResponse">
<c:ResolutionNumber>18760000001</c:ResolutionNumber><c:ResolutionDate>2026-12-01</c:ResolutionDate><c:Prefix>FVE</c:Prefix>
<c:FromNumber>1</c:FromNumber><c:ToNumber>2000000</c:ToNumber><c:ValidDateFrom>2026-12-01</c:ValidDateFrom>
<c:ValidDateTo>2028-12-01</c:ValidDateTo><c:TechnicalKey>clave-ficticia</c:TechnicalKey></c:NumberRangeResponse>
<c:NumberRangeResponse xmlns:c="http://schemas.datacontract.org/2004/07/NumberRangeResponse">
<c:ResolutionNumber>18760000002</c:ResolutionNumber><c:ResolutionDate>2026-12-05</c:ResolutionDate><c:Prefix>SETT</c:Prefix>
<c:FromNumber>1</c:FromNumber><c:ToNumber>5000</c:ToNumber><c:ValidDateFrom>2026-12-05</c:ValidDateFrom>
<c:ValidDateTo>2027-12-05</c:ValidDateTo><c:TechnicalKey>otra-clave</c:TechnicalKey></c:NumberRangeResponse>
</b:ResponseList></GetNumberingRangeResult></GetNumberingRangeResponse></s:Body></s:Envelope>"""


class SincronizarRangosTest(TestCase):
    def setUp(self):
        self.e = P.empresa(P.org(), "900222333", programa="KAI")
        self.config = ConfiguracionEmisor.objects.create(empresa=self.e, ambiente="1", software_id="sw-ficticio")
        self.res = ResolucionNumeracion.objects.create(
            emisor=self.config, tipo_documento="20", numero_resolucion="18760000001", fecha_resolucion=date(2026, 12, 1),
            prefijo="FVE", desde=1, hasta=1000000, vigencia_desde=date(2026, 12, 1), vigencia_hasta=date(2027, 12, 1))

    def test_lee_y_actualiza(self):
        rangos = soap.interpretar_rangos(RESPUESTA)
        self.assertEqual([r["prefijo"] for r in rangos], ["FVE", "SETT"])
        r = sincronizar(self.e, rangos)
        self.assertEqual((r["actualizadas"], [n["prefijo"] for n in r["nuevas"]], r["produccion"]), (1, ["SETT"], True))
        self.assertNotIn("clave_tecnica", r["nuevas"][0])  # la clave técnica no sale por la API
        self.res.refresh_from_db()
        self.assertEqual((self.res.hasta, self.res.vigencia_hasta), (2000000, date(2028, 12, 1)))
        self.assertTrue(self.res.clave_tecnica_cifrada)
        r = sincronizar(self.e, rangos, {("18760000002", "SETT"): "01"})
        self.assertEqual((r["actualizadas"], r["nuevas"]), (2, []))
        self.assertEqual(ResolucionNumeracion.objects.get(prefijo="SETT").tipo_documento, "01")

    def test_error_dian(self):
        falla = b"""<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body><R xmlns="x">
<OperationCode>301</OperationCode><OperationDescription>Software no autorizado</OperationDescription></R></s:Body></s:Envelope>"""
        with self.assertRaisesMessage(soap.ErrorDIAN, "Software no autorizado"):
            soap.interpretar_rangos(falla)

    def test_api_sin_certificado(self):
        P.usuario("conta", self.e.organizacion, accesos=[(self.e, "CON")])
        with mock.patch("documentos.dian.certificado.certificado_de", side_effect=Exception):
            pass
        r = P.cliente("conta", self.e).post("/api/pos/config/resoluciones-dian/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("certificado", r.data["error"])
