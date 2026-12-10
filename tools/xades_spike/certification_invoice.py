from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from secrets import randbelow

from lxml import etree
from lxml.builder import E

from invoicing.domain.access_key import AccessKey
from tools.xades_spike.invoice import CERTIFICATION, DOCUMENT_ID

INVOICE_TYPE = "01"
NORMAL_EMISSION = "1"
SERVICE_PRICE = Decimal("1.00")
NO_DISCOUNT = "0.00"
FINAL_CONSUMER_TYPE = "07"
FINAL_CONSUMER_ID = "9999999999999"
UNBANKED_PAYMENT = "01"
VAT_TAX_CODE = "2"
DEFAULT_VAT = 15
DEFAULT_SERIES_PART = "001"
VAT_CODES = {0: "0", DEFAULT_VAT: "4"}
RIMPE_LEGENDS = {
    "entrepreneur": "CONTRIBUYENTE RÉGIMEN RIMPE",
    "popular": "CONTRIBUYENTE NEGOCIO POPULAR - RÉGIMEN RIMPE",
}
MAX_SEQUENTIAL = 999_999_999
NUMERIC_CODE_RANGE = 100_000_000


@dataclass(frozen=True, slots=True)
class CertificationInvoice:
    ruc: str
    business_name: str
    address: str
    establishment: str = DEFAULT_SERIES_PART
    emission_point: str = DEFAULT_SERIES_PART
    rimpe: str | None = None
    accounting_required: bool = False
    vat: int = DEFAULT_VAT

    def to_xml(self, issue_date: date) -> bytes:
        access_key = AccessKey(
            issue_date=issue_date,
            document_type=INVOICE_TYPE,
            issuer_tax_id=self.ruc,
            fiscal_environment=CERTIFICATION,
            establishment=self.establishment,
            emission_point=self.emission_point,
            sequential=f"{randbelow(MAX_SEQUENTIAL) + 1:09d}",
            numeric_code=f"{randbelow(NUMERIC_CODE_RANGE):08d}",
            emission_type=NORMAL_EMISSION,
        )
        vat_amount = SERVICE_PRICE * self.vat / 100
        invoice = E.factura(
            self._tax_information(access_key),
            self._invoice_information(issue_date, vat_amount),
            E.detalles(self._service_item(vat_amount)),
            id=DOCUMENT_ID,
            version="2.1.0",
        )
        return etree.tostring(invoice, encoding="UTF-8", xml_declaration=True)

    def _tax_information(self, access_key: AccessKey) -> etree._Element:
        information = E.infoTributaria(
            E.ambiente(access_key.fiscal_environment),
            E.tipoEmision(access_key.emission_type),
            E.razonSocial(self.business_name),
            E.ruc(access_key.issuer_tax_id),
            E.claveAcceso(access_key.encode()),
            E.codDoc(access_key.document_type),
            E.estab(access_key.establishment),
            E.ptoEmi(access_key.emission_point),
            E.secuencial(access_key.sequential),
            E.dirMatriz(self.address),
        )
        if self.rimpe is not None:
            information.append(E.contribuyenteRimpe(RIMPE_LEGENDS[self.rimpe]))
        return information

    def _invoice_information(self, issue_date: date, vat_amount: Decimal) -> etree._Element:
        total = f"{SERVICE_PRICE + vat_amount:.2f}"
        return E.infoFactura(
            E.fechaEmision(issue_date.strftime("%d/%m/%Y")),
            E.dirEstablecimiento(self.address),
            E.obligadoContabilidad("SI" if self.accounting_required else "NO"),
            E.tipoIdentificacionComprador(FINAL_CONSUMER_TYPE),
            E.razonSocialComprador("CONSUMIDOR FINAL"),
            E.identificacionComprador(FINAL_CONSUMER_ID),
            E.totalSinImpuestos(str(SERVICE_PRICE)),
            E.totalDescuento(NO_DISCOUNT),
            E.totalConImpuestos(
                E.totalImpuesto(
                    *self._vat_codes(),
                    E.baseImponible(str(SERVICE_PRICE)),
                    E.valor(f"{vat_amount:.2f}"),
                )
            ),
            E.importeTotal(total),
            E.moneda("DOLAR"),
            E.pagos(E.pago(E.formaPago(UNBANKED_PAYMENT), E.total(total))),
        )

    def _service_item(self, vat_amount: Decimal) -> etree._Element:
        return E.detalle(
            E.codigoPrincipal("TEST"),
            E.descripcion("SERVICIO DE PRUEBA"),
            E.cantidad("1.00"),
            E.precioUnitario(str(SERVICE_PRICE)),
            E.descuento(NO_DISCOUNT),
            E.precioTotalSinImpuesto(str(SERVICE_PRICE)),
            E.impuestos(
                E.impuesto(
                    *self._vat_codes(),
                    E.tarifa(str(self.vat)),
                    E.baseImponible(str(SERVICE_PRICE)),
                    E.valor(f"{vat_amount:.2f}"),
                )
            ),
        )

    def _vat_codes(self) -> tuple[etree._Element, etree._Element]:
        return E.codigo(VAT_TAX_CODE), E.codigoPorcentaje(VAT_CODES[self.vat])
