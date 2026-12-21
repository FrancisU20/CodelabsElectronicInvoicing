from dataclasses import dataclass
from re import fullmatch
from typing import Self

from invoicing.application.restore.pilot_binding import PilotBinding
from invoicing.domain.invoice.delivery_recipient import DELIVERY_EMAIL, delivery_recipient

PUBLISHER_PATTERN = (
    r"arn:aws:iam::[0-9]{12}:role/aws-reserved/sso[.]amazonaws[.]com/"
    r"(?:[a-z0-9-]+/)?AWSReservedSSO_InvoicingTemplatePublisherProd_[0-9a-f]{16}"
)


@dataclass(frozen=True, slots=True)
class ProductionPilot:
    issuer: str
    tenant: str
    sender: str
    publisher_role: str
    writer: PilotBinding

    def __post_init__(self) -> None:
        if not all(
            fullmatch(r"[A-Za-z0-9_-]{1,80}", identifier)
            for identifier in (self.issuer, self.tenant)
        ):
            raise ValueError("Invalid pilot issuer or tenant")
        if not fullmatch(PUBLISHER_PATTERN, self.publisher_role):
            raise ValueError("Invalid production publisher role")
        if not delivery_recipient({DELIVERY_EMAIL: self.sender}):
            raise ValueError("Invalid pilot sender")

    @classmethod
    def read(cls, value: object) -> Self | None:
        if value is None:
            return None
        match value:
            case {
                "issuer": str(issuer),
                "tenant": str(tenant),
                "sender": str(sender),
                "publisherRoleArn": str(role),
                "workerGeneration": int(generation),
                "tableIdentity": str(identity),
                "writerRun": str(run),
                **additional,
            } if not additional:
                return cls(issuer, tenant, sender, role, PilotBinding(identity, run, generation))
            case _:
                raise ValueError("Invalid production pilot settings")
