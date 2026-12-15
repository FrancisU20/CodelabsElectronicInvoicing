import json
from unittest.mock import Mock

from invoicing.application.admission.admission_records import document_header_key
from invoicing.ports.services.sri_reception import SriReception
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import SigningTestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector


def reception_sequence(
    rig: SigningTestRig, *outcomes: SriReception, faults: MemoryFaultInjector | None = None
) -> Mock:
    receiver = Mock()
    receiver.receive.side_effect = list(outcomes)
    rig.series.dispatch = rig.series.make_dispatch(receiver, faults)
    rig.use_worker(MemoryFaultInjector())
    return receiver


def attempt_id(rig: SigningTestRig, document: str) -> str:
    current = rig.series.attributes(document_header_key(document))["currentAttemptId"]
    assert isinstance(current, str)
    return current


def attempt_evidence(
    rig: SigningTestRig, document: str, attempt: str, suffix: str
) -> dict[str, object]:
    prefix = f"attempts/{SCOPE.environment}/{SCOPE.issuer_id}/{rig.access_key(document)}"
    stored = rig.series.objects.get(f"{prefix}/{attempt}.{suffix}.json")
    assert stored is not None
    parsed: dict[str, object] = json.loads(stored.content)
    return parsed
