import pytest

from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.fiscal_generation import ACTIVATION_GENERATION, generation_can_process
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore


@pytest.mark.arch("§1.1 P-06")
@pytest.mark.parametrize(
    ("generation", "allowed"), [(7, False), (8, True), (9, False), (None, False)]
)
def test_production_processing_requires_the_active_generation(
    generation: int | None, allowed: bool
) -> None:
    store = MemoryStateStore()
    target = AdmissionTarget("issuer-synthetic", FiscalEnvironment.PRODUCTION)
    profile = StateKey(f"ISSUER#{target.issuer_id}", f"PROFILE#{target.environment}")
    store.transact((StatePut(StateItem(profile, {ACTIVATION_GENERATION: 8})),))
    document = StateItem(document_header_key("synthetic"), {ACTIVATION_GENERATION: generation})

    assert generation_can_process(store, target, document) is allowed
