from concurrent.futures import ThreadPoolExecutor
from functools import partial
from threading import Barrier

from invoicing.application.admission.admission_records import batch_reference_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_capacity import OPEN_BATCHES, PENDING_ROWS, capacity_key
from invoicing.application.admission.batch_envelope import BATCH_MAX_ROWS
from tests.acceptance.multi_issuer_load import (
    RECOVERY_GROUPS,
    SCOPES,
    START_TIMEOUT,
    batch_body,
    checkout,
)
from tests.acceptance.soap_issuer_load import compete
from tests.fakes.batch_operations import post_batch
from tests.fakes.batch_rig import BatchRig

OFFERED = (8000, 1000, 900, 100)
MAX_BATCHES = 5
MAX_ROWS = MAX_BATCHES * BATCH_MAX_ROWS
type Offer = tuple[AdmissionScope, int, int]


def submit(rig: BatchRig, start: Barrier, offer: Offer) -> tuple[AdmissionScope, int]:
    scope, index, size = offer
    reference, body = batch_body(index, size)
    service = rig.service()
    start.wait(timeout=START_TIMEOUT)
    receipt = post_batch(service, reference, body, scope=scope)
    owner = rig.store.get_strong(batch_reference_key(scope.target, reference))
    if receipt.status_code == 429:
        assert scope == SCOPES[0] and int(receipt.headers["Retry-After"]) > 0
        assert owner is None
        return scope, 0
    assert receipt.status_code == 202 and owner
    return scope, size


def verify_capacity(rig: BatchRig, scope: AdmissionScope, accepted: int) -> None:
    ledger = rig.store.get_strong(capacity_key(scope.target))
    assert ledger and ledger.attributes[PENDING_ROWS] == accepted
    assert ledger.attributes[OPEN_BATCHES] == (accepted + BATCH_MAX_ROWS - 1) // BATCH_MAX_ROWS


def unequal_burst() -> None:
    rig = BatchRig()
    rig.store.bulk_groups = RECOVERY_GROUPS
    offered = dict(zip(SCOPES, OFFERED, strict=True))
    tuple(map(partial(rig.enable_capacity, rows=MAX_ROWS, batches=MAX_BATCHES), SCOPES))
    jobs = tuple(
        (scope, offset // BATCH_MAX_ROWS, min(rows - offset, BATCH_MAX_ROWS))
        for scope, rows in offered.items()
        for offset in range(0, rows, BATCH_MAX_ROWS)
    )
    start = Barrier(len(jobs) + len(SCOPES))

    def cashier(scope: AdmissionScope) -> int:
        start.wait(timeout=START_TIMEOUT)
        return len(checkout(rig, scope))

    with ThreadPoolExecutor(start.parties) as workers:
        cash = tuple(workers.submit(cashier, scope) for scope in SCOPES)
        outcomes = tuple(workers.map(lambda job: submit(rig, start, job), jobs))
    admitted = {
        scope: sum(rows for issuer, rows in outcomes if issuer == scope) for scope in SCOPES
    }
    assert admitted == {scope: min(rows, MAX_ROWS) for scope, rows in offered.items()}
    tuple(map(partial(verify_capacity, rig), SCOPES, admitted.values()))
    rejected = sum(rows == 0 for issuer, rows in outcomes)
    completed = sum(job.result() for job in cash)
    print(f"admitted={tuple(admitted.values())} rejected_429={rejected} cash={completed}")
    compete({scope.issuer_id: rows for scope, rows in offered.items()}, rotate=False, paced=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Load checks require assertions")
    unequal_burst()
