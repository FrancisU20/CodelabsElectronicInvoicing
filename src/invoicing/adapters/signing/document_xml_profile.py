from dataclasses import dataclass

from lxml import etree

from invoicing.domain.document_family import DocumentFamily


@dataclass(frozen=True, slots=True)
class DocumentXmlProfile:
    root: str
    version: str
    information: str
    total: str
    schema: str
    title: str

    @classmethod
    def identify(cls, root: etree._Element) -> "DocumentXmlProfile":
        family = DocumentFamily(root.findtext("infoTributaria/codDoc", ""))
        profile = XML_PROFILES[family]
        if root.tag != profile.root or root.get("version") != profile.version:
            raise ValueError("XML family and schema version do not match")
        return profile


XML_PROFILES = {
    DocumentFamily.INVOICE: DocumentXmlProfile(
        "factura",
        "2.1.0",
        "infoFactura",
        "importeTotal",
        "factura_V2.1.0.xsd",
        "Factura electrónica",
    ),
    DocumentFamily.CREDIT_NOTE: DocumentXmlProfile(
        "notaCredito",
        "1.1.0",
        "infoNotaCredito",
        "valorModificacion",
        "NotaCredito_V1.1.0.xsd",
        "Nota de crédito electrónica",
    ),
}
