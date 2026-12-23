from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class InvoiceTemplateFields:
    customer_name: str
    invoice_number: str
    issue_date: str
    total: str
    document_title: str
    total_label: str
    amount_text: str
    authorization_label: str
    authorization_message: str

    def substitutions(self) -> dict[str, str]:
        return {
            "customer_name": self.customer_name,
            "invoice_number": self.invoice_number,
            "issue_date": self.issue_date,
            "total": self.total,
            "amount_text": self.amount_text,
            "total_label": self.total_label,
            "document_title": self.document_title,
            "authorization_label": self.authorization_label,
            "authorization_message": self.authorization_message,
        }
