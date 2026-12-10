from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.ports.state.state_key import StateKey

INITIAL_REVISION = 1


def business_key(scope: AdmissionScope, external_id: str) -> StateKey:
    return StateKey(f"ISSUER#{scope.issuer_id}#{scope.environment}", f"EXT#{external_id}")


def admission_state_key(admission_key: str) -> StateKey:
    return StateKey(f"ADMISSION#{admission_key}", "STATE")


def document_header_key(document_id: str) -> StateKey:
    return StateKey(f"DOC#{document_id}", "HEADER")
