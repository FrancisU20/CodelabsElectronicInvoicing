from collections.abc import Callable
from hashlib import sha256
from logging import getLogger

from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_key import StateKey

FAILURE_METRIC = "ReconcileRecordFailure"
SWEEP_FAILURE = "AdmissionSweepFailure"
LOGGER = getLogger(__name__)


def isolate_record(
    key: StateKey | str, observer: TransitionObserver | None, operation: Callable[[], bool | None]
) -> bool:
    try:
        return bool(operation())
    except InjectedFault:
        raise
    except Exception as error:
        event = "admission_sweep_failure" if isinstance(key, str) else "reconcile_record_failure"
        report_failure(event, key, error, observer)
        return False


def report_failure(
    event: str, key: StateKey | str, error: Exception, observer: TransitionObserver | None
) -> None:
    if isinstance(key, str):
        identity, field, metric = key, "pathHash", SWEEP_FAILURE
    else:
        identity = f"{key.partition_key}\0{key.sort_key}"
        field, metric = "keyHash", FAILURE_METRIC
    digest = sha256(identity.encode()).hexdigest()[:12]
    LOGGER.error(event, extra={field: digest, "error_type": type(error).__name__})
    if observer is not None:
        observer.increment(metric)
