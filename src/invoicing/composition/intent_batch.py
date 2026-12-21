from collections.abc import Callable
from hashlib import sha256
from json import loads
from secrets import randbelow

from aws_lambda_powertools import Logger

from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.intent_route import IntentRoute
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.messaging.message_visibility import MessageVisibility
from invoicing.ports.state.state_key import StateKey

LOGGER = Logger(service="invoicing")
SHORT_RETRY_RECEIVES = 2


def consume(
    runtime: Runtime,
    event: JsonValue,
    process: Callable[[OutboxIntent], OutboxEffectOutcome] | IntentRoute,
    *,
    visibility: MessageVisibility,
) -> dict[str, JsonValue]:
    route = process if isinstance(process, IntentRoute) else IntentRoute(process)
    match event:
        case {"Records": list(records)}:
            runtime.require_sources(records)
            failures: list[JsonValue] = [
                {"itemIdentifier": failure}
                for record in records
                if (failure := _record(runtime, record, route, visibility)) is not None
            ]
            return {"batchItemFailures": failures}
        case _:
            raise ValueError("Expected an SQS event")


def _record(
    runtime: Runtime,
    record: JsonValue,
    route: IntentRoute,
    visibility: MessageVisibility,
) -> str | None:
    match record:
        case {"messageId": str(identifier), "body": str(body)}:
            receive_count = _receive_count(record)
            fields: dict[str, JsonValue] = {
                "messageId": identifier,
                "intentIdHash": None,
                "operation": None,
                "ApproximateReceiveCount": receive_count,
            }
            try:
                outcome, acknowledged = _apply(runtime, loads(body), route, fields)
                if not acknowledged and _may_shorten(outcome, receive_count):
                    fields["visibilityDelayS"] = _postpone(record, visibility)
            except Exception as error:
                fields.update(
                    result=OutboxEffectOutcome.RETRY.value, error_type=type(error).__name__
                )
                LOGGER.warning("intent_consumer_failure", extra=fields)
                runtime.observer.increment("IntentConsumerFailure")
                return identifier
            fields["result"] = outcome.value
            LOGGER.info("intent_processed", extra=fields)
            return None if acknowledged else identifier
        case _:
            raise ValueError("Expected an SQS record")


def _may_shorten(outcome: OutboxEffectOutcome, receive_count: int | None) -> bool:
    limit = SHORT_RETRY_RECEIVES if outcome == OutboxEffectOutcome.RETRY else 1
    return receive_count is not None and receive_count <= limit


def _postpone(record: JsonValue, visibility: MessageVisibility) -> int:
    match record:
        case {"eventSourceARN": str(source), "receiptHandle": str(receipt_handle)}:
            seconds = 1 + randbelow(2)
            visibility.postpone(source, receipt_handle, seconds)
            return seconds
        case _:
            raise ValueError("Expected SQS visibility metadata")


def _receive_count(record: JsonValue) -> int | None:
    match record:
        case {"attributes": {"ApproximateReceiveCount": str(count)}} if (
            len(count) <= 10 and count.isascii() and count.isdecimal()
        ):
            return int(count)
        case _:
            return None


def _apply(
    runtime: Runtime,
    payload: JsonValue,
    route: IntentRoute,
    fields: dict[str, JsonValue],
) -> tuple[OutboxEffectOutcome, bool]:
    match payload:
        case {"issuerId": str(issuer), "resourceId": str(resource), "intentId": str(intent_id)}:
            runtime.require_issuer(issuer)
            key = route.key(resource, intent_id)
        case _:
            raise ValueError("Invalid intent message")
    fields["intentIdHash"] = sha256(intent_id.encode()).hexdigest()[:12]
    row = runtime.store.get_strong(key)
    intent = OutboxIntent.read(row, runtime.environment) if row is not None else None
    if intent is None or intent.message.issuer_id != issuer:
        return OutboxEffectOutcome.IGNORED, True
    fields["operation"] = intent.operation
    outcome = _process(runtime, intent, route.process)
    if outcome == OutboxEffectOutcome.PUBLICATION_PENDING:
        confirmed = _confirmed_publication(runtime, key, intent)
        if confirmed is None:
            return outcome, False
        intent = confirmed
        outcome = _process(runtime, intent, route.process)
    if outcome == OutboxEffectOutcome.PUBLICATION_PENDING:
        return outcome, False
    if outcome != OutboxEffectOutcome.RETRY:
        return outcome, True
    latest = runtime.store.get_strong(key)
    saved = OutboxIntent.read(latest, runtime.environment) if latest is not None else None
    return outcome, saved is not None and intent.retry_persisted(saved)


def _confirmed_publication(
    runtime: Runtime, key: StateKey, intent: OutboxIntent
) -> OutboxIntent | None:
    row = runtime.store.get_strong(key)
    confirmed = OutboxIntent.read(row, runtime.environment) if row is not None else None
    if (
        confirmed is not None
        and confirmed.state == IntentStatus.PUBLISHED
        and confirmed.message.issuer_id == intent.message.issuer_id
    ):
        return confirmed
    return None


def _process(
    runtime: Runtime, intent: OutboxIntent, process: Callable[[OutboxIntent], OutboxEffectOutcome]
) -> OutboxEffectOutcome:
    runtime.require_issuer(intent.message.issuer_id)
    outcome = process(intent)
    if outcome == OutboxEffectOutcome.PUBLICATION_PENDING:
        runtime.observer.increment("IntentPublicationPending")
    return outcome
