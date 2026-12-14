from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from functools import partial

from lxml import etree

from invoicing.adapters.signing.debit_note_elements import debit_note_elements
from invoicing.adapters.signing.invoice_elements import invoice_elements
from invoicing.adapters.signing.remission_guide_elements import remission_guide_elements
from invoicing.adapters.signing.withholding_elements import withholding_elements
from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import amount
from invoicing.ports.services.invoice_issuer import InvoiceIssuer


@dataclass(frozen=True, slots=True)
class DocumentXmlProfile:
    root: str
    version: str
    information: str
    total: str | None
    schema: str
    title: str
    body: Callable[[InvoiceIssuer, AccessKey, dict[str, JsonValue]], tuple[etree._Element, ...]]
    recipient_name: str = "razonSocialComprador"
    sum_path: str | None = None
    total_label: str = "Total"
    recipient_path: str | None = None
    amount_field: str | None = None
    issue_date_field: str | None = "fechaEmision"

    def issue_date(self, root: etree._Element) -> str:
        if self.issue_date_field:
            return root.findtext(f"{self.information}/{self.issue_date_field}", "")
        return AccessKey.decode(
            root.findtext("infoTributaria/claveAcceso", "")
        ).issue_date.strftime("%d/%m/%Y")

    def total_text(self, root: etree._Element) -> str:
        if self.total:
            return root.findtext(f"{self.information}/{self.total}") or ""
        if not self.sum_path:
            return ""
        entries = root.findall(self.sum_path)
        if not entries:
            raise ValueError("Missing amounts for document total")
        total = sum((amount(entry.text) for entry in entries), Decimal(0))
        return f"{total:.2f}"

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
        partial(invoice_elements, family=DocumentFamily.INVOICE),
    ),
    DocumentFamily.PURCHASE_SETTLEMENT: DocumentXmlProfile(
        "liquidacionCompra",
        "1.1.0",
        "infoLiquidacionCompra",
        "importeTotal",
        "LiquidacionCompra_V1.1.0.xsd",
        "Liquidación de compra electrónica",
        partial(invoice_elements, family=DocumentFamily.PURCHASE_SETTLEMENT),
        recipient_name="razonSocialProveedor",
    ),
    DocumentFamily.CREDIT_NOTE: DocumentXmlProfile(
        "notaCredito",
        "1.1.0",
        "infoNotaCredito",
        "valorModificacion",
        "NotaCredito_V1.1.0.xsd",
        "Nota de crédito electrónica",
        partial(invoice_elements, family=DocumentFamily.CREDIT_NOTE),
    ),
    DocumentFamily.DEBIT_NOTE: DocumentXmlProfile(
        "notaDebito",
        "1.0.0",
        "infoNotaDebito",
        "valorTotal",
        "NotaDebito_V1.0.0.xsd",
        "Nota de débito electrónica",
        debit_note_elements,
    ),
    DocumentFamily.REMISSION_GUIDE: DocumentXmlProfile(
        "guiaRemision",
        "1.1.0",
        "infoGuiaRemision",
        None,
        "GuiaRemision_V1.1.0.xsd",
        "Guía de remisión electrónica",
        remission_guide_elements,
        recipient_name="razonSocialDestinatario",
        recipient_path="destinatarios/destinatario",
        total_label="Inicio del traslado",
        amount_field="fechaIniTransporte",
        issue_date_field=None,
    ),
    DocumentFamily.WITHHOLDING: DocumentXmlProfile(
        "comprobanteRetencion",
        "2.0.0",
        "infoCompRetencion",
        None,
        "ComprobanteRetencion_V2.0.0.xsd",
        "Comprobante de retención electrónico",
        withholding_elements,
        recipient_name="razonSocialSujetoRetenido",
        total_label="Total retenido",
        sum_path="docsSustento/docSustento/retenciones/retencion/valorRetenido",
    ),
}
