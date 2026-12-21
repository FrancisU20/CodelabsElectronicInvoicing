from hashlib import sha256
from json import dumps, loads
from unittest.mock import Mock, patch

import httpx
import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.email.brevo_email_sender import BrevoEmailSender
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.restore.pilot_binding import PILOT_IDENTITY, PILOT_RUN
from invoicing.application.restore.switch_package import PILOT_GENERATION
from invoicing.application.templates.publisher_settings import PUBLISHER_ISSUER
from invoicing.composition import reactivate_issuer_mail
from invoicing.composition.brevo_reconcile import API_KEY_SETTING, _api_key
from invoicing.composition.dev_celcer import BULK_RECOVERY_GROUPS
from invoicing.composition.intent_batch import consume
from invoicing.composition.mail import _mail_senders
from invoicing.composition.production_pilot import (
    BREVO_PARAMETER,
    BREVO_SEND_KEY,
    PILOT_ISSUER,
    PILOT_READER,
    PILOT_STREAM,
    PREFIX,
    PRODUCTION,
    SES_CONFIGURATION,
    SES_SENDER,
    TABLE,
)
from invoicing.composition.runtime import Runtime
from invoicing.domain.states.intent_status import IntentStatus
from invoicing.ports.services.email_content import EmailContent
from invoicing.ports.services.email_send_request import EmailSendRequest
from invoicing.ports.services.email_send_status import EmailSendStatus
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.fakes.memory_object_store import MemoryObjectStore

pytestmark = pytest.mark.arch("§1.1 §9 §10.2")
ISSUER = "issuer-one"
ACCOUNT = "2" * 12
REGION = "us-east-1"


def _bindings(component: str) -> dict[str, str]:
    return {
        PILOT_ISSUER: ISSUER,
        PILOT_GENERATION: "8",
        PILOT_IDENTITY: "b" * 64,
        PILOT_RUN: "a" * 32,
        BULK_RECOVERY_GROUPS: dumps([sha256(ISSUER.encode()).hexdigest(), None, None, None]),
        "DEPLOYMENT_ENVIRONMENT": PRODUCTION,
        "FISCAL_ENVIRONMENT": FiscalEnvironment.PRODUCTION,
        "AWS_REGION": REGION,
        "DEPLOYMENT_ACCOUNT": ACCOUNT,
        "AWS_LAMBDA_FUNCTION_NAME": PREFIX + component,
        "STATE_TABLE": TABLE,
        "JOURNAL_BUCKET": f"{PREFIX}journal-{ACCOUNT}-{REGION}",
        "FISCAL_BUCKET": f"{PREFIX}fiscal-{ACCOUNT}-{REGION}",
    }


@pytest.mark.parametrize("stream", [False, True])
def test_pilot_checks_each_event_against_the_current_source_after_restore(stream: bool) -> None:
    component = "outbox-publisher" if stream else "authorization-poller"
    settings = _bindings(component)
    settings["STATE_TABLE"] += "-restore-" + "a" * 32
    source = f"arn:aws:sqs:{REGION}:{ACCOUNT}:{PREFIX}{component}"
    if stream:
        source = (
            f"arn:aws:dynamodb:{REGION}:{ACCOUNT}:table/{settings['STATE_TABLE']}/stream/"
            "2026-01-01T00:00:00.000"
        )
        settings[PILOT_STREAM] = source
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    runtime.require_sources([{"eventSourceARN": source}], stream=stream)
    with pytest.raises(ValueError, match="event source"):
        runtime.require_sources(
            [
                {"eventSourceARN": source},
                {"eventSourceARN": source.replace(TABLE, "invoicing-dev-celcer")},
            ],
            stream=stream,
        )


@pytest.mark.parametrize(
    "key,value",
    [
        ("FISCAL_ENVIRONMENT", "CERTIFICATION"),
        ("SRI_SIMULATOR_URL", "unexpected"),
        ("JOURNAL_BUCKET", "foreign"),
        ("DELIVERY_QUEUE", "foreign"),
        (PILOT_GENERATION, "08"),
        (PILOT_GENERATION, "9" * 39),
        (PILOT_RUN, "0" * 32),
        (PILOT_IDENTITY, ""),
        ("STATE_TABLE", TABLE + "-restore-" + "c" * 32),
    ],
)
def test_pilot_rejects_crossed_resources_before_io(key: str, value: str) -> None:
    with patch("invoicing.composition.runtime.Session") as session, pytest.raises(ValueError):
        Runtime(_bindings("delivery-worker") | {key: value})
    session.assert_not_called()


def test_pilot_loads_send_secret_only_when_fallback_is_selected() -> None:
    settings = _bindings("delivery-worker") | {
        BREVO_SEND_KEY: BREVO_PARAMETER,
        SES_CONFIGURATION: PREFIX + "delivery",
        SES_SENDER: "sender@example.invalid",
        PUBLISHER_ISSUER: ISSUER,
    }
    with (
        patch("invoicing.composition.runtime.Session"),
        patch.object(Runtime, "secret", return_value=b"fixture") as secret,
    ):
        factories, allowlist = _mail_senders(Runtime(settings), MemoryObjectStore())
        secret.assert_not_called()
        assert not allowlist and set(factories) == {EmailProvider.SES, EmailProvider.BREVO}
        assert isinstance(factories[EmailProvider.BREVO](), BrevoEmailSender)
        secret.assert_called_once_with(BREVO_SEND_KEY)


def test_pilot_balance_reads_the_same_parameter_and_rejects_a_foreign_path() -> None:
    settings = _bindings("brevo-reconciler") | {API_KEY_SETTING: BREVO_PARAMETER}
    with (
        patch("invoicing.composition.runtime.Session"),
        patch.object(Runtime, "secret", return_value=b"fixture") as secret,
    ):
        assert _api_key(Runtime(settings)) == "fixture"
        settings[API_KEY_SETTING] = "/invoicing/dev/email/brevo-api-key"
        with pytest.raises(ValueError, match="Brevo"):
            _api_key(Runtime(settings))
        secret.assert_called_once_with(API_KEY_SETTING)


def test_brevo_preserves_the_rendered_notice() -> None:
    content = EmailContent("Invoice", "<p>Notice</p>", "Notice")

    def accept(request: httpx.Request) -> httpx.Response:
        notice = loads(request.content)
        assert (notice["subject"], notice["htmlContent"], notice["textContent"]) == (
            content.subject,
            content.html,
            content.text,
        )
        return httpx.Response(201, json={"messageId": "fixture"})

    sender = BrevoEmailSender(
        MemoryObjectStore(),
        "sender@example.invalid",
        FiscalEnvironment.PRODUCTION,
        "fixture",
        transport=httpx.MockTransport(accept),
    )
    outcome = sender.send(
        EmailSendRequest("attempt", "recipient@example.invalid", (), content=content)
    )
    assert outcome.status == EmailSendStatus.ACCEPTED


@pytest.mark.parametrize(
    "stored_issuer", ["other", None, ISSUER], ids=["foreign", "missing", "mismatch"]
)
def test_pilot_retries_foreign_intent_without_blocking_its_neighbor(
    stored_issuer: str | None,
) -> None:
    settings = _bindings("authorization-poller")
    source = f"arn:aws:sqs:{REGION}:{ACCOUNT}:{settings['AWS_LAMBDA_FUNCTION_NAME']}"
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    messages = [
        {"issuerId": issuer, "intentId": issuer, "resourceId": issuer}
        for issuer in ("other", ISSUER)
    ]
    store = Mock()
    runtime.store = store
    runtime.observer = Mock()
    intents = [
        StateItem(
            StateKey("DOC#" + message["resourceId"], "INTENT#" + message["intentId"]),
            {
                **message,
                "issuerId": ISSUER if message["issuerId"] == ISSUER else stored_issuer,
                "state": IntentStatus.PUBLISHED,
                "revision": 1,
                "version": 1,
                "fiscalEnvironment": FiscalEnvironment.PRODUCTION,
            },
        )
        for message in messages
        if message["issuerId"] == ISSUER or stored_issuer is not None
    ]
    store.get_strong.side_effect = {intent.key: intent for intent in intents}.get
    process = Mock()
    process.return_value = OutboxEffectOutcome.APPLIED
    failures = consume(
        runtime,
        {
            "Records": [
                {"eventSourceARN": source, "messageId": message["issuerId"], "body": dumps(message)}
                for message in messages
            ]
        },
        process,
        visibility=Mock(),
    )
    assert failures == {"batchItemFailures": [{"itemIdentifier": "other"}]}
    process.assert_called_once()
    assert process.call_args.args[0].message.issuer_id == ISSUER
    store.get_strong.assert_called_once_with(StateKey("DOC#" + ISSUER, "INTENT#" + ISSUER))
    runtime.observer.increment.assert_called_once_with("IntentConsumerFailure")


@pytest.mark.parametrize("group", [None, 1])
def test_pilot_requires_its_original_recovery_group_before_io(group: int | None) -> None:
    settings = _bindings("delivery-worker")
    slots = loads(settings.pop(BULK_RECOVERY_GROUPS))
    if group is not None:
        slots[0], slots[group] = slots[group], slots[0]
        settings[BULK_RECOVERY_GROUPS] = dumps(slots)
    with patch("invoicing.composition.runtime.Session") as session, pytest.raises(ValueError):
        Runtime(settings)
    session.assert_not_called()


def test_mail_reactivation_rejects_another_issuer_before_reputation_access() -> None:
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(_bindings("reactivate-issuer-mail"))
    with (
        patch.object(reactivate_issuer_mail, "Runtime", return_value=runtime),
        patch.object(reactivate_issuer_mail, "MailReputation") as reputation,
        pytest.raises(ValueError, match="Unexpected pilot issuer"),
    ):
        reactivate_issuer_mail.handler({"issuerId": "other", "reason": "verified"}, None)
    reputation.assert_not_called()


@pytest.mark.arch("§7.4")
@pytest.mark.parametrize("restored", [False, True])
def test_pilot_write_checks_the_approved_table_and_generation_atomically(restored: bool) -> None:
    settings = _bindings("authorization-poller")
    if restored:
        settings["STATE_TABLE"] += "-restore-" + settings[PILOT_RUN]
    with patch("invoicing.composition.runtime.Session") as session:
        runtime = Runtime(settings)
        client = session.return_value.client.return_value
        client.exceptions.TransactionCanceledException = ClientError
        client.transact_write_items.side_effect = ClientError(
            {"CancellationReasons": [{"Code": "None"}, {"Code": "ConditionalCheckFailed"}]},
            "TransactWriteItems",
        )
        with pytest.raises(RuntimeError, match="Unverified pilot writer"):
            runtime.store.transact((StatePut(StateItem(StateKey("DOC#test", "HEADER"), {})),))
    assert runtime.store.transaction_limit == 99 and not runtime.store.deferred_feed
    write, guard = client.transact_write_items.call_args.kwargs["TransactItems"]
    check = guard["ConditionCheck"]
    assert check["TableName"] == write["Put"]["TableName"] == settings["STATE_TABLE"]
    assert check["Key"] == {"PK": {"S": "RESTORE#CONTROL"}, "SK": {"S": "WRITER"}}
    assert dict(
        zip(
            check["ExpressionAttributeNames"].values(),
            check["ExpressionAttributeValues"].values(),
            strict=True,
        )
    ) == {
        "tableIdentity": {"S": settings[PILOT_IDENTITY]},
        "runId": {"S": settings[PILOT_RUN]},
        "workerGeneration": {"N": "8"},
        "enabled": {"BOOL": True},
        "applicationTable": {"S": settings["STATE_TABLE"]},
    }


def test_pilot_signer_accepts_truncated_reader_only_with_matching_arn() -> None:
    reader = "invoicing-production-stag-ScopedCertificateReaderCD-ABC123456789"
    settings = _bindings("signer") | {
        "CERTIFICATE_BUCKET": f"{PREFIX}certs-{ACCOUNT}-{REGION}",
        PILOT_READER: reader,
        "CERTIFICATE_ROLE": f"arn:aws:iam::{ACCOUNT}:role/{reader}",
    }
    with patch("invoicing.composition.runtime.Session"):
        Runtime(settings)
        with pytest.raises(ValueError, match="Invalid pilot resources"):
            Runtime(settings | {PILOT_READER: reader[:-1] + "X"})
        with pytest.raises(ValueError, match="Invalid pilot resources"):
            Runtime(settings | {"CERTIFICATE_ROLE": f"arn:aws:iam::111111111111:role/{reader}"})


@pytest.mark.parametrize(
    "component,client", [("api", "connector"), ("api", ""), ("delivery-worker", "connector")]
)
def test_invoice_pilot_requires_a_bound_api_before_io(component: str, client: str) -> None:
    settings = _bindings(component) | {
        PILOT_ISSUER: "codelabs",
        BULK_RECOVERY_GROUPS: dumps([sha256(b"codelabs").hexdigest(), None, None, None]),
        "PRODUCTION_PILOT_INVOICE_CLIENT": client,
        "PRODUCTION_PILOT_INVOICE_SERIES": "001-001",
    }
    with patch("invoicing.composition.runtime.Session") as session:
        if component == "api" and client:
            assert Runtime(settings).environment == FiscalEnvironment.PRODUCTION
            return
        with pytest.raises(ValueError, match="invoice binding"):
            Runtime(settings)
        session.assert_not_called()
