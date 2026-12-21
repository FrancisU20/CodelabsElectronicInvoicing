from lxml import etree

SUPPORT_NAMES = {"01": "Factura", "03": "Liquidación de compra"}
TAX_NAMES = {"1": "Renta", "2": "IVA", "6": "ISD"}


def retention_row(entry: etree._Element) -> list[str]:
    tax = entry.findtext("codigo", "")
    return [
        TAX_NAMES.get(tax, tax),
        entry.findtext("codigoRetencion", ""),
        entry.findtext("baseImponible", ""),
        entry.findtext("porcentajeRetener", ""),
        entry.findtext("valorRetenido", ""),
    ]


def goods_rows(destination: etree._Element) -> list[list[str]]:
    return [
        [
            line.findtext("codigoInterno") or line.findtext("codigoAdicional") or "",
            line.findtext("descripcion", ""),
            line.findtext("cantidad", ""),
        ]
        for line in destination.findall("detalles/detalle")
    ]


def reason_rows(root: etree._Element) -> list[list[str]]:
    return [
        [reason.findtext("razon", ""), reason.findtext("valor", "")]
        for reason in root.findall("motivos/motivo")
    ]
