import json
import logging
import os
import re
from dataclasses import replace
from datetime import timedelta
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from boto3.session import Session

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.batch_uploads import BatchUploads, staging_key
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.client_access import ClientAccess
from invoicing.composition.api import _uploads
from invoicing.handlers.m2m_handler import M2mHandler
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_key import StateKey
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_m2m_security import PROFILE, SecurityRig
from tests.acceptance.test_series_turn import START
from tests.fakes.memory_clock import MemoryClock
from tests.fakes.memory_upload_url_signer import MemoryUploadUrlSigner

ROUTE = f"/v1/issuers/{SCOPE.issuer_id}/batch-uploads"


def _handler(rig: SecurityRig, uploads: BatchUploads | None) -> M2mHandler:
    return M2mHandler(
        ClientAccess(rig.store, rig.clock),
        SCOPE.environment,
        invoice=rig.invoice,
        feed=rig.feed,
        gaps=Mock(),
        downloads=rig.downloads,
        uploads=uploads,
    )


@pytest.mark.arch("§3 §4.1 §6 §9")
def test_batch_upload_only_issues_a_private_conditional_url(
    caplog: pytest.LogCaptureFixture,
) -> None:
    rig = SecurityRig()
    signer = MemoryUploadUrlSigner()
    handler = _handler(rig, BatchUploads(signer, rig.clock))
    event = rig.event("POST", ROUTE)
    event["body"] = '{"key":"foreign","content":"private-fixture"}'
    with (
        patch.object(rig.store, "transact") as write,
        patch.object(rig.objects, "put_if_absent") as put,
        caplog.at_level(logging.DEBUG),
    ):
        reply = handler.handle(event)
    assert reply.status_code == 200
    assert reply.headers["Cache-Control"] == "no-store"
    fields = json.loads(reply.body)
    key = staging_key(SCOPE, fields["uploadId"])
    assert re.fullmatch(r"staging/[0-9a-f]{64}/[0-9a-f]{64}", key)
    assert signer.calls == [(key, 300)]
    assert fields["headers"] == {"If-None-Match": "*"}
    assert fields["url"].endswith(f"/{key}?expires=300")
    assert fields["url"] not in caplog.text and "private-fixture" not in caplog.text
    write.assert_not_called()
    put.assert_not_called()
    rig.invoice.handle.assert_not_called()
    rig.feed.handle.assert_not_called()


@pytest.mark.arch("§6 §9")
@pytest.mark.parametrize(
    "revoked",
    [PROFILE, StateKey(PROFILE.partition_key, f"ISSUER#{SCOPE.issuer_id}#{SCOPE.environment}")],
)
def test_batch_upload_refuses_revoked_access_immediately(revoked: StateKey) -> None:
    rig = SecurityRig()
    signer = MemoryUploadUrlSigner()
    handler = _handler(rig, BatchUploads(signer, rig.clock))
    event = rig.event("POST", ROUTE)
    assert handler.handle(event).status_code == 200
    rig.store.transact((StateDelete(revoked),))
    assert handler.handle(event).status_code == 403
    assert len(signer.calls) == 1


@pytest.mark.arch("§3 §6 §9")
@pytest.mark.parametrize(
    "foreign",
    [
        replace(SCOPE, issuer_id="other-issuer"),
        replace(SCOPE, client_id="other-client"),
        replace(SCOPE, environment=FiscalEnvironment.PRODUCTION),
    ],
)
def test_staging_key_rejects_foreign_uploads(foreign: AdmissionScope) -> None:
    uploads = BatchUploads(MemoryUploadUrlSigner(), MemoryClock(START))
    upload_id, _ = uploads.issue(SCOPE, START)
    with pytest.raises(ValueError):
        staging_key(foreign, upload_id)


@pytest.mark.arch("§9")
def test_upload_expiry_counts_authorization_latency() -> None:
    clock = MemoryClock(START)
    signer = MemoryUploadUrlSigner()
    uploads = BatchUploads(signer, clock)
    clock.advance(timedelta(milliseconds=1100))
    uploads.issue(SCOPE, START)
    clock.advance(timedelta(seconds=299))
    with pytest.raises(AccessError):
        uploads.issue(SCOPE, START)
    assert [expires for _, expires in signer.calls] == [298]


@pytest.mark.arch("§3 §6")
def test_missing_staging_bucket_fails_closed() -> None:
    rig = SecurityRig()
    runtime = Mock(settings={})
    handler = _handler(rig, _uploads(runtime))
    assert handler.handle(rig.event("POST", ROUTE)).status_code == 503
    runtime.session.client.assert_not_called()


@pytest.mark.arch("§3 §6 §9")
@patch.dict(
    os.environ,
    {"AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull},
    clear=True,
)
def test_staging_signature_requires_if_none_match() -> None:
    session = Session(
        aws_access_key_id="fixture",
        aws_secret_access_key="fixture",
        region_name="us-east-1",
    )
    runtime = Mock(settings={"STAGING_BUCKET": "fixture-staging"}, clock=MemoryClock(START))
    runtime.session = session
    uploads = _uploads(runtime)
    assert uploads is not None
    upload_id, url = uploads.issue(SCOPE, START)
    signed = urlsplit(url)
    assert signed.hostname == "fixture-staging.s3.amazonaws.com"
    assert signed.path == f"/{staging_key(SCOPE, upload_id)}"
    query = parse_qs(signed.query)
    assert query["X-Amz-SignedHeaders"] == ["host;if-none-match"]
    assert query["X-Amz-Expires"] == ["300"]


@pytest.mark.arch("§9")
def test_signing_failure_hides_sensitive_details(caplog: pytest.LogCaptureFixture) -> None:
    rig = SecurityRig()
    signer = Mock()
    signer.sign.side_effect = RuntimeError("sensitive-fixture")
    handler = _handler(rig, BatchUploads(signer, rig.clock))
    with caplog.at_level(logging.DEBUG):
        reply = handler.handle(rig.event("POST", ROUTE))
    assert reply.status_code == 503
    assert "sensitive-fixture" not in reply.body + caplog.text
    assert "upload_url_unavailable" in caplog.messages
