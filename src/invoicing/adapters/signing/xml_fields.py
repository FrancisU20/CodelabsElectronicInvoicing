from lxml import etree
from lxml.builder import E

from invoicing.domain.hashing.canonical_json import JsonValue


def xml_fields(record: dict[str, JsonValue], fields: tuple[str, ...]) -> tuple[etree._Element, ...]:
    return tuple(E(field, xml_text(record[field])) for field in fields if field in record)


def xml_text(value: JsonValue) -> str:
    if not isinstance(value, str):
        raise ValueError("Expected an XML string")
    return value
