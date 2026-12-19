from invoicing.application.admission.admission_writes import create
from invoicing.application.signing.custody_records import (
    EXPIRES,
    SERIAL,
    WAIT_SECONDS,
    number,
    text_field,
)
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateOperation, StateStore

EXPIRY_NOTICE = 30 * 86400
EXPIRING = "CertificateExpiring"
OVERDUE = "SigningOverdue"


def deadline(
    environment: FiscalEnvironment, metric: str, instant: int, identifier: str
) -> StateKey:
    return StateKey(f"CUSTODY#{environment}#WATCH#{metric}", f"{instant:012d}#{identifier}")


def request_deadline(environment: FiscalEnvironment, created: int, identifier: str) -> StateKey:
    return deadline(environment, OVERDUE, created + WAIT_SECONDS, identifier)


def rotation(
    environment: FiscalEnvironment, profile: StateItem, pending: StateItem, version: str
) -> tuple[StateOperation, ...]:
    notice = create(
        deadline(environment, EXPIRING, number(pending, EXPIRES) - EXPIRY_NOTICE, version),
        {"version": version},
    )
    if EXPIRES not in profile.attributes:
        return (notice,)
    previous = deadline(
        environment, EXPIRING, number(profile, EXPIRES) - EXPIRY_NOTICE, text_field(profile, SERIAL)
    )
    return StateDelete(previous), notice


def monitor(
    store: StateStore, environment: FiscalEnvironment, now: int, observer: TransitionObserver
) -> None:
    def inspect(metric: str) -> None:
        key = deadline(environment, metric, now, "~")
        if store.query_strong(StateRange(key.partition_key, "0", key.sort_key), limit=1).items:
            observer.increment(metric)

    inspect(EXPIRING)
    inspect(OVERDUE)
    observer.increment("CustodyMonitorSucceeded")
