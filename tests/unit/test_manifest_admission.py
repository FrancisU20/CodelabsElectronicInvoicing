import json
from datetime import timedelta
from unittest.mock import patch

import pytest

from invoicing.application.admission.batch_envelope import MANIFEST_MAX_BYTES
from invoicing.application.admission.manifest_admission import (
    AFTER_MANIFEST_COPY,
    BEFORE_MANIFEST_COPY,
    manifest_reference,
    manifest_rows,
)
from invoicing.ports.objects.object_unavailable import ObjectUnavailable
from invoicing.ports.services.fault_injector import FaultPoint
from invoicing.ports.services.injected_fault import InjectedFault
from tests.acceptance.test_invoice_admission import BODY, SCOPE
from tests.fakes.batch_rig import BATCH_BODY, TRANSPORT
from tests.fakes.manifest_rig import LINES, ManifestRig

pytestmark = pytest.mark.arch("§3 §4.1 §6.2 §7.5")


@pytest.mark.parametrize(
    "content",
    [
        b"",
        BODY.encode("utf-16"),
        b"[]",
        LINES + b"\n",
        LINES + BODY.encode(),
        BODY.replace('"externalId":', '"externalId":"other","externalId":').encode(),
    ],
)
def test_post_batch_invalid_lines_rejects_before_copy(content: bytes) -> None:
    rig = ManifestRig(content)
    reply = rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert reply.status_code == 400
    assert not rig.objects.list_prefix("manifests/", limit=1).objects
    assert not rig.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.parametrize("condition", ["missing", "version", "oversize", "unavailable"])
def test_post_batch_checks_frozen_source_before_reading(condition: str) -> None:
    rig = ManifestRig()
    body = rig.body
    if condition == "missing":
        rig.objects.expire(rig.source.key)
    if condition == "version":
        body = json.dumps({**json.loads(body), "versionId": "foreign"})
    with (
        patch.object(rig.objects, "size", wraps=rig.objects.size) as size,
        patch.object(rig.objects, "lines") as read,
    ):
        if condition == "oversize":
            size.return_value = MANIFEST_MAX_BYTES + 1
        if condition == "unavailable":
            size.side_effect = ObjectUnavailable()
        reply = rig.handler.post_batch(SCOPE, TRANSPORT, body)
    assert reply.status_code == (503 if condition == "unavailable" else 400)
    read.assert_not_called()
    assert not rig.objects.list_prefix("admissions/", limit=1).objects


@pytest.mark.parametrize("point", [BEFORE_MANIFEST_COPY, AFTER_MANIFEST_COPY])
def test_post_batch_interrupted_copy_leaves_only_short_lived_orphan(point: FaultPoint) -> None:
    rig = ManifestRig(fault=point)
    with pytest.raises(InjectedFault):
        rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert not rig.objects.list_prefix("admissions/", limit=1).objects
    manifests = rig.objects.list_prefix("manifests/", limit=2).objects
    assert len(manifests) == int(point == AFTER_MANIFEST_COPY)
    if manifests:
        stored = rig.objects.get(manifests[0].key)
        assert stored and not stored.tags
        assert rig.objects.retention[stored.reference] == rig.clock.now() + timedelta(hours=24)
    assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 202


def test_post_batch_anchors_copy_by_version_and_reads_original_order() -> None:
    rig = ManifestRig()
    with patch.object(rig.objects, "size", return_value=MANIFEST_MAX_BYTES):
        assert rig.handler.post_batch(SCOPE, TRANSPORT, rig.body).status_code == 202
    payload = rig.anchor()
    assert payload.keys() == {"batchExternalId", "documentType", "manifest"}
    pinned = manifest_reference(payload)
    assert pinned.key.startswith("manifests/") and pinned.version_id != rig.source.version_id
    rig.objects.expire(rig.source.key)
    rig.objects.put_if_absent(rig.source.key, b"replaced")
    rig.objects.mark_deleted(pinned.key)
    assert [
        row["externalId"] for row in manifest_rows(rig.objects, pinned) if isinstance(row, dict)
    ] == ["sale-test", "second"]


@pytest.mark.parametrize("inline_first", [True, False])
def test_post_batch_replays_across_formats_without_copy_and_detects_conflict(
    inline_first: bool,
) -> None:
    rig = ManifestRig()
    original, retry = (BATCH_BODY, rig.body) if inline_first else (rig.body, BATCH_BODY)
    accepted = rig.handler.post_batch(SCOPE, "first", original)
    assert accepted.status_code == 202
    with patch.object(rig.objects, "copy_manifest") as copy:
        replay = rig.handler.post_batch(SCOPE, "second", retry)
        conflict = rig.handler.post_batch(SCOPE, "third", BATCH_BODY.replace("second", "changed"))
    assert replay.status_code == 202 and replay.body == accepted.body
    assert replay.headers["Idempotent-Replay"] == "true"
    assert (
        conflict.status_code == 409 and json.loads(conflict.body)["code"] == "BUSINESS_KEY_CONFLICT"
    )
    copy.assert_not_called()


def test_manifest_line_over_limit_is_rejected_before_anchor() -> None:
    rig = ManifestRig(BODY.encode().ljust(1024 * 1024 + 1, b" "))
    rejected = rig.handler.post_batch(SCOPE, TRANSPORT, rig.body)
    assert rejected.status_code == 400
    assert not rig.objects.list_prefix("admissions/", limit=1).objects
    assert not rig.objects.list_prefix("manifests/", limit=1).objects
