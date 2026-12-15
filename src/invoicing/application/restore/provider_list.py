from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime

from invoicing.application.delivery.email_provider import EmailProvider


@dataclass(frozen=True)
class ProviderList:
    provider: EmailProvider
    since: datetime
    complete: bool
    blocked: Iterable[tuple[str, datetime]]
