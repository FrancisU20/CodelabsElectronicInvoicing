from typing import Protocol

from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable


class BrevoBalance(Protocol):
    def read(self) -> int | BrevoBalanceUnavailable: ...
