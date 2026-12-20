import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from datetime import timedelta
from hashlib import sha256
from itertools import product, repeat
from statistics import quantiles
from threading import Barrier, Event
from time import perf_counter

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_envelope import BATCH_MAX_ROWS
from invoicing.application.batch_counters import counts
from invoicing.application.batches.batch_importer import CHECKPOINT_MARGIN_MS, BatchImporter
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.composition.api import _invoice_fields
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.hashing.canonical_json import PayloadValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.invoice_handler import InvoiceHandler
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from tests.acceptance.bulk_ladder import MINIMUM_SAMPLES
from tests.acceptance.soap_issuer_load import compete
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.batch_rig import BatchRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue

SCOPES = tuple(
    replace(
        SCOPE,
        issuer_id=f"issuer-{index}",
        client_id=f"client-{index}",
        issuer_ruc=f"9999999999{index:03d}",
    )
    for index in range(1, 5)
)
RECOVERY_GROUPS = BulkRecoveryGroups(
    tuple(sha256(scope.issuer_id.encode()).hexdigest() for scope in SCOPES)
)
LOAD_STEPS = (1, 5)
ADMISSION_REPETITIONS = 6
IMPORT_WORKERS = 2
MILLISECONDS = 1000
START_TIMEOUT = 60


def invoice(sequence: int, *, checkout: bool = False) -> dict[str, PayloadValue]:
    point = "002" if checkout else "001"
    return {
        **json.loads(BODY),
        "ptoEmi": point,
        "externalId": f"{point}-{sequence}",
        "secuencial": f"{sequence:09d}",
    }


@dataclass(frozen=True)
class BatchSample:
    scope: AdmissionScope
    offset: int
    identifier: str
    started: float
    finished: float
    size: int = BATCH_MAX_ROWS

    def verify(self, rig: BatchRig) -> tuple[str, ...]:
        header = rig.store.get_strong(batch_header_key(self.identifier))
        assert header and header.attributes["importedThrough"] == self.size
        assert counts(rig.store, self.identifier) == {FiscalStatus.ACCEPTED: self.size}
        handler = InvoiceHandler(rig.service(), _invoice_fields)
        first = row_document_id(self.identifier, 1)
        assert handler.get(self.scope, first).status_code == 200
        foreign = next(scope for scope in SCOPES if scope != self.scope)
        wrong_issuer = replace(self.scope, issuer_id=foreign.issuer_id)
        assert handler.get(wrong_issuer, first).status_code == 404
        wrong_client = replace(self.scope, client_id=foreign.client_id)
        assert handler.get(wrong_client, first).status_code == 404
        return tuple(self.verify_row(rig, position) for position in range(1, self.size + 1))

    def verify_row(self, rig: BatchRig, position: int) -> str:
        identifier = row_document_id(self.identifier, position)
        document = rig.store.get_strong(document_header_key(identifier))
        assert document
        fields = document.attributes
        assert fields["issuerId"] == self.scope.issuer_id
        assert fields["clientId"] == self.scope.client_id
        assert fields["batchId"] == self.identifier and fields["batchPosition"] == position
        assert fields["sequential"] == self.offset + position
        assert fields["externalId"] == f"001-{self.offset + position}"
        assert fields["fiscalStatus"] == FiscalStatus.ACCEPTED
        return identifier


def batch_body(index: int, size: int) -> tuple[str, str]:
    reference = f"batch-{index}"
    offset = index * BATCH_MAX_ROWS
    rows = [invoice(offset + position) for position in range(1, size + 1)]
    return reference, json.dumps({"batchExternalId": reference, "documentType": "01", "rows": rows})


def admit(
    rig: BatchRig, start: Barrier, job: tuple[int, AdmissionScope], *, size: int = BATCH_MAX_ROWS
) -> BatchSample:
    index, scope = job
    offset = index * BATCH_MAX_ROWS
    reference, body = batch_body(index, size)
    service = rig.service()
    start.wait(timeout=START_TIMEOUT)
    before = perf_counter()
    accepted = post_batch(service, reference, body, scope=scope)
    finished = perf_counter()
    assert accepted.status_code == 202, accepted.status_code
    identifier = json.loads(accepted.body)["id"]
    replay = post_batch(service, reference, body, scope=scope)
    assert replay.status_code == 202 and replay.headers["Idempotent-Replay"] == "true"
    assert json.loads(replay.body)["id"] == identifier
    return BatchSample(scope, offset, identifier, before, finished, size)


def checkout(
    rig: BatchRig, scope: AdmissionScope, offset: int = 0
) -> tuple[tuple[float, float], ...]:
    handler = InvoiceHandler(rig.service(), _invoice_fields)

    def issue(sequence: int) -> tuple[float, float]:
        body = json.dumps(invoice(sequence, checkout=True))
        before = perf_counter()
        accepted = handler.post(scope, f"checkout-{sequence}", body)
        finished = perf_counter()
        assert accepted.status_code == 202, accepted.status_code
        document = rig.store.get_strong(document_header_key(json.loads(accepted.body)["id"]))
        assert document and document.attributes["issuerId"] == scope.issuer_id
        assert document.attributes["sequential"] == sequence
        return before, finished

    return tuple(map(issue, range(offset + 1, offset + MINIMUM_SAMPLES + 1)))


def percentile(samples: tuple[tuple[float, float], ...]) -> float:
    assert len(samples) >= MINIMUM_SAMPLES
    durations = [(finish - start) * MILLISECONDS for start, finish in samples]
    return quantiles(durations, n=100, method="inclusive")[94]


def build_publisher(rig: BatchRig) -> OutboxPublisher:
    return OutboxPublisher(
        rig.store,
        MemoryQueue(),
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
        import_queue=MemoryQueue(),
        bulk_queue=MemoryQueue(),
    )


def import_all(rig: BatchRig, batches: tuple[BatchSample, ...], importing: Event) -> float:
    publisher = build_publisher(rig)
    importer = BatchImporter(
        BatchSource(rig.store, rig.objects), publisher, rig.clock, MemoryFaultInjector()
    )

    def budget() -> int:
        if not importing.is_set():
            importing.set()
        return CHECKPOINT_MARGIN_MS + 1

    def process(sample: BatchSample) -> float:
        (stored,) = import_intents(rig, sample.identifier)
        scope = sample.scope
        intent = OutboxIntent.read(stored, scope.environment)
        assert intent and publisher.publish_pending(intent.key, scope.environment)
        materializer = BatchMaterializer(rig.service(), scope)
        outcome = importer.process(intent, scope.target, budget, materializer.effects)
        finished = perf_counter()
        assert outcome == OutboxEffectOutcome.APPLIED
        return finished

    with ThreadPoolExecutor(IMPORT_WORKERS) as workers:
        return max(workers.map(process, batches))


def under_import(rig: BatchRig, batches: tuple[BatchSample, ...]) -> dict[AdmissionScope, float]:
    importing = Event()

    def cashier(scope: AdmissionScope) -> tuple[float, float]:
        assert importing.wait(START_TIMEOUT)
        times = checkout(rig, scope, MINIMUM_SAMPLES)
        return times[-1][1], percentile(times)

    with ThreadPoolExecutor(len(SCOPES)) as workers:
        samples = {scope: workers.submit(cashier, scope) for scope in SCOPES}
        before = perf_counter()
        finished = import_all(rig, batches, importing)
    assert all(sample.result()[0] <= finished for sample in samples.values())
    print(f"import_s={finished - before:.3f}")
    return {scope: sample.result()[1] for scope, sample in samples.items()}


def concurrent_samples(
    batches: tuple[BatchSample, ...], samples: tuple[tuple[float, float], ...]
) -> tuple[tuple[float, float], ...]:
    return tuple(
        (start, finish)
        for start, finish in samples
        if any(start < batch.finished and finish > batch.started for batch in batches)
    )


def report(
    scope: AdmissionScope,
    batches: tuple[BatchSample, ...],
    samples: tuple[tuple[float, float], ...],
    import_p95: float,
) -> str:
    times = [
        (sample.finished - sample.started) * MILLISECONDS
        for sample in batches
        if sample.scope == scope
    ]
    overlaps = concurrent_samples(batches, samples)
    admission_p95 = f"{percentile(overlaps):.2f}" if len(overlaps) >= MINIMUM_SAMPLES else "n/a"
    return (
        f"{scope.issuer_id} rows={len(times) * BATCH_MAX_ROWS} batch_max_ms={max(times):.2f} "
        f"burst_p95_ms={percentile(samples):.2f} overlapped={len(overlaps)} "
        f"admission_p95_ms={admission_p95} import_p95_ms={import_p95:.2f}"
    )


def burst(
    rig: BatchRig, batch_count: int
) -> tuple[tuple[BatchSample, ...], dict[AdmissionScope, tuple[tuple[float, float], ...]]]:
    def enable(scope: AdmissionScope) -> None:
        rig.enable_capacity(scope, rows=BATCH_MAX_ROWS * max(LOAD_STEPS), batches=max(LOAD_STEPS))

    rig.store.bulk_groups = RECOVERY_GROUPS
    tuple(map(enable, SCOPES))
    jobs = tuple(product(range(batch_count), SCOPES))
    start = Barrier(len(jobs) + len(SCOPES))

    def cashier(scope: AdmissionScope) -> tuple[tuple[float, float], ...]:
        start.wait(timeout=START_TIMEOUT)
        return checkout(rig, scope)

    with ThreadPoolExecutor(start.parties) as workers:
        cash = {scope: workers.submit(cashier, scope) for scope in SCOPES}
        batches = tuple(workers.map(lambda job: admit(rig, start, job), jobs))
    assert len({sample.identifier for sample in batches}) == len(jobs)
    return batches, {scope: sample.result() for scope, sample in cash.items()}


def repeated_admission(batch_count: int) -> None:
    samples: dict[AdmissionScope, list[tuple[float, float]]] = {scope: [] for scope in SCOPES}

    def collect(count: int) -> None:
        batches, cash = burst(BatchRig(), count)

        def record(scope: AdmissionScope) -> None:
            samples[scope].extend(concurrent_samples(batches, cash[scope]))

        tuple(map(record, SCOPES))

    tuple(map(collect, repeat(batch_count, ADMISSION_REPETITIONS)))

    def summarize(scope: AdmissionScope) -> None:
        measured = tuple(samples[scope])
        latency = f"{percentile(measured):.2f}" if len(measured) >= MINIMUM_SAMPLES else "n/a"
        print(f"{scope.issuer_id} pooled_overlap={len(measured)} pooled_p95_ms={latency}")

    tuple(map(summarize, SCOPES))


def run(batch_count: int) -> None:
    rig = BatchRig()
    batches, cash = burst(rig, batch_count)
    during_import = under_import(rig, batches)
    documents = {identifier for sample in batches for identifier in sample.verify(rig)}
    assert len(documents) == len(batches) * BATCH_MAX_ROWS
    print(f"rows={len(documents)} replays={len(batches)}")

    print("\n".join(report(scope, batches, cash[scope], during_import[scope]) for scope in SCOPES))
    repeated_admission(batch_count)
    rows = {scope.issuer_id: batch_count * BATCH_MAX_ROWS for scope in SCOPES}
    compete(rows, rotate=False)
    compete(rows, rotate=False, paced=True)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Load checks require assertions")
    tuple(map(run, LOAD_STEPS))
