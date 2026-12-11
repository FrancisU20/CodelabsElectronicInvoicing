from collections.abc import Callable
from functools import cache
from json import loads

from invoicing.adapters.email.email_event_handler import EmailEventHandler
from invoicing.adapters.email.kms_recipient_encryption import KmsRecipientEncryption
from invoicing.adapters.email.simulated_email_sender import SimulatedEmailSender
from invoicing.adapters.email.ssm_email_control import SsmEmailControl
from invoicing.adapters.ride.invoice_ride import InvoiceRide
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.composition.intent_batch import consume
from invoicing.composition.outbox import outbox
from invoicing.composition.runtime import SIDE_EFFECT_CONFIG, Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.services.email_sender import EmailSender
from invoicing.ports.state.state_key import StateKey


def email_control(runtime: Runtime) -> SsmEmailControl:
    return SsmEmailControl(
        runtime.session.client("ssm"), runtime.settings["EMAIL_CONTROL"], runtime.clock
    )


def recipient_cipher(runtime: Runtime) -> RecipientCipher:
    encryption = KmsRecipientEncryption(
        runtime.session.client("kms"), runtime.settings["MAIL_DATA_KEY"]
    )
    return RecipientCipher(encryption, runtime.secret("RECIPIENT_HMAC_KEY"))


@cache
def _delivery() -> tuple[Runtime, DeliveryWorker]:
    runtime = Runtime()
    objects, cipher = runtime.objects(), recipient_cipher(runtime)
    factories: dict[EmailProvider, Callable[[], EmailSender]] = {}
    if runtime.dev:
        factories[EmailProvider.SIMULATOR] = lambda: SimulatedEmailSender(
            runtime.session.client("lambda", config=SIDE_EFFECT_CONFIG),
            runtime.settings["EMAIL_SIMULATOR_ARN"],
            runtime.settings["DEPLOYMENT_ACCOUNT"],
        )
    guard = GuardedEmailSender(
        runtime.store,
        email_control(runtime),
        SuppressionStore(runtime.store, cipher),
        factories,
        dev=runtime.dev,
        allowlist={},
        environment=runtime.environment,
        clock=runtime.clock,
        faults=runtime.faults,
    )
    journal = DeliveryJournal(objects, cipher)
    attempts = DeliveryAttemptIndex(runtime.store, cipher, runtime.observer)
    deliver = DeliverNotice(
        journal,
        guard,
        runtime.clock,
        runtime.observer,
        store=runtime.store,
        attempts=attempts,
        reputation=_reputation(runtime),
    )
    source = DeliverySource(runtime.store, objects, AdmissionJournal(objects), InvoiceRide())
    return runtime, DeliveryWorker(outbox(runtime), source, journal, deliver, runtime.clock)


def delivery_handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, worker = _delivery()

    def process(intent: OutboxIntent) -> OutboxEffectOutcome:
        key = StateKey(f"DOC#{intent.message.resource_id}", f"INTENT#{intent.message.intent_id}")
        operation = DeliveryOperation(intent.operation)
        return runtime.observer.timed(
            "DeliveryLatency",
            lambda: worker.process(key, runtime.environment, intent.revision, operation),
        )

    return consume(runtime, event, process)


@cache
def _events() -> EmailEventHandler:
    runtime = Runtime()
    cipher = recipient_cipher(runtime)
    attempts = DeliveryAttemptIndex(runtime.store, cipher, runtime.observer)
    ingress = EmailIngress(
        runtime.environment,
        email_control(runtime),
        runtime.objects(),
        SuppressionStore(runtime.store, cipher),
        runtime.faults,
        clock=runtime.clock,
        reputation=_reputation(runtime),
    )
    return EmailEventHandler(
        ingress,
        attempts,
        runtime.environment,
        ses_topic=runtime.settings["SES_TOPIC_ARN"],
        brevo_secret=runtime.secret("BREVO_WEBHOOK_KEY"),
        dev=runtime.dev,
    )


def _reputation(runtime: Runtime) -> MailReputation:
    return MailReputation(
        runtime.store,
        runtime.environment,
        runtime.clock,
        runtime.observer.increment,
        runtime.faults,
    )


def events_handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    if isinstance(event, dict) and "Records" in event:
        _events().ses(event)
        return {}
    match event:
        case {"body": str(body), "headers": dict(headers)}:
            supplied = headers.get("x-invoicing-webhook-key")
            if not isinstance(supplied, str):
                return {"statusCode": 403}
            try:
                _events().brevo(loads(body), supplied.encode())
            except ValueError:
                return {"statusCode": 400}
            return {"statusCode": 204}
        case _:
            return {"statusCode": 400}
