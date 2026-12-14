from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.issuer_profile import load_issuer_profile
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_store import StateStore

ACTIVATION_GENERATION = "activationGeneration"
STALE_GENERATION_WORK = "StaleGenerationWork"


def generation_can_process(store: StateStore, target: AdmissionTarget, document: StateItem) -> bool:
    if target.environment is FiscalEnvironment.CERTIFICATION:
        return True
    generation = document.attributes.get(ACTIVATION_GENERATION)
    if type(generation) is not int or generation < 1:
        return False
    profile = load_issuer_profile(store, target)
    if profile is None:
        return False
    active = profile.attributes.get(ACTIVATION_GENERATION)
    return type(active) is int and generation == active
