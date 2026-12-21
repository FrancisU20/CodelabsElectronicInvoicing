from unittest.mock import Mock, patch
from uuid import UUID

import pytest

from invoicing.composition.intent_batch import consume
from invoicing.composition.outbox import handler
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.unit.adapters.test_rehearsal_writer import _settings

pytestmark = pytest.mark.arch("§7.4")
PREFIX = "invoicing-rehearsal-"
RUN = UUID(int=2).hex


def _destination(component: str) -> dict[str, str]:
    settings = _settings()
    settings["REHEARSAL_RUN"] = RUN
    settings["STATE_TABLE"] += "-restore-" + RUN
    settings["AWS_LAMBDA_FUNCTION_NAME"] = PREFIX + component
    return settings


def test_mixed_queue_batch_rejected_before_first_intent() -> None:
    settings = _destination("batch-importer")
    account = settings["DEPLOYMENT_ACCOUNT"]
    queue = f"{PREFIX}{RUN}-batch-importer"
    source = f"arn:aws:sqs:us-east-1:{account}:{queue}"
    settings["IMPORT_QUEUE"] = f"https://sqs.us-east-1.amazonaws.com/{account}/{queue}"
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    records: list[JsonValue] = [{"eventSourceARN": source}]
    runtime.require_sources(records)
    records.append({"eventSourceARN": source.replace("batch-importer", "issue-bulk")})
    with (
        patch("invoicing.composition.intent_batch._record") as process,
        pytest.raises(ValueError, match="event source"),
    ):
        consume(runtime, {"Records": records}, Mock(), visibility=Mock())
    process.assert_not_called()


def test_mixed_stream_batch_rejected_before_publication() -> None:
    settings = _destination("outbox-publisher")
    account = settings["DEPLOYMENT_ACCOUNT"]
    stream = (
        f"arn:aws:dynamodb:us-east-1:{account}:table/{settings['STATE_TABLE']}/stream/"
        "2026-12-19T12:00:00.000"
    )
    settings["REHEARSAL_STREAM"] = stream
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    records: list[JsonValue] = [{"eventSourceARN": stream}]
    runtime.require_sources(records, stream=True)
    records.append({"eventSourceARN": stream.replace(".000", ".001")})
    with (
        patch("invoicing.composition.outbox._publisher", return_value=(runtime, Mock())),
        patch("invoicing.composition.outbox._publish") as publish,
        pytest.raises(ValueError, match="event source"),
    ):
        handler({"Records": records}, None)
    publish.assert_not_called()


def test_ordinary_queue_cannot_be_bound_to_a_copy() -> None:
    settings = _destination("batch-importer")
    account = settings["DEPLOYMENT_ACCOUNT"]
    settings["IMPORT_QUEUE"] = (
        f"https://sqs.us-east-1.amazonaws.com/{account}/invoicing-dev-batch-importer"
    )
    with (
        patch("invoicing.composition.runtime.Session") as session,
        pytest.raises(ValueError, match="publication queues"),
    ):
        Runtime(settings)
    session.return_value.client.assert_not_called()
