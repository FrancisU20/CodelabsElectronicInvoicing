from dataclasses import dataclass
from json import dumps
from re import fullmatch
from typing import Self

from invoicing.domain.invoice.delivery_recipient import DELIVERY_EMAIL, delivery_recipient

DEV_SES_PROFILE = "DEV_SES_PROFILE"
DEV_SES_CONFIGURATION_SET = "DEV_SES_CONFIGURATION_SET"


@dataclass(frozen=True, slots=True)
class DevSesSettings:
    sender: str
    allowlist: dict[str, frozenset[str]]

    @classmethod
    def read(cls, value: object) -> Self | None:
        if value is None:
            return None
        if not isinstance(value, dict) or set(value) != {"sender", "allowlist"}:
            raise ValueError("Invalid dev SES profile")
        allowlist = value["allowlist"]
        if not isinstance(allowlist, dict) or not allowlist:
            raise ValueError("Dev SES requires an issuer allowlist")
        return cls(
            _address(value["sender"]),
            {_issuer(issuer): _recipients(recipients) for issuer, recipients in allowlist.items()},
        )

    def single_issuer(self) -> str:
        if len(self.allowlist) != 1 or len(self.recipients()) != 1:
            raise ValueError("Celcer delivery requires one issuer and one recipient")
        return next(iter(self.allowlist))

    def to_json(self) -> str:
        allowlist = {issuer: sorted(addresses) for issuer, addresses in self.allowlist.items()}
        return dumps({"sender": self.sender, "allowlist": allowlist}, sort_keys=True)

    def recipients(self) -> list[str]:
        return sorted({address for addresses in self.allowlist.values() for address in addresses})


def _issuer(value: object) -> str:
    if not isinstance(value, str) or not fullmatch(r"[a-zA-Z0-9_-]+", value):
        raise ValueError("Invalid dev SES issuer")
    return value


def _address(value: object) -> str:
    if not isinstance(value, str) or not value.isascii():
        raise ValueError("Invalid dev SES address")
    address = delivery_recipient({DELIVERY_EMAIL: value})
    if address is None:
        raise ValueError("Invalid dev SES address")
    return address


def _recipients(value: object) -> frozenset[str]:
    if not isinstance(value, list) or not value:
        raise ValueError("Dev SES requires at least one recipient per issuer")
    return frozenset(_address(address) for address in value)
