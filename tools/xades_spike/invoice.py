from datetime import datetime
from pathlib import Path

from lxml import etree

from invoicing.adapters.signing.document_xml_profile import DocumentXmlProfile
from invoicing.domain.access_key import AccessKey

CERTIFICATION = "1"
DOCUMENT_ID = "comprobante"
DS = "{http://www.w3.org/2000/09/xmldsig#}"


def parse_xml(xml_bytes: bytes) -> etree._Element:
    root = etree.fromstring(xml_bytes, etree.XMLParser(resolve_entities=False, no_network=True))
    if root.getroottree().docinfo.doctype:
        raise ValueError("DOCTYPE is not allowed")
    return root


def certification_key(xml_bytes: bytes) -> str:
    root = parse_xml(xml_bytes)
    profile = DocumentXmlProfile.identify(root)
    if root.get("id") != DOCUMENT_ID:
        raise ValueError("Expected a fiscal document with id comprobante")
    tax_information = root.find("infoTributaria")
    if tax_information is None or tax_information.findtext("ambiente") != CERTIFICATION:
        raise ValueError("Only certification invoices are allowed")
    access_key = tax_information.findtext("claveAcceso", "")
    expected_key = AccessKey(
        issue_date=datetime.strptime(
            root.findtext(f"{profile.information}/fechaEmision", ""), "%d/%m/%Y"
        ).date(),
        document_type=tax_information.findtext("codDoc", ""),
        issuer_tax_id=tax_information.findtext("ruc", ""),
        fiscal_environment=CERTIFICATION,
        establishment=tax_information.findtext("estab", ""),
        emission_point=tax_information.findtext("ptoEmi", ""),
        sequential=tax_information.findtext("secuencial", ""),
        numeric_code=access_key[39:47],
        emission_type=tax_information.findtext("tipoEmision", ""),
    ).encode()
    if access_key != expected_key:
        raise ValueError("The access key does not match the invoice")
    return access_key


def validate_schema(xml_bytes: bytes, schema_path: Path) -> None:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    schema = etree.XMLSchema(etree.parse(str(schema_path), parser))
    schema.assertValid(parse_xml(xml_bytes))
