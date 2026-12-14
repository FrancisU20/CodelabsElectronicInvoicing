from hashlib import sha256
from json import dumps
from unittest.mock import Mock

import pytest

from invoicing.application.document_effects import INVOICE_OPERATION
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.intent_batch import consume
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_state_store import MemoryStateStore
from tests.fakes.recording_transition_observer import RecordingTransitionObserver

INTENT = StateKey("DOC#document", "INTENT#intent")
ENVIRONMENT = FiscalEnvironment.CERTIFICATION


@pytest.fixture
def runtime() -> Runtime:
    store = MemoryStateStore()
    _save_intent(store, 1)
    observer = RecordingTransitionObserver()
    return Mock(spec=Runtime, store=store, environment=ENVIRONMENT, observer=observer)


def _save_intent(store: MemoryStateStore, version: int) -> None:
    store.transact(
        (
            StatePut(
                StateItem(
                    INTENT,
                    {
                        "issuerId": "issuer",
                        "resourceId": "document",
                        "intentId": "intent",
                        "fiscalEnvironment": ENVIRONMENT,
                        "state": "PUBLISHED",
                        "revision": 1,
                        "version": version,
                    },
                )
            ),
        )
    )


def _batch(issuer: str = "issuer") -> dict[str, JsonValue]:
    body = dumps({"issuerId": issuer, "resourceId": "document", "intentId": "intent"})
    return {
        "Records": [
            {"messageId": "message", "body": body, "attributes": {"ApproximateReceiveCount": "2"}}
        ]
    }


@pytest.mark.arch("§8")
@pytest.mark.parametrize("version_changes", [False, True])
def test_consume_retries_if_progress_was_not_persisted(
    runtime: Runtime,
    version_changes: bool,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    logger = Mock()
    monkeypatch.setattr("invoicing.composition.intent_batch.LOGGER", logger)

    def retry(intent: OutboxIntent) -> OutboxEffectOutcome:
        if version_changes:
            assert isinstance(runtime.store, MemoryStateStore)
            _save_intent(runtime.store, 2)
        return OutboxEffectOutcome.RETRY

    expected = [] if version_changes else [{"itemIdentifier": "message"}]
    assert consume(runtime, _batch(), retry) == {"batchItemFailures": expected}
    logger.info.assert_called_once_with(
        "intent_processed",
        extra={
            "messageId": "message",
            "intentIdHash": sha256(b"intent").hexdigest()[:12],
            "operation": INVOICE_OPERATION,
            "ApproximateReceiveCount": 2,
            "result": "RETRY",
        },
    )


@pytest.mark.arch("§9")
def test_consume_ignores_a_message_from_another_issuer(runtime: Runtime) -> None:
    process = Mock()
    assert consume(runtime, _batch("other"), process) == {"batchItemFailures": []}
    process.assert_not_called()


@pytest.mark.arch("§8 §11")
def test_consume_reports_exception_as_a_batch_failure(runtime: Runtime) -> None:
    process = Mock(side_effect=RuntimeError("fixture"))
    assert consume(runtime, _batch(), process) == {
        "batchItemFailures": [{"itemIdentifier": "message"}],
    }
    assert isinstance(runtime.observer, RecordingTransitionObserver)
    assert runtime.observer.metrics == ["IntentConsumerFailure"]
