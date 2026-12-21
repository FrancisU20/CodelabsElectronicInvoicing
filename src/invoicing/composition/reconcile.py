from collections.abc import Callable
from datetime import datetime, timedelta
from functools import cache

from aws_lambda_powertools import Logger
from aws_lambda_powertools.metrics import MetricUnit

from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.admission.admission_reconciler import AdmissionReconciler
from invoicing.application.admission.admission_records import admission_key_from_state
from invoicing.application.admission.admission_state import ADMISSION_TIMEOUT, AdmissionState
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.pending_admission import PendingAdmission
from invoicing.application.batches.batch_lifecycle import BatchLifecycle
from invoicing.application.delivery.brevo_credit_ledger import BREVO_CREDITS
from invoicing.application.delivery.suppression_barrier_reconciler import (
    SuppressionBarrierReconciler,
)
from invoicing.application.delivery.suppression_replay import SuppressionReplay
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.dispatch.rejection_monitor import RejectionMonitor
from invoicing.application.document_actions.action_admission import ActionAdmission
from invoicing.application.due_index import DUE_TIME, epoch_ms
from invoicing.application.due_reconciler import DueReconciler
from invoicing.application.reconcile_failure import isolate_record
from invoicing.application.reconciliation_round import POSITION_DEFERRED, ReconciliationRound
from invoicing.application.reconciliation_window import (
    CheckpointReader,
    ReconciliationWindow,
    group_checkpoints,
)
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.composition.mail import email_control, recipient_cipher
from invoicing.composition.outbox import outbox
from invoicing.composition.production_pilot import PILOT_ISSUER
from invoicing.composition.reconcile_cursor import ReconcileCursor
from invoicing.composition.reconcile_group import FANOUT_SETTING, ReconcileGroup
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.services.control_unavailable import ControlUnavailable
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.state.state_key import StateKey

LOGGER = Logger(service="invoicing")
RECONCILE_GROUP_BUDGET = timedelta(seconds=40)
PENDING_ALERT = timedelta(minutes=5)
COMMITTED_ALERT = timedelta(minutes=2)


@cache
def _runtime() -> tuple[Runtime, DueReconciler]:
    runtime = Runtime()
    objects = runtime.objects()
    suppressions = SuppressionStore(runtime.store, recipient_cipher(runtime))
    replay = SuppressionReplay(runtime.environment, objects, suppressions)
    barriers = SuppressionBarrierReconciler(
        runtime.store, objects, replay, clock=runtime.clock, observer=runtime.observer
    )
    admissions = AdmissionReconciler(
        runtime.store, objects, runtime.clock, runtime.faults, observer=runtime.observer
    )
    return runtime, DueReconciler(
        runtime.store,
        admissions,
        outbox(runtime),
        runtime.clock,
        observer=runtime.observer,
        suppressions=barriers.reconcile,
        document_actions=ActionAdmission(
            runtime.store, objects, runtime.clock, runtime.faults, observer=runtime.observer
        ),
        batches=BatchLifecycle(runtime.store, objects, runtime.clock),
        rejections=RejectionMonitor(runtime.store, runtime.observer),
    )


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, reconciler = _runtime()
    if isinstance(event, dict) and "shard" in event:
        page = ReconcileCursor.from_event(event)
        _visitor(runtime, reconciler)(page.shard, page.monitor, None)
        return {}
    worker = ReconciliationRound(
        int(runtime.settings[FANOUT_SETTING]), runtime.clock, runtime.environment, runtime.observer
    )
    if event == {"scheduled": True}:
        _sample_control(runtime)
        _schedule(runtime, worker.fanout)
        return {}
    _group(runtime, reconciler, worker, ReconcileGroup.from_event(event))
    return {}


def _group(
    runtime: Runtime, reconciler: DueReconciler, worker: ReconciliationRound, event: ReconcileGroup
) -> None:
    deadline = runtime.clock.now() + RECONCILE_GROUP_BUDGET

    isolated = (
        runtime.settings.get("DEPLOYMENT_ENVIRONMENT") == DEV_CELCER
        or PILOT_ISSUER in runtime.settings
    )
    checkpoints = (
        group_checkpoints(runtime.store, runtime.clock, runtime.environment, runtime.observer)
        if isolated
        else None
    )
    execute = _visitor(runtime, reconciler, checkpoints)
    bulk_worker = _visitor(runtime, reconciler, checkpoints, bulk=True) if isolated else None
    visited, deferred, failed, pages = worker.run(event.group, deadline, execute, bulk=bulk_worker)
    if deferred:
        runtime.observer.publish(POSITION_DEFERRED, deferred, MetricUnit.Count)
    LOGGER.info(
        "reconcile_group",
        extra={
            "group": event.group,
            "visited": visited,
            "deferred": deferred,
            "failed": failed,
            "pages": pages,
        },
    )


def _visitor(
    runtime: Runtime,
    reconciler: DueReconciler,
    checkpoints: CheckpointReader | None = None,
    *,
    bulk: bool = False,
) -> Callable[[int, bool, datetime | None], int]:
    def visit(keys: tuple[StateKey, ...]) -> None:
        reconciler.reconcile_page(runtime.environment, keys)

    def watch(keys: tuple[StateKey, ...]) -> None:
        _watch_admissions(runtime, keys)

    def execute(shard: int, monitor: bool, deadline: datetime | None) -> int:
        window = ReconciliationWindow(
            runtime.store,
            runtime.clock,
            runtime.environment,
            shard,
            runtime.observer,
            bulk=bulk,
            checkpoints=checkpoints,
        )
        if monitor:
            return window.run(watch, lookahead=ADMISSION_TIMEOUT, deadline=deadline)
        return window.run(visit, deadline=deadline)

    return execute


def _schedule(runtime: Runtime, fanout: int) -> None:
    client = runtime.session.client("lambda")

    def schedule(group: int) -> None:
        client.invoke(
            FunctionName=runtime.settings["AWS_LAMBDA_FUNCTION_NAME"],
            InvocationType="Event",
            Payload=canonical_json_bytes(ReconcileGroup(group).event()),
        )

    tuple(map(schedule, range(fanout)))


def _sample_control(runtime: Runtime) -> None:
    if runtime.settings["DEPLOYMENT_ENVIRONMENT"] == DEV_CELCER:
        return
    try:
        active = email_control(runtime).read_email_control().mode == EmailControlMode.OPEN
    except ControlUnavailable:
        active = False
    runtime.observer.publish("EmailControlClosed", float(not active), MetricUnit.Count)
    row = runtime.store.get_strong(BREVO_CREDITS)
    if row is not None:
        remaining = row.attributes.get("remaining")
        capacity = int(runtime.settings["BREVO_CREDIT_CAPACITY"])
        if type(remaining) is int and capacity > 0:
            runtime.observer.publish(
                "BrevoCreditPercent", 100 * remaining / capacity, MetricUnit.Percent
            )


def _watch_admissions(runtime: Runtime, keys: tuple[StateKey, ...]) -> None:
    def visit(key: StateKey) -> None:
        isolate_record(key, runtime.observer, lambda: _watch_record(runtime, key))

    tuple(map(visit, keys))


def _watch_record(runtime: Runtime, key: StateKey) -> None:
    now = runtime.clock.now()
    admission = admission_key_from_state(key)
    if admission is not None:
        state = AdmissionState(runtime.store, runtime.observer).pending(
            admission, runtime.environment
        )
        if state is not None and state.due_at is not None:
            _watch_admission(runtime, state, state.due_at)
        return
    row = runtime.store.get_strong(key)
    due = None if row is None else row.attributes.get(DUE_TIME)
    if (
        row is not None
        and row.key.sort_key.startswith("INTENT#")
        and type(due) is int
        and due < epoch_ms(now)
    ):
        runtime.observer.increment("ExpiredIntent")


def _watch_admission(runtime: Runtime, state: PendingAdmission, deadline: int) -> None:
    now = runtime.clock.now()
    if epoch_ms(now + ADMISSION_TIMEOUT - PENDING_ALERT) > deadline:
        runtime.observer.increment("AdmissionPendingOverdue")
    decision = AdmissionJournal(runtime.objects()).decision(state.target, state.admission_key)
    if (
        decision is not None
        and decision.outcome == DecisionOutcome.COMMITTED
        and decision.decided_at is not None
        and now - decision.decided_at > COMMITTED_ALERT
    ):
        runtime.observer.increment("CommittedAdmissionOverdue")
        runtime.session.client("lambda").invoke(
            FunctionName=runtime.settings["ADMISSION_ACTIVATOR_ARN"],
            InvocationType="Event",
            Payload=canonical_json_bytes({"admissionKey": state.admission_key}),
        )
