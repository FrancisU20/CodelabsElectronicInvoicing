from datetime import datetime
from typing import Protocol

from invoicing.domain.states.delivery_status import DeliveryStatus

type ReportEntry = tuple[str, DeliveryStatus, datetime]


class BrevoEventReport(Protocol):
    def read(self, message_id: str) -> tuple[ReportEntry, ...]: ...
