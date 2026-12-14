from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class InvoiceTemplateFields:
    customer_name: str
    invoice_number: str
    issue_date: str
    total: str
    document_title: str
    total_label: str

    def substitutions(self) -> dict[str, str]:
        return {
            "customer_name": self.customer_name,
            "invoice_number": self.invoice_number,
            "issue_date": self.issue_date,
            "total": self.total,
            "total_label": self.total_label,
            "document_title": self.document_title,
        }
