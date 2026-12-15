from hashlib import sha256
from logging import getLogger

from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.state.state_key import StateKey

FAILURE_METRIC = "ReconcileRecordFailure"
LOGGER = getLogger(__name__)


def report_failure(
    event: str, key: StateKey, error: Exception, observer: TransitionObserver | None
) -> None:
    digest = sha256(f"{key.partition_key}\0{key.sort_key}".encode()).hexdigest()[:12]
    LOGGER.error(event, extra={"keyHash": digest, "error_type": type(error).__name__})
    if observer is not None:
        observer.increment(FAILURE_METRIC)
