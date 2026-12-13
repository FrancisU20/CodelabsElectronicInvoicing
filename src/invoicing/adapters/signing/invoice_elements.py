from decimal import Decimal

from lxml import etree
from lxml.builder import E

from invoicing.domain.access_key import AccessKey
from invoicing.domain.invoice.invoice_body import InvoiceBody
from invoicing.domain.invoice.invoice_line import InvoiceLine
from invoicing.domain.invoice.invoice_payment import InvoicePayment
from invoicing.domain.invoice.invoice_tax import InvoiceTax
from invoicing.ports.services.invoice_issuer import InvoiceIssuer


def invoice_info(body: InvoiceBody, identity: AccessKey, issuer: InvoiceIssuer) -> etree._Element:
    return E.infoFactura(
        E.fechaEmision(identity.issue_date.strftime("%d/%m/%Y")),
        E.obligadoContabilidad("SI" if issuer.accounting_required else "NO"),
        E.tipoIdentificacionComprador(body.buyer_kind),
        E.razonSocialComprador(body.buyer_name),
        E.identificacionComprador(body.buyer_id),
        E.totalSinImpuestos(format(body.subtotal, ".2f")),
        E.totalDescuento(format(body.discount, ".2f")),
        E.totalConImpuestos(
            *(
                E.totalImpuesto(
                    E.codigo(code),
                    E.codigoPorcentaje(percentage),
                    E.baseImponible(format(base, ".2f")),
                    E.valor(format(tax, ".2f")),
                )
                for (code, percentage), (base, tax) in body.taxes.items()
            )
        ),
        E.importeTotal(format(body.total, ".2f")),
        E.moneda("DOLAR"),
        *([E.placa(body.vehicle_plate)] if body.vehicle_plate is not None else []),
        E.pagos(*map(_payment, body.payments)),
    )


def invoice_line(line: InvoiceLine) -> etree._Element:
    return E.detalle(
        E.codigoPrincipal(line.code),
        *([E.codigoAuxiliar(line.auxiliary_code)] if line.auxiliary_code is not None else []),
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
