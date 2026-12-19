from datetime import datetime
from hashlib import sha256
from json import loads
from os import environ
from zoneinfo import ZoneInfo

import httpx

from invoicing.application.admission.admission_records import (
    batch_reference_key,
    business_key,
    document_header_key,
)
from invoicing.domain.access_key import AccessKey
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.services.reception_status import ReceptionStatus
from invoicing.ports.state.state_range import StateRange
from tests.acceptance.test_sign_invoice import PAYLOAD
from tests.integration.batch_load import LoadRun
from tests.integration.dev_batch import DevBatch


def invoice(run: str, started: datetime, establishment: str, sequence: int) -> dict[str, JsonValue]:
    return {
        **PAYLOAD,
        "externalId": f"{run}-{establishment}-{sequence}",
        "estab": establishment,
        "secuencial": f"{sequence:09d}",
        "fechaEmision": started.astimezone(ZoneInfo("America/Guayaquil")).strftime("%d/%m/%Y"),
    }


def submit(
    dev: DevBatch, client: httpx.Client, resource: str, payload: dict[str, JsonValue]
) -> str:
    transport = payload["batchExternalId" if resource == "batches" else "externalId"]
    credential = environ["INVOICING_DEV_SECOND_CLIENT_TOKEN"]
    accepted = client.post(
        f"/v1/issuers/{dev.scope.issuer_id}/{resource}",
        headers={"Authorization": f"Bearer {credential}", "Idempotency-Key": str(transport)},
        json=payload,
    )
    if accepted.status_code != 202 or accepted.headers.get("Idempotent-Replay") == "true":
        raise ValueError(f"Expected a fresh admission, got HTTP {accepted.status_code}")
    return str(accepted.json()["id"])


def reference(dev: DevBatch, external: str, *, batch: bool = False) -> str:
    key = batch_reference_key if batch else business_key
    owner = dev.store.get_strong(key(dev.scope.target, external))
    if not owner or not isinstance(identifier := owner.attributes.get("resourceId"), str):
        raise ValueError("Missing business reference")
    return identifier


def receipt(
    dev: DevBatch, identifier: str, expected: tuple[LoadRun, int] | None = None
) -> tuple[datetime, datetime, str]:
    key = document_header_key(identifier)
    header = dev.store.get_strong(key)
    if not header or header.attributes["fiscalStatus"] != FiscalStatus.AUTHORIZED:
        raise ValueError("Expected an authorized synthetic document")
    attempts = dev.store.query_strong(
        StateRange(key.partition_key, "ATTEMPT#", "ATTEMPT#~"), limit=100
    )
    if attempts.next_sort_key is not None:
        raise ValueError("Incomplete attempt history")
    access = str(header.attributes["accessKey"])
    if expected:
        validate_series(dev, access, *expected)
    pairs = [
        _pair(dev, identifier, access, entry.key.sort_key.removeprefix("ATTEMPT#"))
        for entry in attempts.items
    ]
    (received,) = tuple(pair for pair in pairs if pair is not None)
    return received


def _pair(
    dev: DevBatch, identifier: str, access: str, attempt_id: str
) -> tuple[datetime, datetime, str] | None:
    prefix = f"attempts/{dev.scope.environment}/{dev.scope.issuer_id}/{access}/{attempt_id}"
    sent = dev.objects.get(f"{prefix}.request.json")
    observed = dev.objects.get(f"{prefix}.result.json")
    if not sent or not observed:
        raise ValueError("Incomplete evidence")
    request, outcome = loads(sent.content), loads(observed.content)
    if (
        request["documentId"] != identifier
        or request["accessKey"] != access
        or request["attemptId"] != attempt_id
        or outcome["attemptId"] != attempt_id
    ):
        raise ValueError("Mismatched evidence")
    if ReceptionStatus(outcome["outcome"]) != ReceptionStatus.RECEIVED:
        return None
    return (
        datetime.fromisoformat(request["createdAt"]),
        datetime.fromisoformat(outcome["recordedAt"]),
        sha256(access.encode()).hexdigest(),
    )


def throughput(start: datetime, finish: datetime, documents: int) -> float:
    duration = (finish - start).total_seconds()
    if duration <= 0:
        raise ValueError("Invalid measurement window")
    return documents / duration


def validate_series(dev: DevBatch, access: str, config: LoadRun, position: int) -> None:
    observed = AccessKey.decode(access)
    offset, index = divmod(position - 1, len(config.series))
    if (
        observed.issue_date.strftime("%d/%m/%Y"),
        observed.fiscal_environment,
        observed.issuer_tax_id,
        observed.document_type,
        observed.establishment,
        observed.emission_point,
        observed.sequential,
    ) != (
        config.date,
        dev.scope.environment.sri_code,
        dev.scope.issuer_ruc,
        "01",
        config.series[index],
        "001",
        f"{config.first + offset:09d}",
    ):
        raise ValueError("Unexpected fiscal series")
