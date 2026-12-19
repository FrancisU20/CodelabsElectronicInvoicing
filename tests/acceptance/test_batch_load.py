from dataclasses import replace
from datetime import timedelta
from functools import partial
from json import dumps, loads
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_records import batch_header_key, document_header_key
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_BYTES, MANIFEST_MAX_ROWS
from invoicing.application.authorization.authorization_settings import AUTHORIZE_OPERATION
from invoicing.application.batch_counters import counts
from invoicing.application.batches.batch_importer import (
    AFTER_CHECKPOINT,
    CHECKPOINT_MARGIN_MS,
    BatchImporter,
)
from invoicing.application.batches.batch_materializer import BatchMaterializer
from invoicing.application.batches.batch_source import BatchSource
from invoicing.application.dispatch.dispatch_settings import RECEIVE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.composition.import_halt import HALT_SETTING, ImportHalt, restart_run
from invoicing.domain.batch_row import row_document_id
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.injected_fault import InjectedFault
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.batch_operations import import_intents, post_batch
from tests.fakes.contended_rows import advance_feed, contended_rows
from tests.fakes.import_rig import ImportRig
from tests.fakes.manifest_rig import ManifestRig
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.fakes.memory_queue import MemoryQueue
from tests.integration.batch_load import LoadRun, manifest
from tests.integration.load_metrics import LoadMetrics

RUN = "abcdef01" * 2
pytestmark = pytest.mark.arch("§7.1 §7.2 §17 P-15")


def test_load_generator_spreads_unique_sequences_over_multiple_series() -> None:
    content = manifest(
        LoadRun("load", ("001", "002", "003", "004"), 1042, "10/12/2026"), MANIFEST_MAX_ROWS
    )
    assert len(content) <= MANIFEST_MAX_BYTES
    rows = [loads(line) for line in content.splitlines()]
    assert len(rows) == len({row["externalId"] for row in rows}) == 10_000
    assert {(row["estab"], int(row["secuencial"])) for row in rows} == {
        (series, sequence)
        for series in ("001", "002", "003", "004")
        for sequence in range(1042, 3542)
    }


def _check_position(rig: ManifestRig, batch: str, through: int) -> None:
    header = rig.store.get_strong(batch_header_key(batch))
    assert header and header.attributes["importedThrough"] == through
    assert counts(rig.store, batch) == {"ACCEPTED": through}

    def check(position: int) -> None:
        row = rig.store.get_strong(document_header_key(row_document_id(batch, position)))
        assert (
            row
            and row.attributes["batchId"] == batch
            and row.attributes["batchPosition"] == position
        )

    tuple(map(check, range(1, through + 1)))


def test_load_resumes_halfway_with_exact_counters_and_row_links() -> None:
    size = 200
    rig = ManifestRig(
        manifest(LoadRun(RUN, ("001", "002", "003", "004"), 1042, "10/12/2026"), size)
    )
    batch = loads(
        post_batch(rig.service(), body=dumps({**loads(rig.body), "batchExternalId": RUN})).body
    )["id"]
    (stored,) = import_intents(rig, batch)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent
    publisher = _publisher(rig)
    assert publisher.publish_pending(intent.key, SCOPE.environment)
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    fault = ImportHalt(rig.store, rig.objects, RUN, size // 2)
    worker = BatchImporter(fault, publisher, rig.clock, fault)
    with pytest.raises(InjectedFault):
        worker.process(intent, SCOPE.target, lambda: fault.remaining(lambda: 180_000), effects)
    _check_position(rig, batch, size // 2)
    _resume(rig, publisher, intent)
    _check_position(rig, batch, size)


def _publisher(rig: ManifestRig) -> OutboxPublisher:
    return OutboxPublisher(
        rig.store,
        MemoryQueue(),
        rig.clock,
        OutboxTiming(timedelta(seconds=5), timedelta(minutes=1)),
        observer=rig.observer,
        import_queue=MemoryQueue(),
        bulk_queue=MemoryQueue(),
    )


def _resume(rig: ManifestRig, publisher: OutboxPublisher, intent: OutboxIntent) -> None:
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    rig.clock.advance(timedelta(minutes=1))
    assert publisher.reconcile(intent.key, SCOPE.environment)
    restarted = BatchImporter(
        BatchSource(rig.store, rig.objects), publisher, rig.clock, MemoryFaultInjector()
    )
    assert (
        restarted.process(intent, SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.APPLIED
    )
    assert (
        restarted.process(intent, SCOPE.target, lambda: 180_000, effects)
        == OutboxEffectOutcome.ALREADY_DONE
    )


def test_load_measurement_enforces_every_second_and_reports_budget_delta() -> None:
    samples = [[2, 2, 1, 2, 2, 1]] * 200
    metrics = LoadMetrics(
        run="load",
        cold_starts=1,
        restarted_at=100,
        sts_seconds=[600] * 200,
        ssm_seconds=[40] * 200,
        soap_seconds={RECEIVE_OPERATION: samples, AUTHORIZE_OPERATION: samples},
        importer_offsets=[0, 0],
        registered_bulk=[1] * 200,
        catalog_pins=1,
        origin_puts=2804,
        retained=True,
        put_price_per_thousand=0.01,
    )
    timings = [900.0] * 20
    with pytest.raises(AssertionError, match="Signer sources"):
        replace(metrics, sts_seconds=[]).measure(200, timings)
    with pytest.raises(AssertionError, match="Signer sources"):
        replace(metrics, ssm_seconds=[]).measure(200, timings)
    measured = metrics.measure(200, timings)
    assert (
        measured["extraPuts"] == 0
        and measured["actualPutUsdPerThousand"] == measured["budgetPutUsdPerThousand"]
    )
    assert replace(metrics, importer_offsets=[0, 5000]).measure(200, timings) == measured
    assert measured["manifestRereads"] == 1
    with pytest.raises(AssertionError):
        replace(metrics, ssm_seconds=[1] * 199 + [41]).measure(200, timings)
    with pytest.raises(AssertionError):
        metrics.measure(200, [1000.0] * 20)
    with pytest.raises(AssertionError):
        replace(
            metrics,
            soap_seconds={
                **metrics.soap_seconds,
                RECEIVE_OPERATION: [*samples[:-1], [2, 2, 1, 2, 2, 2]],
            },
        ).measure(200, timings)


def test_import_stops_when_read_consumes_checkpoint_margin() -> None:
    rig = ImportRig()
    assert rig.publisher.publish_pending(rig.intent().key, SCOPE.environment)
    ticks = iter((2, 1, -1, -2))
    assert (
        rig.worker.process(
            rig.intent(), SCOPE.target, lambda: CHECKPOINT_MARGIN_MS + next(ticks), rig.effects
        )
        == OutboxEffectOutcome.RETRY
    )
    assert not rig.positions and rig.position() == 0


@pytest.mark.parametrize(
    ("deployment", "fiscal", "configured", "expected"),
    [
        ("dev", FiscalEnvironment.CERTIFICATION, True, RUN),
        ("dev", FiscalEnvironment.CERTIFICATION, False, None),
        ("dev", FiscalEnvironment.PRODUCTION, True, None),
        ("production", FiscalEnvironment.CERTIFICATION, True, None),
        ("evidence", FiscalEnvironment.CERTIFICATION, True, None),
    ],
)
def test_import_halt_requires_a_selected_dev_certification_run(
    deployment: str, fiscal: FiscalEnvironment, configured: bool, expected: str | None
) -> None:
    settings = {"DEPLOYMENT_ENVIRONMENT": deployment}
    if configured:
        settings[HALT_SETTING] = f"{RUN}:5000"
    assert restart_run(settings, fiscal) == expected


def test_import_halt_ignores_another_batch_with_matching_rows() -> None:
    rig = ManifestRig(manifest(LoadRun(RUN, ("001", "002"), 1042, "10/12/2026"), 2))
    batch = loads(post_batch(rig.service(), body=rig.body).body)["id"]
    (stored,) = import_intents(rig, batch)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    assert intent
    publisher = _publisher(rig)
    assert publisher.publish_pending(intent.key, SCOPE.environment)
    source = ImportHalt(rig.store, rig.objects, RUN, 1)
    worker = BatchImporter(source, publisher, rig.clock, source)
    effects = BatchMaterializer(rig.service(), SCOPE).effects
    assert (
        worker.process(intent, SCOPE.target, lambda: source.remaining(lambda: 180_000), effects)
        == OutboxEffectOutcome.APPLIED
    )
    _check_position(rig, batch, 2)


def test_load_halt_cuts_only_after_the_contended_row_commits() -> None:
    rig = ManifestRig(manifest(LoadRun(RUN, ("001", "002", "003", "004"), 1042, "10/12/2026"), 200))
    body = dumps({**loads(rig.body), "batchExternalId": RUN})
    batch = loads(post_batch(rig.service(), body=body).body)["id"]
    (stored,) = import_intents(rig, batch)
    intent = OutboxIntent.read(stored, SCOPE.environment)
    publisher = _publisher(rig)
    assert intent and publisher.publish_pending(intent.key, SCOPE.environment)
    fault = ImportHalt(rig.store, rig.objects, RUN, 100)
    worker = BatchImporter(fault, publisher, rig.clock, fault)
    effects = contended_rows(rig, 100, 3, partial(advance_feed, rig))

    def process() -> OutboxEffectOutcome:
        return worker.process(
            intent, SCOPE.target, lambda: fault.remaining(lambda: 180_000), effects
        )

    with patch("invoicing.composition.import_halt.LOGGER.info") as logged:
        assert process() == OutboxEffectOutcome.RETRY
        _check_position(rig, batch, 99)
        assert all(entry.args[0] != "checkpoint_cut" for entry in logged.call_args_list)
        with pytest.raises(InjectedFault) as failure:
            process()
        assert failure.value.args == (AFTER_CHECKPOINT,)
        _check_position(rig, batch, 100)
        assert logged.call_args.args[0] == "checkpoint_cut"
