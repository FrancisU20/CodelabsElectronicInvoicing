from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import loads
from os import environ
from pathlib import Path
from re import fullmatch
from threading import Event
from time import monotonic
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from boto3 import Session

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.application.admission.admission_records import business_key, document_header_key
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.delivery.ride_artifact import ride_key
from invoicing.application.document_progress import DocumentProgress
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_range import StateRange
from tests.integration.aws_acceptance import dev_session

PILOT_ISSUER = "codelabs-test"
MAX_DOWNLOAD_SECONDS = 300
SECOND_ISSUER = "issue-27-synthetic"
SECOND_RECIPIENT = "invoicing-issue-27@example.test"
MAPPER_FUNCTION = "invoicing-dev-client-codelabs"
POLL_SECONDS = 3
DELIVERY_SECONDS = 300
METRIC_SETTLE_SECONDS = 180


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


@pytest.mark.integration
@pytest.mark.arch("P-10 §9 §10.5")
def test_dev_second_client_uses_the_core_without_codelabs_integration() -> None:
    fixture = environ.get("INVOICING_DEV_SECOND_CLIENT_FIXTURE")
    pilot = environ.get("INVOICING_DEV_PILOT_TOKEN")
    second = environ.get("INVOICING_DEV_SECOND_CLIENT_TOKEN")
    if not fixture or not pilot or not second:
        pytest.skip("Set the second synthetic fixture and the two dev M2M tokens")
    identifier, invoice = _read_invoice(Path(fixture))
    assert identifier.startswith("codelabs-dev-issue27-second-")
    assert invoice.get("deliveryEmail") == SECOND_RECIPIENT
    session = dev_session()
    _require_dev_simulators(session)
    with _client(_dev_pilot_url()) as client:
        _assert_cross_issuer_denied(client, pilot, SECOND_ISSUER, invoice)
        _assert_cross_issuer_denied(client, second, PILOT_ISSUER, invoice)
        started = datetime.now(UTC).replace(second=0, microsecond=0)
        response = client.post(
            f"/v1/issuers/{SECOND_ISSUER}/invoices",
            headers={"Authorization": f"Bearer {second}", "Idempotency-Key": identifier},
            json=invoice,
        )
    assert response.status_code == 202
    assert response.headers.get("Idempotent-Replay") is None
    document = response.json().get("id")
    assert isinstance(document, str) and fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", document)
    end = datetime.now(UTC).replace(second=0, microsecond=0) + timedelta(minutes=1)
    _assert_second_delivery(session, document)
    _assert_mapper_idle(session, started, end)
    document_hash = sha256(document.encode()).hexdigest()[:12]
    print(f"AUTHORIZED and SENT in dev, base RIDE, document={document_hash}")
    print(f"Mapper active alias, 0 invocations from {started.isoformat()} to {end.isoformat()}")


def _assert_cross_issuer_denied(
    client: httpx.Client, token: str, issuer: str, invoice: dict[str, JsonValue]
) -> None:
    crossed = client.post(
        f"/v1/issuers/{issuer}/invoices",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "issue27-cross-issuer"},
        json=invoice,
    )
    assert crossed.status_code == 403


def _require_dev_simulators(session: Session) -> None:
    configuration = session.client("lambda").get_function_configuration(
        FunctionName="invoicing-dev-delivery-worker"
    )
    variables = configuration.get("Environment", {}).get("Variables", {})
    settings = loads(variables.get("DEV_SES_PROFILE", "{}"))
    assert SECOND_ISSUER not in settings.get("allowlist", {})
    assert variables.get("FISCAL_ENVIRONMENT") == FiscalEnvironment.CERTIFICATION
    simulators = session.client("cloudformation").describe_stacks(
        StackName="invoicing-dev-simulators"
    )
    outputs = {
        output["OutputKey"]: output["OutputValue"] for output in simulators["Stacks"][0]["Outputs"]
    }
    assert variables.get("EMAIL_SIMULATOR_ARN") == outputs["EmailSimulatorArn"]
    dispatch = session.client("lambda").get_function_configuration(
        FunctionName="invoicing-dev-issue-interactive"
    )
    soap = dispatch.get("Environment", {}).get("Variables", {})
    assert soap.get("DEPLOYMENT_ENVIRONMENT") == "dev"
    assert soap.get("SRI_SIMULATOR_URL") == outputs["SriSoapUrl"]


def _assert_second_delivery(session: Session, document: str) -> None:
    store = DynamoStateStore(session.client("dynamodb"), "invoicing-dev")
    key = document_header_key(document)
    request, attempt = _second_delivery_reference(store, key, monotonic() + DELIVERY_SECONDS)
    _assert_base_ride(session, document, f"{request}/{attempt}")


def _second_delivery_reference(
    store: DynamoStateStore, key: StateKey, deadline: float
) -> tuple[str, str]:
    header = store.get_strong(key)
    if header and header.attributes.get("fiscalStatus") == "AUTHORIZED":
        deliveries = StateRange(key.partition_key, "DELIVERY#", "DELIVERY#~")
        sent = next(
            (
                row.attributes
                for row in store.query_strong(deliveries, limit=10).items
                if row.attributes.get("status") == "SENT" and row.attributes.get("authorized")
            ),
            None,
        )
        if sent is not None:
            request = sent.get("deliveryRequestId")
            attempt = sent.get("deliveryAttemptId")
            assert isinstance(request, str) and isinstance(attempt, str)
            return request, attempt
    if monotonic() >= deadline:
        pytest.fail("Second synthetic invoice did not reach AUTHORIZED and SENT in dev")
    Event().wait(POLL_SECONDS)
    return _second_delivery_reference(store, key, deadline)


def _assert_base_ride(session: Session, document: str, delivery: str) -> None:
    account = session.client("sts").get_caller_identity()["Account"]
    storage = session.client("s3")
    bucket = f"invoicing-dev-fiscal-{account}-us-east-1"
    request, attempt = delivery.split("/")
    prefix = f"deliveries/CERTIFICATION/{document}/{request}"
    with storage.get_object(Bucket=bucket, Key=f"{prefix}/{attempt}.attempt.json")["Body"] as body:
        evidence = loads(body.read())
    assert evidence.get("provider") == "SIMULATOR"
    target = AdmissionTarget(SECOND_ISSUER, FiscalEnvironment.CERTIFICATION)
    artifact = ride_key(DocumentProgress(target, document, 1), authorized=True)
    with storage.get_object(Bucket=bucket, Key=f"{artifact}.template.json")["Body"] as body:
        assert loads(body.read()) == {}
    attachment = next(
        (entry for entry in evidence["attachments"] if entry.get("key") == artifact), None
    )
    assert attachment is not None and isinstance(attachment.get("versionId"), str)
    with storage.get_object(Bucket=bucket, Key=artifact, VersionId=attachment["versionId"])[
        "Body"
    ] as body:
        assert body.read(5) == b"%PDF-"


def _assert_mapper_idle(session: Session, start: datetime, end: datetime) -> None:
    Event().wait(max(0, (end - datetime.now(UTC)).total_seconds()) + METRIC_SETTLE_SECONDS)
    metrics = session.client("cloudwatch").get_metric_statistics(
        Namespace="AWS/Lambda",
        MetricName="Invocations",
        Dimensions=[
            {"Name": "FunctionName", "Value": MAPPER_FUNCTION},
            {"Name": "Resource", "Value": f"{MAPPER_FUNCTION}:active"},
        ],
        StartTime=start,
        EndTime=end,
        Period=60,
        Statistics=["Sum"],
    )
    assert sum(point["Sum"] for point in metrics["Datapoints"]) == 0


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
