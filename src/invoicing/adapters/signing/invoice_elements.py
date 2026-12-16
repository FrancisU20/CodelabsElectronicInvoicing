from decimal import Decimal
from functools import partial

from lxml import etree
from lxml.builder import E

from invoicing.domain.access_key import AccessKey
from invoicing.domain.document_family import DocumentFamily
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.invoice.invoice_amount import optional_text
from invoicing.domain.invoice.invoice_body import InvoiceBody
from invoicing.domain.invoice.invoice_line import InvoiceLine
from invoicing.domain.invoice.invoice_payment import InvoicePayment
from invoicing.domain.invoice.invoice_tax import InvoiceTax
from invoicing.ports.services.invoice_issuer import InvoiceIssuer


def invoice_elements(
    issuer: InvoiceIssuer, key: AccessKey, payload: dict[str, JsonValue], *, family: DocumentFamily
) -> tuple[etree._Element, ...]:
    invoice = InvoiceBody.read(payload, family)
    information = (
        invoice_info(invoice, key, issuer, payload)
        if family is not DocumentFamily.CREDIT_NOTE
        else credit_note_info(invoice, key, issuer, payload)
    )
    return information, E.detalles(*map(partial(invoice_line, family=family), invoice.lines))


def invoice_info(
    body: InvoiceBody, identity: AccessKey, issuer: InvoiceIssuer, payload: dict[str, JsonValue]
) -> etree._Element:
    settlement = identity.document_type == DocumentFamily.PURCHASE_SETTLEMENT
    party = "Proveedor" if settlement else "Comprador"
    address = optional_text(payload.get("direccionProveedor"), 300) if settlement else None
    return E(
        "infoLiquidacionCompra" if settlement else "infoFactura",
        E.fechaEmision(identity.issue_date.strftime("%d/%m/%Y")),
        E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
        E(f"tipoIdentificacion{party}", body.buyer_kind),
        E(f"razonSocial{party}", body.buyer_name),
        E(f"identificacion{party}", body.buyer_id),
        *([E.direccionProveedor(address)] if address else []),
        E.totalSinImpuestos(format(body.subtotal, ".2f")),
        E.totalDescuento(format(body.discount, ".2f")),
        _total_taxes(body),
        E.importeTotal(format(body.total, ".2f")),
        E.moneda("DOLAR"),
        *([E.placa(body.vehicle_plate)] if body.vehicle_plate is not None else []),
        E.pagos(*map(_payment, body.payments)),
    )


def credit_note_info(
    body: InvoiceBody, identity: AccessKey, issuer: InvoiceIssuer, payload: dict[str, JsonValue]
) -> etree._Element:
    number = optional_text(payload.get("numDocModificado"), 17)
    date = optional_text(payload.get("fechaEmisionDocSustento"), 10)
    reason = optional_text(payload.get("motivo"), 300)
    if number is None or date is None or reason is None:
        raise ValueError("Credit note requires a resolved invoice reference and reason")
    return E.infoNotaCredito(
        E.fechaEmision(identity.issue_date.strftime("%d/%m/%Y")),
        E.tipoIdentificacionComprador(body.buyer_kind),
        E.razonSocialComprador(body.buyer_name),
        E.identificacionComprador(body.buyer_id),
        E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
        E.codDocModificado(DocumentFamily.INVOICE),
        E.numDocModificado(number),
        E.fechaEmisionDocSustento(date),
        E.totalSinImpuestos(format(body.subtotal, ".2f")),
        E.valorModificacion(format(body.total, ".2f")),
        E.moneda("DOLAR"),
        _total_taxes(body),
        E.motivo(reason),
    )


def _total_taxes(body: InvoiceBody) -> etree._Element:
    return E.totalConImpuestos(
        *(
            E.totalImpuesto(
                E.codigo(code),
                E.codigoPorcentaje(percentage),
                E.baseImponible(format(base, ".2f")),
                E.valor(format(tax, ".2f")),
            )
            for (code, percentage), (base, tax) in body.taxes.items()
        )
    )


def invoice_line(
    line: InvoiceLine, *, family: DocumentFamily = DocumentFamily.INVOICE
) -> etree._Element:
    primary, auxiliary = (
        ("codigoPrincipal", "codigoAuxiliar")
        if family is not DocumentFamily.CREDIT_NOTE
        else ("codigoInterno", "codigoAdicional")
    )
    return E.detalle(
        E(primary, line.code),
        *([E(auxiliary, line.auxiliary_code)] if line.auxiliary_code is not None else []),
        E.descripcion(line.description),
        E.cantidad(format(line.quantity, "f")),
        E.precioUnitario(format(line.price, "f")),
        E.descuento(format(line.discount, ".2f")),
        E.precioTotalSinImpuesto(format(line.base, ".2f")),
        E.impuestos(*(_line_tax(tax, line.base) for tax in line.taxes)),
    )


def _line_tax(tax: InvoiceTax, base: Decimal) -> etree._Element:
    return E.impuesto(
        E.codigo(tax.code),
        E.codigoPorcentaje(tax.percentage_code),
        E.tarifa(format(tax.rate, "f")),
        E.baseImponible(format(base, ".2f")),
        E.valor(format(tax.total(base), ".2f")),
    )


def _payment(payment: InvoicePayment) -> etree._Element:
    return E.pago(E.formaPago(payment.method), E.total(format(payment.total, ".2f")))
