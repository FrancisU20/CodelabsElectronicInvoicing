import pytest
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from lxml import etree

from invoicing.adapters.signing.sri_invoice_xml import SCHEMAS, _tax_information
from invoicing.adapters.signing.sri_profile_signer import SriProfileSigner
from invoicing.adapters.signing.sri_signature_verifier import verify_signature
from invoicing.application.series.invoice_number import InvoiceNumber
from invoicing.domain.access_key import AccessKey
from invoicing.ports.services.certificate_material import CertificateMaterial
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_series_turn import START
from tests.acceptance.test_sign_invoice import ISSUER
from tests.acceptance.test_sign_invoice import identity as identity

WITHHOLDING_TYPE = "07"
ATS_DETAILS = """<infoCompRetencion><fechaEmision>10/12/2026</fechaEmision>
<tipoIdentificacionSujetoRetenido>06</tipoIdentificacionSujetoRetenido><parteRel>NO</parteRel>
<razonSocialSujetoRetenido>SUJETO SINTETICO</razonSocialSujetoRetenido>
<identificacionSujetoRetenido>TEST-07</identificacionSujetoRetenido>
<periodoFiscal>12/2026</periodoFiscal></infoCompRetencion>
<docsSustento><docSustento><codSustento>01</codSustento><codDocSustento>01</codDocSustento>
<numDocSustento>001001000000001</numDocSustento><fechaEmisionDocSustento>10/12/2026</fechaEmisionDocSustento>
<pagoLocExt>01</pagoLocExt><totalSinImpuestos>100.00</totalSinImpuestos><importeTotal>115.00</importeTotal>
<impuestosDocSustento><impuestoDocSustento><codImpuestoDocSustento>2</codImpuestoDocSustento>
<codigoPorcentaje>4</codigoPorcentaje><baseImponible>100.00</baseImponible><tarifa>15.00</tarifa>
<valorImpuesto>15.00</valorImpuesto></impuestoDocSustento></impuestosDocSustento>
<retenciones><retencion><codigo>1</codigo><codigoRetencion>303</codigoRetencion>
<baseImponible>100.00</baseImponible><porcentajeRetener>10.00</porcentajeRetener>
<valorRetenido>10.00</valorRetenido></retencion></retenciones>
<pagos><pago><formaPago>20</formaPago><total>115.00</total></pago></pagos></docSustento></docsSustento>
<infoAdicional><campoAdicional nombre="RUC Proveedor">9999999999001</campoAdicional>
</infoAdicional>"""


@pytest.mark.arch("§2 §2.2 §7.2")
def test_withholding_ats_schema_and_xades_signature(
    identity: tuple[CertificateMaterial, str],
) -> None:
    number = InvoiceNumber.read(
        SCOPE,
        {"estab": "001", "ptoEmi": "001", "secuencial": "000000007", "fechaEmision": "10/12/2026"},
        WITHHOLDING_TYPE,
    )
    access_key = number.access_key("12345678")
    decoded = AccessKey.decode(access_key)
    assert number.series.partition.endswith("#07") and decoded.document_type == WITHHOLDING_TYPE
    root = etree.fromstring(
        '<comprobanteRetencion id="comprobante" version="2.0.0">'
        f"{ATS_DETAILS}</comprobanteRetencion>"
    )
    root.insert(0, _tax_information(ISSUER, decoded, access_key))
    schema = etree.XMLSchema(etree.parse(str(SCHEMAS / "ComprobanteRetencion_V2.0.0.xsd")))
    schema.assertValid(root)
    related_party = root.find("infoCompRetencion/parteRel")
    assert related_party is not None
    related_party.text = "INVALID"
    assert not schema.validate(root)
    related_party.text = "SI"
    material, _fingerprint = identity
    key, certificate, _chain = load_key_and_certificates(material.pkcs12, material.password)
    assert isinstance(key, RSAPrivateKey) and certificate is not None
    signed = SriProfileSigner(START).sign(
        root, key=key, cert=[certificate], reference_uri="#comprobante", id_attribute="id"
    )
    schema.assertValid(signed)
    verify_signature(etree.tostring(signed), certificate)
