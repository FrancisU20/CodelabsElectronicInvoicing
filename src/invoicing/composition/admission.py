from invoicing.application.admission.admission_activator import AdmissionActivator
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_records import admission_state_key
from invoicing.application.admission.admission_state import AdmissionState
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime = Runtime()
    match event:
        case {"admissionKey": str(key)} if key:
            activator = AdmissionActivator(
                AdmissionState(runtime.store, runtime.observer),
                AdmissionJournal(runtime.objects()),
                runtime.faults,
            )
            return {"activated": activator.activate(admission_state_key(key), runtime.environment)}
        case _:
            raise ValueError("Expected an admission reference")
