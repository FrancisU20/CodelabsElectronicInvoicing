from collections.abc import Callable
from json import loads

from aws_lambda_powertools import Logger

from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_key import StateKey

LOGGER = Logger(service="invoicing")


def consume(
    runtime: Runtime, event: JsonValue, process: Callable[[OutboxIntent], OutboxEffectOutcome]
) -> dict[str, JsonValue]:
    match event:
        case {"Records": list(records)}:
            failures: list[JsonValue] = [
                {"itemIdentifier": failure}
                for record in records
                if (failure := _record(runtime, record, process)) is not None
            ]
            return {"batchItemFailures": failures}
        case _:
            raise ValueError("Expected an SQS event")


def _record(
    runtime: Runtime, record: JsonValue, process: Callable[[OutboxIntent], OutboxEffectOutcome]
) -> str | None:
    match record:
        case {"messageId": str(identifier), "body": str(body)}:
            try:
                return None if _apply(runtime, loads(body), process) else identifier
            except Exception as error:
                LOGGER.warning("intent_consumer_failure", error_type=type(error).__name__)
                runtime.observer.increment("IntentConsumerFailure")
                return identifier
        case _:
            raise ValueError("Expected an SQS record")


def _apply(
    runtime: Runtime, payload: JsonValue, process: Callable[[OutboxIntent], OutboxEffectOutcome]
) -> bool:
    match payload:
        case {"issuerId": str(issuer), "resourceId": str(resource), "intentId": str(intent_id)}:
            key = StateKey(f"DOC#{resource}", f"INTENT#{intent_id}")
        case _:
            return False
    row = runtime.store.get_strong(key)
    intent = OutboxIntent.read(row, runtime.environment) if row is not None else None
    if intent is None or intent.message.issuer_id != issuer:
        return True
    if process(intent) != OutboxEffectOutcome.RETRY:
        return True
    latest = runtime.store.get_strong(key)
    saved = OutboxIntent.read(latest, runtime.environment) if latest is not None else None
    return saved is not None and saved.version != intent.version
