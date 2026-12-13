from invoicing.ports.services.brevo_balance_unavailable import BrevoBalanceUnavailable


class MemoryBrevoBalance:
    def __init__(self, credits: int | BrevoBalanceUnavailable | None) -> None:
        self._credits = credits

    def read(self) -> int | BrevoBalanceUnavailable:
        return self._credits if self._credits is not None else BrevoBalanceUnavailable.SKIPPED
