from dataclasses import replace
from unittest.mock import Mock, patch

import pytest

from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.ports.services.ingress_mode import IngressMode
from tests.acceptance.test_restore_ingress import IngressRig
from tests.acceptance.test_restore_orchestrator import APPROVAL, RUN
from tests.acceptance.test_restore_reopen import restore as restore
from tests.acceptance.test_restore_table import SOURCE
from tests.fakes.switch_inventory import MemorySwitchReader

pytestmark = pytest.mark.arch("§7.4 §17 P-02 P-12")
SWITCH = RestoreStep.SWITCH
DESTINATION = RUN.table_name(SOURCE)
API = ("api", DESTINATION, 8)
SWEEPER = ("admission-sweeper", DESTINATION, 8)
PUBLISHER = ("publisher", DESTINATION, 8)
DESTINATION_STREAM = ("destination-stream", PUBLISHER)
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


def test_switch_requires_catch_up_and_immutable_approval(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    reader = MemorySwitchReader(TARGET)
    with pytest.raises(ValueError, match="prerequisites"):
        rig.worker().switch(rig.cut.recovery, TARGET, reader, approval_digest=APPROVAL)
    rig.worker().reopen(mail)
    with pytest.raises(ValueError, match="manual"):
        rig.worker().switch(rig.cut.recovery, TARGET, reader, approval_digest="")
    assert reader.reads == 0
    assert rig.worker().switch(rig.cut.recovery, TARGET, reader, approval_digest=APPROVAL) == len(
        TARGET.routes
    )
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(rig.cut.recovery, TARGET, reader, approval_digest="b" * 64)
    assert reader.reads == 1


def test_interrupted_switch_rechecks_routes_before_recording_completion(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    read_routes = MemorySwitchReader(replace(TARGET, routes=(API,)))

    with pytest.raises(ValueError, match="Unsafe"):
        rig.worker().switch(rig.cut.recovery, TARGET, read_routes, approval_digest=APPROVAL)
    approval = rig.worker().evidence.read("switch/approval")
    assert approval and TARGET.digest().encode() in approval
    assert rig.objects.get(RUN.prefix + "switch/started.json")
    assert not rig.objects.get(RUN.prefix + "switch/completed.json")
    changed = replace(TARGET, streams=(("other", PUBLISHER),))
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(rig.cut.recovery, changed, lambda: changed, approval_digest=APPROVAL)
    read_routes.inventory = replace(TARGET, routes=(SWEEPER, API, PUBLISHER))
    assert rig.worker().switch(
        rig.cut.recovery, TARGET, read_routes, approval_digest=APPROVAL
    ) == len(TARGET.routes)
    assert rig.objects.get(RUN.prefix + "switch/completed.json")


@pytest.mark.parametrize(
    "observed",
    [
        replace(TARGET, routes=(API, API, SWEEPER, PUBLISHER)),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", "source", 8))),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", DESTINATION, 7))),
        replace(TARGET, streams=(SOURCE_STREAM,)),
        replace(TARGET, streams=(("destination-stream", ("publisher", DESTINATION, 7)),)),
        replace(TARGET, streams=(("destination-stream", API),)),
        replace(TARGET, streams=(DESTINATION_STREAM, SOURCE_STREAM)),
        replace(TARGET, previous_writers=None),
        replace(TARGET, unpublished_events=None),
        replace(TARGET, ingress_generation=RUN.generation),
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
    rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)
    reader = MemorySwitchReader(TARGET)
    assert rig.worker().switch(rig.cut.recovery, TARGET, reader, approval_digest=APPROVAL) == len(
        TARGET.routes
    )
    assert reader.reads == 1
    with pytest.raises(ValueError, match="Unsafe"):
        rig.worker().switch(rig.cut.recovery, TARGET, lambda: observed, approval_digest=APPROVAL)


@pytest.mark.parametrize(
    ("committed", "writes", "effects"),
    [(1, 0, 0), (None, 0, 0), (0, 1, 0), (0, None, 0), (0, 0, 1), (0, 0, None)],
)
def test_return_requires_proven_absence_of_new_work(
    committed: int | None, writes: int | None, effects: int | None
) -> None:
    with pytest.raises(ValueError, match="Return blocked"):
        TARGET.allow_return(TARGET, committed=committed, writes=writes, unresolved_effects=effects)


def test_return_requires_single_destination_before_reverting_routes() -> None:
    TARGET.allow_return(TARGET, committed=0, writes=0, unresolved_effects=0)
    mixed = replace(TARGET, streams=(SOURCE_STREAM, DESTINATION_STREAM))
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
        rig.worker().switch(rig.cut.recovery, wrong_table, observe, approval_digest=APPROVAL)
    observe.assert_not_called()


def test_switch_rejects_plan_substitution_and_stale_ingress(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)
    changed = replace(TARGET, streams=(("other", PUBLISHER),))
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().switch(rig.cut.recovery, changed, lambda: changed, approval_digest=APPROVAL)
    control = rig.controls.read_email_control()
    stale = replace(control, ingress_generation=RUN.generation)
    with (
        patch.object(rig.controls, "read_current_email_control", return_value=stale),
        pytest.raises(ValueError, match="ingress"),
    ):
        rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)


@pytest.mark.parametrize(
    "plan",
    [
        replace(TARGET, routes=(API, PUBLISHER)),
        replace(TARGET, routes=(API, PUBLISHER, SWEEPER, SWEEPER)),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", SOURCE, 8))),
        replace(TARGET, streams=(("old", ("unknown", DESTINATION, 8)),)),
        replace(TARGET, ingress_generation=RUN.generation),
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
    rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)
    with pytest.raises(TimeoutError):
        rig.worker().switch(
            rig.cut.recovery, TARGET, Mock(side_effect=TimeoutError), approval_digest=APPROVAL
        )


def test_switch_rechecks_physical_identity_after_completion(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)
    with (
        patch.object(rig.tables, "verify_origin", side_effect=ValueError("Replaced table")),
        pytest.raises(ValueError, match="Replaced table"),
    ):
        rig.worker().switch(rig.cut.recovery, TARGET, lambda: TARGET, approval_digest=APPROVAL)
