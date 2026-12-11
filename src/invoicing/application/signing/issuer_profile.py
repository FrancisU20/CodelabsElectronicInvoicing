from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.ports.services.invoice_issuer import InvoiceIssuer
from invoicing.ports.services.rimpe_profile import RimpeProfile
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore


def load_issuer_profile(store: StateStore, target: AdmissionTarget) -> StateItem | None:
    return store.get_strong(StateKey(f"ISSUER#{target.issuer_id}", f"PROFILE#{target.environment}"))


def read_invoice_issuer(profile: StateItem | None) -> InvoiceIssuer:
    fields = profile.attributes if profile is not None else {}
    match fields:
        case {
            "ruc": str(ruc),
            "businessName": str(name),
            "headOffice": str(address),
            "providerRuc": str(provider),
            "accountingRequired": bool(accounting),
            "rimpeProfile": str(rimpe),
        } if rimpe in RimpeProfile:
            return InvoiceIssuer(ruc, name, address, provider, accounting, RimpeProfile(rimpe))
        case _:
            raise SigningError(SigningErrorCode.INVALID_INVOICE)
