from datetime import UTC, datetime, timedelta
from json import loads
from os import environ
from pathlib import Path
from re import fullmatch
from threading import Event
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.application.admission.admission_records import business_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.integration.aws_acceptance import dev_session

PILOT_ISSUER = "codelabs-test"
MAX_DOWNLOAD_SECONDS = 300


@pytest.mark.integration
@pytest.mark.arch("P-01 §4.1")
def test_dev_pilot_replays_after_client_restart() -> None:
    fixture = environ.get("INVOICING_DEV_PILOT_FIXTURE")
    if fixture is None:
        pytest.skip("Set INVOICING_DEV_PILOT_FIXTURE to a previously admitted synthetic invoice")
    url, token, document = _pilot_context()
    identifier, invoice = _read_invoice(Path(fixture))
    _require_existing_invoice(identifier, document)
    path = f"/v1/issuers/{PILOT_ISSUER}/invoices"
    headers = {"Authorization": f"Bearer {token}", "Idempotency-Key": identifier}

    with _client(url) as first:
        lookup = first.get(f"/v1/documents/{document}", headers=headers)
        assert lookup.status_code == 200
        assert lookup.json().get("fiscalStatus") == "AUTHORIZED"
        discarded = first.post(path, headers=headers, json=invoice)
        assert discarded.status_code == 202
        assert discarded.headers.get("idempotent-replay") == "true"
    with _client(url) as restarted:
        replay = restarted.post(path, headers=headers, json=invoice)
        assert replay.status_code == 202
        assert replay.headers.get("idempotent-replay") == "true"
        assert replay.json().get("id") == document
        lookup = restarted.get(f"/v1/documents/{document}", headers=headers)
        assert lookup.status_code == 200
        assert lookup.json().get("fiscalStatus") == "AUTHORIZED"


@pytest.mark.integration
@pytest.mark.arch("P-10 §9")
def test_dev_ride_download_expires_within_five_minutes() -> None:
    url, token, document = _pilot_context()
    with _client(url) as client:
        granted = client.post(
            f"/v1/documents/{document}/download-urls",
            headers={"Authorization": f"Bearer {token}"},
            json={"variant": "ride"},
        )
        assert granted.status_code == 200
        assert granted.headers["Cache-Control"] == "no-store"
        download = granted.json().get("url")
    if not isinstance(download, str):
        pytest.fail("The dev API did not return a RIDE download", pytrace=False)
    endpoint = urlsplit(download)
    if endpoint.scheme != "https" or not (endpoint.hostname or "").endswith(".amazonaws.com"):
        pytest.fail("The RIDE download did not point to S3", pytrace=False)
    fields = parse_qs(endpoint.query)
    signed_at = datetime.strptime(fields["X-Amz-Date"][0], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)
    expires = int(fields["X-Amz-Expires"][0])
    assert 0 < expires <= MAX_DOWNLOAD_SECONDS
    assert _ride_status(download, expect_pdf=True) == 200
    deadline = signed_at + timedelta(seconds=expires + 2)
    Event().wait(max(0, (deadline - datetime.now(UTC)).total_seconds()))
    assert _ride_status(download, expect_pdf=False) == 403


def _ride_status(url: str, *, expect_pdf: bool) -> int:
    try:
        fetched = httpx.get(url, timeout=15, trust_env=False)
    except httpx.HTTPError:
        pytest.fail("Could not check the signed RIDE download", pytrace=False)
    if expect_pdf and not fetched.content.startswith(b"%PDF-"):
        pytest.fail("The signed RIDE download did not contain a PDF", pytrace=False)
    return fetched.status_code


def _pilot_context() -> tuple[str, str, str]:
    token = environ.get("INVOICING_DEV_PILOT_TOKEN")
    document = environ.get("INVOICING_DEV_PILOT_DOCUMENT")
    if not token or not document:
        pytest.skip("Set the dev pilot token and synthetic document identifier")
    if not fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", document):
        raise ValueError("Expected the synthetic document identifier")
    return _dev_pilot_url(), token, document


def _client(url: str) -> httpx.Client:
    return httpx.Client(base_url=url, timeout=15, trust_env=False)


def _dev_pilot_url() -> str:
    stacks = (
        dev_session().client("cloudformation").describe_stacks(StackName="invoicing-dev-stage2")
    )
    outputs = stacks["Stacks"][0]["Outputs"]
    url = next(value["OutputValue"] for value in outputs if value["OutputKey"] == "InvoicingApiUrl")
    if not isinstance(url, str):
        raise ValueError("The dev stack has no pilot API endpoint")
    endpoint = urlsplit(url)
    if (
        endpoint.scheme != "https"
        or endpoint.hostname is None
        or not fullmatch(r"[a-z0-9]+\.execute-api\.us-east-1\.amazonaws\.com", endpoint.hostname)
        or endpoint.netloc != endpoint.hostname
        or endpoint.path not in {"", "/"}
        or endpoint.query
        or endpoint.fragment
    ):
        raise ValueError("Expected the dev API Gateway origin")
    return url


def _require_existing_invoice(external_id: str, document: str) -> None:
    store = DynamoStateStore(dev_session().client("dynamodb"), "invoicing-dev")
    target = AdmissionTarget(PILOT_ISSUER, FiscalEnvironment.CERTIFICATION)
    reservation = store.get_strong(business_key(target, external_id))
    if (
        reservation is None
        or reservation.attributes.get("state") != "ACTIVE"
        or reservation.attributes.get("resourceId") != document
    ):
        raise ValueError("The original synthetic invoice does not match the active pilot document")


def _read_invoice(path: Path) -> tuple[str, dict[str, JsonValue]]:
    invoice = loads(path.read_text())
    if (
        not isinstance(invoice, dict)
        or not isinstance(identifier := invoice.get("externalId"), str)
        or not identifier.startswith("codelabs-dev-")
    ):
        raise ValueError("Expected the original synthetic pilot invoice")
    return identifier, invoice
