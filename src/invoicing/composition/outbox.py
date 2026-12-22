from datetime import timedelta
from functools import cache
from typing import cast

from invoicing.adapters.sqs.fair_queue import FairQueue
from invoicing.adapters.sqs.sqs_client import SqsClient
from invoicing.application.feed.feed_projector import FeedProjector
from invoicing.application.feed.pending_feed import GROUP, PARTITION
from invoicing.application.outbox.outbox_intent import INTENT_PREFIX
from invoicing.application.outbox.outbox_publisher import OutboxPublisher
from invoicing.application.outbox.outbox_timing import OutboxTiming
from invoicing.composition.runtime import Runtime
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.ports.state.state_key import StateKey

CLAIM_SECONDS = 30
PUBLICATION_SECONDS = 360


def outbox(runtime: Runtime) -> OutboxPublisher:
    client = cast(SqsClient, runtime.session.client("sqs"))
    dispatch_queue = (
        "BULK_QUEUE"
        if runtime.settings.get("DISPATCH_LANE") == DispatchLane.BULK
        else "INTERACTIVE_QUEUE"
    )
    import_url = runtime.settings.get("IMPORT_QUEUE")
    bulk_url = runtime.settings.get("BULK_QUEUE")
    return OutboxPublisher(
        runtime.store,
        FairQueue(client, runtime.settings[dispatch_queue]),
        runtime.clock,
        OutboxTiming(timedelta(seconds=CLAIM_SECONDS), timedelta(seconds=PUBLICATION_SECONDS)),
        observer=runtime.observer,
        bulk_queue=FairQueue(client, bulk_url) if bulk_url else None,
        authorization_queue=FairQueue(client, runtime.settings["AUTHORIZATION_QUEUE"]),
        import_queue=FairQueue(client, import_url) if import_url else None,
        delivery_queue=FairQueue(client, runtime.settings["DELIVERY_QUEUE"]),
    )


@cache
def _publisher() -> tuple[Runtime, OutboxPublisher]:
    runtime = Runtime()
    return runtime, outbox(runtime)


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, publisher = _publisher()
    records = _records(event)
    runtime.require_sources(records, stream=True)
    projected: set[str] = set()
    results = [_publish(runtime, publisher, record, projected) for record in records]
    failures: list[JsonValue] = [
        {"itemIdentifier": failed} for failed in results if failed is not None
    ]
    return {"batchItemFailures": failures}


def _publish(
    runtime: Runtime, publisher: OutboxPublisher, record: JsonValue, projected: set[str]
) -> str | None:
    _observe(runtime, record)
    match record:
        case {
            "dynamodb": {
                "SequenceNumber": str(sequence),
                "Keys": {"PK": {"S": str(partition)}, "SK": {"S": str(sort)}},
            },
        }:
            key = StateKey(partition, sort)
            try:
                if sort.startswith(INTENT_PREFIX):
                    publisher.publish_pending(key, runtime.environment)
                if (
                    partition.startswith(PARTITION)
                    and sort.startswith(GROUP)
                    and isinstance(record, dict)
                    and record.get("eventName") == "INSERT"
                    and partition not in projected
                ):
                    published = FeedProjector(runtime.store, runtime.clock).project(
                        key, runtime.environment
                    )
                    if published:
                        projected.add(partition)
            except Exception:
                runtime.observer.increment("OutboxPublishFailed")
                return sequence
    return None


def _records(event: JsonValue) -> list[JsonValue]:
    match event:
        case {"Records": list(records)}:
            return records
        case _:
            raise ValueError("Expected a stream event")


_TRANSITION_METRICS = frozenset(
    {
        "CONFLICT",
        "GAP_DECISION_REQUIRED",
        "UNCERTAIN",
        "DEFERRED_QUOTA",
    }
)
_REJECTIONS = frozenset({FiscalStatus.RETURNED, FiscalStatus.NOT_AUTHORIZED})
_DOCUMENT_HEADER = {"S": "HEADER"}


_BULK_PROGRESS_STATES = frozenset({FiscalStatus.SRI_RECEIVED, FiscalStatus.RETURNED})
STREAM_METRIC_STATES = _TRANSITION_METRICS | _BULK_PROGRESS_STATES | _REJECTIONS


def _observe(runtime: Runtime, record: JsonValue) -> None:
    match record:
        case {"dynamodb": {"NewImage": dict(new), **stream}}:
            previous = stream.get("OldImage")
            old = previous if isinstance(previous, dict) else {}
            states = {
                str(entry["S"])
                for field in ("fiscalStatus", "status")
                if (entry := new.get(field)) != old.get(field)
                and isinstance(entry, dict)
                and isinstance(entry.get("S"), str)
            }
            if "batchId" in new and states.intersection(_BULK_PROGRESS_STATES):
                runtime.observer.increment("BulkFiscalProgress")
            keys = stream.get("Keys")
            document = isinstance(keys, dict) and keys.get("SK") == _DOCUMENT_HEADER
            reported = _TRANSITION_METRICS | _REJECTIONS if document else _TRANSITION_METRICS
            tuple(map(runtime.observer.increment, states & reported))
