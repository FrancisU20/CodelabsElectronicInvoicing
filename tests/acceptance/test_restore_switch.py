from dataclasses import replace
from json import loads
from unittest.mock import Mock, patch

import pytest

from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.pilot_binding import CONTROL, PilotBinding
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import PILOT_GENERATION, SwitchPackage
from invoicing.application.restore.switch_plan import SwitchPlan
from invoicing.ports.services.email_control_mode import EmailControlMode
from invoicing.ports.services.ingress_mode import IngressMode
from invoicing.ports.state.bulk_recovery_groups import BulkRecoveryGroups
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_restore_ingress import IngressRig
from tests.acceptance.test_restore_orchestrator import APPROVAL, RUN
from tests.acceptance.test_restore_reopen import restore as restore
from tests.acceptance.test_restore_table import SNAPSHOT, SOURCE
from tests.fakes.switch_inventory import MemorySwitchReader

pytestmark = pytest.mark.arch("§7.4 §17 P-02 P-12")
SWITCH = RestoreStep.SWITCH
DESTINATION = RUN.table_name(SOURCE)
API = ("api", DESTINATION, 8)
SWEEPER = ("admission-sweeper", DESTINATION, 8)
PUBLISHER = ("outbox-publisher", DESTINATION, 8)
DESTINATION_STREAM = ("destination-stream", PUBLISHER)
PILOT_DESTINATION = PilotDestination(DESTINATION, DESTINATION_STREAM[0])
SOURCE_STREAM = ("source-stream", PUBLISHER)
TARGET = SwitchInventory(
    routes=(API, SWEEPER, PUBLISHER),
    streams=(DESTINATION_STREAM,),
    ingress_generation=RUN.generation + 1,
    ingress_mode=IngressMode.S3_THEN_TABLE,
    previous_writers=0,
    unpublished_events=0,
    admissions_paused=True,
    sweep_paused=True,
)


PACKAGE = SwitchPackage(
    "c" * 64, frozenset({"api", "admission-sweeper", "outbox-publisher"}), frozenset()
)


def _verify_topology(
    package: SwitchPackage, source: str, inventory: SwitchInventory, generation_key: str
) -> None:
    assert generation_key == "SYNTHETIC_GENERATION"
    assert source == SOURCE and inventory == TARGET
    table = inventory.require_target(RUN.generation + 1)
    stream = package.require_routes(inventory)
    assert package == PACKAGE and table == DESTINATION and stream == DESTINATION_STREAM[0]


PLAN = SwitchPlan(PACKAGE, TARGET, "SYNTHETIC_GENERATION", _verify_topology)


def test_switch_requires_catch_up_and_immutable_approval(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    reader = MemorySwitchReader(TARGET)
    with pytest.raises(ValueError, match="prerequisites"):
        rig.worker().switch(rig.cut.recovery, PLAN, reader, approval_digest=APPROVAL)
    rig.worker().reopen(mail)
    with pytest.raises(ValueError, match="manual"):
        rig.worker().switch(rig.cut.recovery, PLAN, reader, approval_digest="")
    assert reader.reads == 0
    assert rig.worker().switch(rig.cut.recovery, PLAN, reader, approval_digest=APPROVAL) == len(
        TARGET.routes
    )
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(rig.cut.recovery, PLAN, reader, approval_digest="b" * 64)
    assert reader.reads == 1


def test_interrupted_switch_rechecks_routes_before_recording_completion(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    read_routes = MemorySwitchReader(replace(TARGET, routes=(API,)))

    with pytest.raises(ValueError, match="Unsafe"):
        rig.worker().switch(rig.cut.recovery, PLAN, read_routes, approval_digest=APPROVAL)
    approval = rig.worker().evidence.read("switch/approval")
    assert approval and TARGET.digest().encode() in approval
    assert rig.objects.get(RUN.prefix + "switch/started.json")
    assert not rig.objects.get(RUN.prefix + "switch/completed.json")
    changed = replace(TARGET, streams=(("other", PUBLISHER),))
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(
            rig.cut.recovery,
            replace(PLAN, expected=changed),
            lambda: changed,
            approval_digest=APPROVAL,
        )
    read_routes.inventory = replace(TARGET, routes=(SWEEPER, API, PUBLISHER))
    assert rig.worker().switch(
        rig.cut.recovery, PLAN, read_routes, approval_digest=APPROVAL
    ) == len(TARGET.routes)
    assert rig.objects.get(RUN.prefix + "switch/completed.json")


@pytest.mark.parametrize(
    "observed",
    [
        replace(TARGET, routes=(API, API, SWEEPER, PUBLISHER)),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", "source", 8))),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", DESTINATION, 7))),
        replace(TARGET, streams=(SOURCE_STREAM,)),
        replace(TARGET, streams=(("destination-stream", ("outbox-publisher", DESTINATION, 7)),)),
        replace(TARGET, streams=(("destination-stream", API),)),
        replace(TARGET, streams=(DESTINATION_STREAM, SOURCE_STREAM)),
        replace(TARGET, previous_writers=None),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", DESTINATION, False))),
        replace(TARGET, unpublished_events=None),
        replace(TARGET, ingress_generation=RUN.generation),
        replace(TARGET, ingress_generation=0),
        replace(TARGET, ingress_mode=IngressMode.S3_ONLY),
        replace(TARGET, previous_writers=1),
        replace(TARGET, unpublished_events=1),
        replace(TARGET, admissions_paused=False),
        replace(TARGET, sweep_paused=False),
    ],
)
def test_completed_switch_still_requires_live_verification(
    restore: tuple[IngressRig, MailReopening], observed: SwitchInventory
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    reader = MemorySwitchReader(TARGET)
    assert rig.worker().switch(rig.cut.recovery, PLAN, reader, approval_digest=APPROVAL) == len(
        TARGET.routes
    )
    assert reader.reads == 1
    with pytest.raises(ValueError, match="Unsafe"):
        rig.worker().switch(rig.cut.recovery, PLAN, lambda: observed, approval_digest=APPROVAL)


@pytest.mark.parametrize(
    ("committed", "writes", "effects"),
    [(1, 0, 0), (None, 0, 0), (0, 1, 0), (0, None, 0), (0, 0, 1), (0, 0, None)],
)
def test_return_requires_proven_absence_of_new_work(
    committed: int | None, writes: int | None, effects: int | None
) -> None:
    with pytest.raises(ValueError, match="Return blocked"):
        replace(TARGET, ingress_mode=IngressMode.S3_ONLY).allow_return(
            TARGET, committed=committed, writes=writes, unresolved_effects=effects
        )


def test_return_requires_single_destination_before_reverting_routes() -> None:
    replace(TARGET, ingress_mode=IngressMode.S3_ONLY).allow_return(
        TARGET, committed=0, writes=0, unresolved_effects=0
    )
    mixed = replace(
        TARGET, ingress_mode=IngressMode.S3_ONLY, streams=(SOURCE_STREAM, DESTINATION_STREAM)
    )
    with pytest.raises(ValueError, match="Unsafe"):
        mixed.allow_return(TARGET, committed=0, writes=0, unresolved_effects=0)


def test_switch_rejects_generic_callback_and_unbound_table(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    observe = Mock()
    with pytest.raises(ValueError, match="live inventory"):
        rig.worker().execute(SWITCH, observe, approval_digest=APPROVAL)
    old_worker = ("admission-sweeper", SOURCE, 8)
    wrong_table = replace(TARGET, routes=(old_worker,), streams=(("old", old_worker),))
    with pytest.raises(ValueError, match="destination"):
        rig.worker().switch(
            rig.cut.recovery, replace(PLAN, expected=wrong_table), observe, approval_digest=APPROVAL
        )
    observe.assert_not_called()


def test_switch_rejects_plan_substitution_and_stale_ingress(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    changed = replace(TARGET, streams=(("other", PUBLISHER),))
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(
            rig.cut.recovery,
            replace(PLAN, expected=changed),
            lambda: changed,
            approval_digest=APPROVAL,
        )
    control = rig.controls.read_email_control()
    stale = replace(control, ingress_generation=RUN.generation)
    with (
        patch.object(rig.controls, "read_current_email_control", return_value=stale),
        pytest.raises(ValueError, match="ingress"),
    ):
        rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)


@pytest.mark.parametrize(
    "plan",
    [
        replace(TARGET, routes=(API, PUBLISHER)),
        replace(TARGET, routes=(API, PUBLISHER, SWEEPER, SWEEPER)),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", SOURCE, 8))),
        replace(TARGET, streams=(("old", ("unknown", DESTINATION, 8)),)),
        replace(TARGET, ingress_generation=RUN.generation),
        replace(TARGET, previous_writers=1),
        replace(TARGET, previous_writers=None),
        replace(TARGET, unpublished_events=1),
        replace(TARGET, unpublished_events=None),
        replace(TARGET, admissions_paused=False),
        replace(TARGET, sweep_paused=False),
        replace(TARGET, ingress_mode=IngressMode.S3_ONLY),
        replace(TARGET, ingress_generation=0),
    ],
)
def test_switch_rejects_unsafe_plan_even_when_routes_agree(plan: SwitchInventory) -> None:
    with pytest.raises(ValueError):
        plan.require_target(RUN.generation + 1)


def test_switch_read_failure_after_completion_blocks_reopening(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    with pytest.raises(TimeoutError):
        rig.worker().switch(
            rig.cut.recovery, PLAN, Mock(side_effect=TimeoutError), approval_digest=APPROVAL
        )
    observations = rig.objects.list_prefix(RUN.prefix + "switch/observations/", limit=3)
    assert len(observations.objects) == 2
    outcomes = {
        loads(record.content)["verified"]
        for entry in observations.objects
        if (record := rig.objects.get(entry.key))
    }
    assert outcomes == {False, True}


def test_switch_rechecks_physical_identity_after_completion(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    with (
        patch.object(rig.tables, "verify_origin", side_effect=ValueError("Replaced table")),
        pytest.raises(ValueError, match="Replaced table"),
    ):
        rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)


@pytest.mark.parametrize(
    ("inventory", "reason"),
    [
        (replace(TARGET, routes=(SWEEPER,), streams=(("old", SWEEPER),)), "worker inventory"),
        (replace(TARGET, streams=(SOURCE_STREAM,)), "recovery stream"),
        (replace(TARGET, streams=(DESTINATION_STREAM, SOURCE_STREAM)), "single recovery stream"),
        (replace(TARGET, streams=(("destination-stream", API),)), "stream consumer"),
    ],
)
def test_matching_observation_cannot_authorize_invalid_package_routes(
    restore: tuple[IngressRig, MailReopening], inventory: SwitchInventory, reason: str
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    with pytest.raises(ValueError, match=reason):
        rig.worker().switch(
            rig.cut.recovery,
            replace(PLAN, expected=inventory),
            lambda: inventory,
            approval_digest=APPROVAL,
        )
    assert not rig.worker().evidence.read("switch/completed")
    assert not rig.worker().evidence.read("switch/approval")
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)


def test_return_requires_bound_package_and_fresh_zero_counts(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    worker = rig.worker()
    recovery = rig.cut.recovery
    worker.switch(recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    with pytest.raises(ValueError, match="Invalid switch reading"):
        worker.verify_return(recovery, PLAN, Mock(return_value=TARGET), approval_digest=APPROVAL)
    changed = replace(PLAN, package=replace(PACKAGE, digest="d" * 64))
    with pytest.raises(ValueError, match="Conflicting"):
        worker.verify_return(recovery, changed, lambda: (TARGET, 0, 0, 0), approval_digest=APPROVAL)
    with pytest.raises(ValueError, match="paused"):
        worker.verify_return(recovery, PLAN, lambda: (TARGET, 0, 0, 0), approval_digest=APPROVAL)
    paused = replace(TARGET, ingress_mode=IngressMode.S3_ONLY)
    control = rig.controls.read_current_email_control()
    rig.controls.replace_email_control(
        replace(
            control,
            mode=EmailControlMode.PAUSED_RESTORE,
            ingress_mode=IngressMode.S3_ONLY,
            ses_enabled=False,
            brevo_enabled=False,
        )
    )
    with pytest.raises(ValueError, match="Return blocked"):
        worker.verify_return(recovery, PLAN, lambda: (paused, 1, 0, 0), approval_digest=APPROVAL)
    worker.verify_return(recovery, PLAN, lambda: (paused, 0, 0, 0), approval_digest=APPROVAL)


def test_live_topology_is_required_after_a_completed_switch(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    denied = replace(PLAN, verify_topology=Mock(side_effect=PermissionError))
    with pytest.raises(PermissionError):
        rig.worker().switch(rig.cut.recovery, denied, lambda: TARGET, approval_digest=APPROVAL)


def test_completed_switch_rejects_generation_key_substitution(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    worker.switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    changed = replace(PLAN, generation_key="OTHER_SETTING")
    with pytest.raises(ValueError, match="Conflicting"):
        worker.switch(rig.cut.recovery, changed, lambda: TARGET, approval_digest=APPROVAL)
    with pytest.raises(ValueError, match="Conflicting"):
        worker.verify_return(rig.cut.recovery, changed, Mock(), approval_digest=APPROVAL)


@pytest.mark.parametrize("generation", [None, RUN.generation + 1, 9])
def test_switch_rejects_unbound_generation_before_recording_approval(
    restore: tuple[IngressRig, MailReopening], generation: int | None
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    writer = rig.tables.state(DESTINATION)
    rig.tables.worker_generation = generation
    observe = Mock()
    with (
        patch.object(rig.tables, "verify_origin", wraps=rig.tables.verify_origin) as verify,
        pytest.raises(ValueError, match="worker generation"),
    ):
        worker.switch(rig.cut.recovery, PLAN, observe, approval_digest=APPROVAL)
    verify.assert_not_called()
    assert worker.evidence.read("switch/approval") is None
    observe.assert_not_called()
    with pytest.raises(PermissionError):
        writer.transact((StatePut(SNAPSHOT),))


@pytest.mark.parametrize("returning", [False, True])
def test_completed_switch_rejects_changed_writer_on_resume_and_return(
    restore: tuple[IngressRig, MailReopening], returning: bool
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    worker.switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    rig.tables.worker_generation = 9
    observe = Mock()
    with (
        patch.object(rig.tables, "verify_origin", wraps=rig.tables.verify_origin) as verify,
        pytest.raises(ValueError, match="worker generation"),
    ):
        if returning:
            worker.verify_return(rig.cut.recovery, PLAN, observe, approval_digest=APPROVAL)
        else:
            worker.switch(rig.cut.recovery, PLAN, observe, approval_digest=APPROVAL)
    verify.assert_not_called()
    observe.assert_not_called()
    with pytest.raises(PermissionError):
        rig.tables.state(DESTINATION)


def test_substituted_writer_and_plan_cannot_consume_the_original_approval(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    rig.tables.worker_generation = 9
    routes = tuple((name, table, 9) for name, table, _ in TARGET.routes)
    changed = replace(TARGET, routes=routes, streams=((DESTINATION_STREAM[0], routes[-1]),))
    observe = Mock()
    with pytest.raises(ValueError, match="PITR"):
        worker.switch(
            rig.cut.recovery, replace(PLAN, expected=changed), observe, approval_digest=APPROVAL
        )
    assert worker.evidence.read("switch/approval") is None
    observe.assert_not_called()
    rig.tables.worker_generation = 8
    assert worker.switch(rig.cut.recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL) == 3


@pytest.mark.parametrize("step", [RestoreStep.DELIVERIES, RestoreStep.REFERENCES, SWITCH])
def test_restart_without_validation_blocks_replay_and_switch(
    restore: tuple[IngressRig, MailReopening], step: RestoreStep
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.objects.mark_deleted(RUN.prefix + "validate/completed.json")
    restarted = rig.worker()
    observe = Mock()
    with pytest.raises(ValueError, match="validation prerequisites"):
        if step == SWITCH:
            restarted.switch(rig.cut.recovery, PLAN, observe, approval_digest=APPROVAL)
        else:
            restarted.execute(step, observe)
    observe.assert_not_called()
    assert restarted.evidence.read("switch/approval") is None


def test_return_requires_preserved_validation_before_observing_routes(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    recovery = rig.cut.recovery
    rig.worker().switch(recovery, PLAN, lambda: TARGET, approval_digest=APPROVAL)
    rig.objects.mark_deleted(RUN.prefix + "validate/completed.json")
    observe = Mock()
    with pytest.raises(ValueError, match="validation prerequisites"):
        rig.worker().verify_return(recovery, PLAN, observe, approval_digest=APPROVAL)
    observe.assert_not_called()
    with pytest.raises(PermissionError):
        rig.tables.state(DESTINATION)


@pytest.mark.parametrize("returning", [False, True])
def test_pilot_rechecks_recovery_group_on_resume_and_return(
    restore: tuple[IngressRig, MailReopening], returning: bool
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    issuer = "pilot"
    rig.tables.identity = "b" * 64
    writer = PilotBinding(rig.tables.identity, RUN.run_id.hex, 8)
    _prepare_pilot_controls(rig, writer)
    package = replace(PACKAGE, pilot_issuer=issuer, pilot=writer, destination=PILOT_DESTINATION)
    plan = SwitchPlan(package, TARGET, PILOT_GENERATION, Mock())
    rig.tables.restored.bulk_groups = BulkRecoveryGroups.for_pilot(issuer)
    worker.switch(rig.cut.recovery, plan, lambda: TARGET, approval_digest=APPROVAL)
    rig.tables.restored.bulk_groups = BulkRecoveryGroups.for_pilot("other")
    observe = Mock()
    with pytest.raises(ValueError, match="pilot recovery group"):
        if returning:
            worker.verify_return(rig.cut.recovery, plan, observe, approval_digest=APPROVAL)
        else:
            worker.switch(rig.cut.recovery, plan, observe, approval_digest=APPROVAL)
    observe.assert_not_called()


@pytest.mark.parametrize("wrong_run", [True, False])
def test_pilot_switch_rejects_unrelated_writer_before_approval(
    restore: tuple[IngressRig, MailReopening], wrong_run: bool
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    rig.tables.identity = "b" * 64
    rig.tables.restored.bulk_groups = BulkRecoveryGroups.for_pilot("pilot")
    binding = PilotBinding(
        rig.tables.identity if wrong_run else "c" * 64,
        "a" * 32 if wrong_run else RUN.run_id.hex,
        8,
    )
    package = replace(PACKAGE, pilot_issuer="pilot", pilot=binding, destination=PILOT_DESTINATION)
    observe = Mock()
    plan = SwitchPlan(package, TARGET, PILOT_GENERATION, Mock())
    with pytest.raises(ValueError, match="writer run|table identity"):
        worker.switch(rig.cut.recovery, plan, observe, approval_digest=APPROVAL)
    observe.assert_not_called()
    assert worker.evidence.read("switch/approval") is None


def _prepare_pilot_controls(rig: IngressRig, writer: PilotBinding) -> None:
    rig.tables.origin.transact((StatePut(StateItem(CONTROL, {"enabled": False})),))
    control = StateItem(CONTROL, {**writer.fields(DESTINATION, enabled=True)})
    rig.tables.restored.transact((StatePut(control),))


def _pilot_plan(rig: IngressRig) -> SwitchPlan:
    rig.tables.identity = "b" * 64
    rig.tables.restored.bulk_groups = BulkRecoveryGroups.for_pilot("pilot")
    writer = PilotBinding(rig.tables.identity, RUN.run_id.hex, 8)
    package = replace(PACKAGE, pilot_issuer="pilot", pilot=writer, destination=PILOT_DESTINATION)
    _prepare_pilot_controls(rig, writer)
    return SwitchPlan(package, TARGET, PILOT_GENERATION, Mock())


@pytest.mark.parametrize("fault", ["source", "replay", "during", "return", "disabled"])
def test_pilot_rejects_an_unsafe_writer_during_switch_or_return(
    restore: tuple[IngressRig, MailReopening], fault: str
) -> None:
    rig, mail = restore
    worker = rig.worker()
    worker.reopen(mail)
    plan = _pilot_plan(rig)
    recovery = rig.cut.recovery

    def observe() -> SwitchInventory:
        if fault == "during":
            rig.tables.origin.transact((StatePut(StateItem(CONTROL, {"enabled": True})),))
        return TARGET

    if fault == "source":
        rig.tables.origin.transact((StatePut(StateItem(CONTROL, {"enabled": True})),))
    if fault in {"replay", "disabled"}:
        assert plan.package.pilot
        fields = plan.package.pilot.fields(DESTINATION, enabled=fault != "disabled")
        if fault == "replay":
            del fields["applicationTable"]
        rig.tables.restored.transact((StatePut(StateItem(CONTROL, {**fields})),))
    if fault == "return":
        worker.switch(recovery, plan, observe, approval_digest=APPROVAL)
    with pytest.raises(ValueError, match="pilot .*writer"):
        if fault == "return":
            worker.verify_return(recovery, plan, Mock(), approval_digest=APPROVAL)
            return
        worker.switch(recovery, plan, observe, approval_digest=APPROVAL)
