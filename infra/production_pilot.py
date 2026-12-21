from dataclasses import dataclass, field
from re import fullmatch
from typing import Self

from invoicing.adapters.recovery.pilot_route import restored_destination
from invoicing.application.restore.pilot_binding import PilotBinding
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.switch_package import APPROVED_ISSUER, APPROVED_SERIES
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
    restored_stream_arn: str | None = None
    invoice_series: str | None = None
    destination: PilotDestination | None = field(init=False, default=None)

    def __post_init__(self) -> None:
        if not all(
            fullmatch(r"[A-Za-z0-9_-]{1,80}", identifier)
            for identifier in (self.issuer, self.tenant)
        ):
            raise ValueError("Invalid pilot issuer or tenant")
        if self.invoice_series is not None and (
            self.invoice_series != APPROVED_SERIES
            or self.issuer != APPROVED_ISSUER
            or self.tenant != self.issuer
        ):
            raise ValueError("Unexpected pilot invoice series")
        if not fullmatch(PUBLISHER_PATTERN, self.publisher_role):
            raise ValueError("Invalid production publisher role")
        if not delivery_recipient({DELIVERY_EMAIL: self.sender}):
            raise ValueError("Invalid pilot sender")
        if self.restored_stream_arn is not None:
            destination = restored_destination(self.restored_stream_arn, self.writer)
            object.__setattr__(self, "destination", destination)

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
            }:
                writer = PilotBinding(identity, run, generation)
                options = {
                    key: value for key, value in additional.items() if isinstance(value, str)
                }
                if options.keys() != additional.keys() or options.keys() - {
                    "restoredStreamArn",
                    "invoiceSeries",
                }:
                    raise ValueError("Invalid production pilot destination")
                return cls(
                    issuer,
                    tenant,
                    sender,
                    role,
                    writer,
                    options.get("restoredStreamArn"),
                    options.get("invoiceSeries"),
                )
            case _:
                raise ValueError("Invalid production pilot settings")
