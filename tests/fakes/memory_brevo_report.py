from invoicing.ports.services.brevo_event_report import ReportEntry


class MemoryBrevoReport:
    def __init__(self) -> None:
        self.records: dict[str, tuple[ReportEntry, ...]] = {}
        self.calls: list[str] = []

    def read(self, message_id: str) -> tuple[ReportEntry, ...]:
        self.calls.append(message_id)
        return self.records[message_id]
