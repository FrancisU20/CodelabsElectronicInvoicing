from json import loads
from unittest.mock import patch

import pytest

from invoicing.application.admission.admission_service import AFTER_ANCHOR
from invoicing.ports.services.injected_fault import InjectedFault
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_restore_admissions import PROFILE
from tests.acceptance.test_restore_references import _recover
from tests.fakes.batch_operations import post_batch
from tests.fakes.manifest_rig import ManifestRig
from tests.integration.batch_load import LoadRun, manifest

pytestmark = pytest.mark.arch("§4.1 §6.2 §7.4 §17 P-15")
LOAD = LoadRun("synthetic", ("001", "002", "003", "004"), 1, "10/12/2026")
LIMIT = "invoicing.application.admission.admission_service.BATCH_MAX_ROWS"


def test_manifest_accepts_five_hundred_rows() -> None:
    batch = ManifestRig(manifest(LOAD, 500))
    assert post_batch(batch.service(), body=batch.body).status_code == 202


@pytest.mark.parametrize("interrupted", [False, True])
def test_oversized_manifest_cannot_start_or_resume_admission(interrupted: bool) -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    if interrupted:
        with patch(LIMIT, 10_000), pytest.raises(InjectedFault):
            post_batch(batch.service(AFTER_ANCHOR), body=batch.body)
    before = tuple(batch.objects.versions(""))
    rejected = post_batch(batch.service(), body=batch.body)
    assert rejected.status_code == 400 and loads(rejected.body)["code"] == "INVALID_REQUEST"
    assert tuple(batch.objects.versions("")) == before
    assert not batch.store.snapshot()


def test_historical_manifest_replays_after_restore_with_either_key() -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    batch.store.transact((StatePut(PROFILE),))
    before = batch.store.snapshot()
    with patch(LIMIT, 10_000):
        original = post_batch(batch.service(), body=batch.body)
    assert original.status_code == 202
    _recover(batch, before)
    same = post_batch(batch.service(), body=batch.body)
    fresh = post_batch(batch.service(), "fresh", batch.body)
    assert all(
        replay.status_code == 202
        and replay.headers["Idempotent-Replay"] == "true"
        and loads(replay.body)["id"] == loads(original.body)["id"]
        for replay in (same, fresh)
    )


def test_historical_losing_anchor_replays_the_committed_owner() -> None:
    batch = ManifestRig(manifest(LOAD, 501))
    with patch(LIMIT, 10_000):
        with pytest.raises(InjectedFault):
            post_batch(batch.service(AFTER_ANCHOR), body=batch.body)
        winner = post_batch(batch.service(), "winner", batch.body)
    replay = post_batch(batch.service(), body=batch.body)
    assert winner.status_code == replay.status_code == 202
    assert replay.headers["Idempotent-Replay"] == "true"
    assert loads(replay.body)["id"] == loads(winner.body)["id"]
