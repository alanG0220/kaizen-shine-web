"""
Motor propio de documentos electrónicos DIAN (modo «Software propio / desarrollo adquirido»).

codigos  → CUFE, CUDE, SoftwareSecurityCode y QR (Anexo técnico 1.9, numerales 11.2, 11.4, 11.7 y 11.8).
ubl      → XML UBL 2.1 de la factura electrónica de venta y sus notas.
firma    → firma XAdES-EPES con el certificado de la empresa (numeral 10).
soap     → servicio web de la DIAN con WS-Security (SendTestSetAsync, SendBillSync, GetStatusZip).
emision  → orquesta: numerar, armar, firmar, comprimir, enviar y guardar la respuesta.
"""
