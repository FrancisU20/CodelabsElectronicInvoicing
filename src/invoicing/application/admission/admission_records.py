from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.ports.state.state_key import StateKey

BATCH_PREFIX = "BATCH#"
DOCUMENT_PREFIX = "DOC#"
INITIAL_REVISION = 1
ADMISSION_PREFIX = "ADMISSION#"
ADMISSION_SORT_KEY = "STATE"


def business_key(target: AdmissionTarget, external_id: str) -> StateKey:
    return StateKey(f"ISSUER#{target.issuer_id}#{target.environment}", f"EXT#{external_id}")


def batch_header_key(batch_id: str) -> StateKey:
    return StateKey(f"{BATCH_PREFIX}{batch_id}", "HEADER")


def admission_state_key(admission_key: str) -> StateKey:
    return StateKey(f"{ADMISSION_PREFIX}{admission_key}", ADMISSION_SORT_KEY)


def admission_key_from_state(key: StateKey) -> str | None:
    if key.sort_key != ADMISSION_SORT_KEY or not key.partition_key.startswith(ADMISSION_PREFIX):
        return None
    return key.partition_key.removeprefix(ADMISSION_PREFIX) or None


def document_header_key(document_id: str) -> StateKey:
    return StateKey(f"{DOCUMENT_PREFIX}{document_id}", "HEADER")


def batch_reference_key(target: AdmissionTarget, external_id: str) -> StateKey:
    return StateKey(f"ISSUER#{target.issuer_id}#{target.environment}", f"BATCHREF#{external_id}")
