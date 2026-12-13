from dataclasses import dataclass

from lxml import etree


@dataclass(frozen=True, slots=True)
class AuthorizationEntry:
    element: etree._Element
    status: str
    number: str | None
    timestamp: str | None
