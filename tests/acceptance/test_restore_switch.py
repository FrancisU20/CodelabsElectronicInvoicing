from dataclasses import replace
from unittest.mock import Mock

import pytest

from invoicing.application.restore.mail_reopening import MailReopening
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.ports.services.ingress_mode import IngressMode
from tests.acceptance.test_restore_ingress import IngressRig
from tests.acceptance.test_restore_orchestrator import APPROVAL, RUN
from tests.acceptance.test_restore_reopen import restore as restore
from tests.fakes.switch_inventory import SwitchInventory

pytestmark = pytest.mark.arch("§7.4 §17 P-02 P-12")
SWITCH = RestoreStep.SWITCH
API = ("api", "destination", 8)
SWEEPER = ("admission-sweeper", "destination", 8)
PUBLISHER = ("publisher", "destination", 8)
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
    apply = Mock(return_value=len(TARGET.routes))
    with pytest.raises(ValueError, match="prerequisites"):
        rig.worker().execute(SWITCH, apply, approval_digest=APPROVAL)
    rig.worker().reopen(mail)
    with pytest.raises(ValueError, match="manual"):
        rig.worker().execute(SWITCH, apply)
    apply.assert_not_called()
    assert rig.worker().execute(SWITCH, apply, approval_digest=APPROVAL) == len(TARGET.routes)
    with pytest.raises(ValueError, match="Conflicting"):
        rig.worker().execute(SWITCH, apply, approval_digest="b" * 64)
    apply.assert_called_once_with()


def test_interrupted_switch_rechecks_routes_before_recording_completion(
    restore: tuple[IngressRig, MailReopening],
) -> None:
    rig, mail = restore
    rig.worker().reopen(mail)
    observed = replace(TARGET, routes=(API,))

    def verify_routes() -> int:
        return observed.verify(TARGET)

    with pytest.raises(ValueError, match="Unsafe"):
        rig.worker().execute(SWITCH, verify_routes, approval_digest=APPROVAL)
    assert rig.objects.get(RUN.prefix + "switch/started.json")
    assert not rig.objects.get(RUN.prefix + "switch/completed.json")
    observed = replace(TARGET, routes=(SWEEPER, API, PUBLISHER))
    assert rig.worker().execute(SWITCH, verify_routes, approval_digest=APPROVAL) == len(
        TARGET.routes
    )
    assert rig.objects.get(RUN.prefix + "switch/completed.json")


@pytest.mark.parametrize(
    "observed",
    [
        replace(TARGET, routes=(API, API, SWEEPER, PUBLISHER)),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", "source", 8))),
        replace(TARGET, routes=(API, PUBLISHER, ("admission-sweeper", "destination", 7))),
        replace(TARGET, streams=(SOURCE_STREAM,)),
        replace(TARGET, streams=(("destination-stream", ("publisher", "destination", 7)),)),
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
    rig.worker().execute(SWITCH, lambda: TARGET.verify(TARGET), approval_digest=APPROVAL)
    apply = Mock()
    assert rig.worker().execute(SWITCH, apply, approval_digest=APPROVAL) == len(TARGET.routes)
    apply.assert_not_called()
    with pytest.raises(ValueError, match="Unsafe"):
        observed.verify(TARGET)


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
