from dataclasses import dataclass

from invoicing.ports.services.rimpe_profile import RimpeProfile


@dataclass(frozen=True, slots=True)
class InvoiceIssuer:
    ruc: str
    business_name: str
    head_office: str
    provider_ruc: str
    accounting_required: bool
    rimpe: RimpeProfile
