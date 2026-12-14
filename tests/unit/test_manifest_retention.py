from datetime import timedelta
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_service import AFTER_ANCHOR, AFTER_RESERVATION
from invoicing.application.admission.decision_outcome import DecisionOutcome
from invoicing.application.admission.manifest_admission import (
    AFTER_MANIFEST_COPY,
    AFTER_MANIFEST_PROTECTION,
    BEFORE_MANIFEST_TAG,
    extend_closed_manifest,
    manifest_reference,
)
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from tests.acceptance.test_batch_activation import _reconcile
from tests.acceptance.test_batch_reservation import BATCH_BODY, TRANSPORT
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_fault_injector import MemoryFaultInjector
from tests.unit.test_manifest_admission import ManifestRig

pytestmark = pytest.mark.arch("§4.1 §7.5 §13")


@pytest.mark.parametrize("operation", ["extend_retention", "set_tags"])
def test_protection_failure_blocks_commit_then_inline_retry_protects_original_version(
    operation: str,
) -> None:
    rig = ManifestRig()
    with patch.object(rig.objects, operation, side_effect=ObjectUnavailable()):
        rejected = rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert rejected.status_code == 503
    assert rig.journal.decision(SCOPE.target, rig.request.admission_key) is None
    pinned = manifest_reference(rig.anchor())
    rig.objects.mark_deleted(pinned.key)
    rig.clock.advance(timedelta(minutes=15))
    assert rig.handler.post_batch(SCOPE, TRANSPORT, BATCH_BODY).status_code == 202
    recovered = rig.objects.get(pinned.key, version_id=pinned.version_id)
    assert recovered and recovered.tags == {"anchored": "true"}
    assert rig.objects.retention[pinned] == rig.clock.now() + timedelta(days=35)


def test_close_manifest_extends_once_and_never_shortens_protection() -> None:
    rig = ManifestRig()
    assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 202
    payload = rig.anchor()
    pinned = manifest_reference(payload)
    rig.clock.advance(timedelta(days=32))
    closed_at = rig.clock.now()
    extend_closed_manifest(rig.objects, payload, closed_at)
    extend_closed_manifest(rig.objects, payload, closed_at - timedelta(days=1))
    assert rig.objects.retention[pinned] == closed_at + timedelta(days=90)


@pytest.mark.parametrize(
    "point,days",
    [(AFTER_MANIFEST_COPY, 1), (AFTER_RESERVATION, 1), (AFTER_MANIFEST_PROTECTION, 35)],
)
def test_orphan_expires_only_after_lock_and_late_reservation_is_abandoned(
    point: FaultPoint, days: int
) -> None:
    rig = ManifestRig(fault=point)
    with pytest.raises(InjectedFault):
        rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    (pinned,) = rig.objects.list_prefix("manifests/", limit=2).objects
    expires = rig.clock.now() + timedelta(days=days)
    if point != AFTER_MANIFEST_COPY:
        rig.clock.advance(timedelta(minutes=15, milliseconds=1))
        assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 409
        key = rig.request.admission_key
        assert _reconcile(rig)
        decision = rig.journal.decision(SCOPE.target, key)
        assert decision and decision.outcome == DecisionOutcome.ABANDONED
    stored = rig.objects.get(pinned.key)
    assert stored and stored.tags == {"anchored": "false"}
    with pytest.raises(PreconditionFailed):
        rig.objects.expire(pinned.key, at=expires - timedelta(seconds=1))
    rig.objects.expire(pinned.key, at=expires)
    assert rig.objects.get(pinned.key, version_id=pinned.version_id) is None


def test_late_reconciliation_releases_reservation_after_orphan_expiry() -> None:
    rig = ManifestRig(fault=AFTER_RESERVATION)
    with pytest.raises(InjectedFault):
        rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    rig.clock.advance(timedelta(days=2))
    rig.objects.expire(manifest_reference(rig.anchor()).key, at=rig.clock.now())
    assert _reconcile(rig)
    assert rig.store.get_strong(rig.request.reservation_key) is None


def test_concurrent_abandonment_before_tag_does_not_leave_a_protected_orphan_tag() -> None:
    rig = ManifestRig()

    def interleave(point: FaultPoint) -> None:
        if point == BEFORE_MANIFEST_TAG:
            rig.clock.advance(timedelta(minutes=16))
            assert _reconcile(rig)

    with patch.object(MemoryFaultInjector, "hit", side_effect=interleave):
        rejected = rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert rejected.status_code == 409
    pinned = manifest_reference(rig.anchor())
    stored = rig.objects.get(pinned.key)
    assert stored and stored.tags == {"anchored": "false"}


def test_superseded_manifest_expires_under_original_lock() -> None:
    rig = ManifestRig(fault=AFTER_ANCHOR)
    with pytest.raises(InjectedFault):
        rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert rig.handler.post_batch(SCOPE, "winner", BATCH_BODY).status_code == 202
    assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 202
    pinned = manifest_reference(rig.anchor())
    stored = rig.objects.get(pinned.key)
    assert stored and stored.tags == {"anchored": "false"}
    assert rig.objects.retention[pinned] == rig.clock.now() + timedelta(days=1)


def test_abandoned_manifest_is_not_retagged_before_a_crash() -> None:
    rig = ManifestRig()

    def interleave(point: FaultPoint) -> None:
        if point == BEFORE_MANIFEST_TAG:
            rig.clock.advance(timedelta(minutes=16))
            assert _reconcile(rig)
        if point == AFTER_MANIFEST_PROTECTION:
            raise InjectedFault(point)

    with patch.object(MemoryFaultInjector, "hit", side_effect=interleave):
        assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 409
    assert not _reconcile(rig)
    stored = rig.objects.get(manifest_reference(rig.anchor()).key)
    assert stored and stored.tags == {"anchored": "false"}
