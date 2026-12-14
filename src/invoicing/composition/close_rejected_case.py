from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.close_rejected_case import CloseRejectedCase
from invoicing.composition.runtime import Runtime
from invoicing.domain.dispatch.correction_class import CorrectionClass
from invoicing.domain.hashing.canonical_json import JsonValue


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    match event:
        case {
            "issuerId": str(issuer),
            "documentId": str(identifier),
            "cause": str(cause),
            "evidenceRef": str(evidence),
            "operatorRef": str(operator),
        } if issuer and identifier:
            runtime = Runtime()
            target = AdmissionTarget(issuer, runtime.environment)
            closed = CloseRejectedCase(runtime.store, runtime.clock).execute(
                target, identifier, CorrectionClass(cause), evidence, operator=operator
            )
            return {"closed": closed}
        case _:
            raise ValueError("Invalid administrative closure")
