from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey


def suspension_key(issuer_id: str) -> StateKey:
    return StateKey(f"EMAIL_SUSPENSION#{issuer_id}", "STATE")


def reputation_partition(environment: FiscalEnvironment, issuer_id: str) -> str:
    return f"REPUTATION#{environment}#{issuer_id}"
