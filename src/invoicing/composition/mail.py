from collections.abc import Callable
from contextvars import ContextVar
from functools import cache
from json import loads
from os import environ

from aws_lambda_powertools.utilities.typing import LambdaContext
from botocore.config import Config

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.email.brevo_email_sender import BrevoEmailSender
from invoicing.adapters.email.email_event_handler import EmailEventHandler
from invoicing.adapters.email.kms_recipient_encryption import KmsRecipientEncryption
from invoicing.adapters.email.ses_email_sender import SesEmailSender
from invoicing.adapters.email.signed_invoice_fields import signed_invoice_fields
from invoicing.adapters.email.simulated_email_sender import SimulatedEmailSender
from invoicing.adapters.email.ssm_email_control import SsmEmailControl
from invoicing.adapters.lambda_invoke.lambda_ride_generator import LambdaRideGenerator
from invoicing.adapters.sqs.sqs_message_visibility import SqsMessageVisibility
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.delivery.deliver_notice import DeliverNotice
from invoicing.application.delivery.delivery_attempt_index import DeliveryAttemptIndex
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.application.delivery.delivery_operation import DeliveryOperation
from invoicing.application.delivery.delivery_source import DeliverySource
from invoicing.application.delivery.delivery_worker import DeliveryWorker
from invoicing.application.delivery.dev_ses_settings import (
    DEV_SES_CONFIGURATION_SET,
    DEV_SES_PROFILE,
    DevSesSettings,
)
from invoicing.application.delivery.email_ingress import EmailIngress
from invoicing.application.delivery.email_provider import EmailProvider
from invoicing.application.delivery.guarded_email_sender import GuardedEmailSender
from invoicing.application.delivery.mail_reputation import MailReputation
from invoicing.application.delivery.notice_email_template import NoticeEmailTemplate
from invoicing.application.delivery.recipient_cipher import RecipientCipher
from invoicing.application.delivery.ride_request import RIDE_GENERATOR_ARN
from invoicing.application.delivery.suppression_store import SuppressionStore
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.templates.publisher_settings import PUBLISHER_ISSUER
from invoicing.application.templates.template_archive import TemplateArchive
from invoicing.application.templates.template_catalog import TemplateCatalog
from invoicing.application.templates.template_scope import TemplateScope
from invoicing.composition.dev_celcer import DEV_CELCER, PREFIX
from invoicing.composition.intent_batch import consume
from invoicing.composition.outbox import outbox
from invoicing.composition.production_pilot import (
    BREVO_PARAMETER,
    BREVO_SEND_KEY,
    PILOT_ISSUER,
    SES_CONFIGURATION,
    SES_SENDER,
)
from invoicing.composition.production_pilot import PREFIX as PRODUCTION_PREFIX
from invoicing.composition.runtime import SIDE_EFFECT_CONFIG, Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.objects.object_store import ObjectStore
from invoicing.ports.services.email_sender import EmailSender
from invoicing.ports.state.state_key import StateKey

RIDE_CONNECT_TIMEOUT_SECONDS = 2
RIDE_READ_TIMEOUT_SECONDS = 14
RIDE_RESPONSE_RESERVE_SECONDS = 3
RIDE_REQUIRED_MILLISECONDS = (
    RIDE_CONNECT_TIMEOUT_SECONDS + RIDE_READ_TIMEOUT_SECONDS + RIDE_RESPONSE_RESERVE_SECONDS
) * 1_000
DELIVERY_TIME_REMAINING: ContextVar[Callable[[], int] | None] = ContextVar(
    "delivery_time_remaining", default=None
)
TEMPLATE_LOOKUP_TIMEOUT_SECONDS = 1
TEMPLATE_LOOKUP_CONFIG = Config(
    connect_timeout=TEMPLATE_LOOKUP_TIMEOUT_SECONDS,
    read_timeout=TEMPLATE_LOOKUP_TIMEOUT_SECONDS,
    retries={"total_max_attempts": 1},
)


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
def _delivery() -> tuple[Runtime, DeliveryWorker, SqsMessageVisibility]:
    runtime = Runtime()
    objects, cipher = runtime.objects(), recipient_cipher(runtime)
    journal = DeliveryJournal(objects, cipher)
    catalog = (
        _template_catalog(runtime)
        if runtime.dev or _celcer_delivery(runtime) or PILOT_ISSUER in runtime.settings
        else None
    )
    source = DeliverySource(
        runtime.store, objects, AdmissionJournal(objects), _ride_generator(runtime), catalog
    )
    email_template = (
        NoticeEmailTemplate(
            catalog,
            TemplateArchive(objects),
            journal,
            lambda notice: signed_invoice_fields(
                source.signed_content(notice.progress), authorized=notice.authorized
            ),
        )
        if catalog is not None
        else None
    )
    deliver = DeliverNotice(
        journal,
        _delivery_guard(runtime, objects, cipher),
        runtime.clock,
        runtime.observer,
        store=runtime.store,
        attempts=DeliveryAttemptIndex(runtime.store, cipher, runtime.observer),
        reputation=_reputation(runtime),
        email_template=email_template,
    )
    worker = DeliveryWorker(outbox(runtime), source, journal, deliver, runtime.clock)
    return runtime, worker, SqsMessageVisibility(runtime.session.client("sqs"))


def _template_catalog(runtime: Runtime) -> TemplateCatalog:
    scope = None
    if _celcer_delivery(runtime) or PILOT_ISSUER in runtime.settings:
        scope = TemplateScope(runtime.environment, runtime.settings[PUBLISHER_ISSUER])
    client = runtime.session.client("dynamodb", config=TEMPLATE_LOOKUP_CONFIG)
    store = DynamoStateStore(client, runtime.state_target, metric=runtime.observer.increment)
    return TemplateCatalog(store, read_scope=scope)


def _delivery_guard(
    runtime: Runtime, objects: ObjectStore, cipher: RecipientCipher
) -> GuardedEmailSender:
    factories, allowlist = _mail_senders(runtime, objects)
    return GuardedEmailSender(
        runtime.store,
        email_control(runtime),
        SuppressionStore(runtime.store, cipher),
        factories,
        dev=runtime.dev,
        allowlist=allowlist,
        pilot_issuer=runtime.settings.get(PILOT_ISSUER),
        environment=runtime.environment,
        clock=runtime.clock,
        faults=runtime.faults,
    )


def _ride_generator(runtime: Runtime) -> LambdaRideGenerator:
    client = runtime.session.client(
        "lambda",
        config=Config(
            connect_timeout=RIDE_CONNECT_TIMEOUT_SECONDS,
            read_timeout=RIDE_READ_TIMEOUT_SECONDS,
            retries={"total_max_attempts": 1},
        ),
    )
    return LambdaRideGenerator(client, runtime.settings[RIDE_GENERATOR_ARN], _has_ride_time)


def _has_ride_time() -> bool:
    remaining = DELIVERY_TIME_REMAINING.get()
    return remaining is None or remaining() >= RIDE_REQUIRED_MILLISECONDS


def _celcer_delivery(runtime: Runtime) -> bool:
    return (
        runtime.settings.get("DEPLOYMENT_ENVIRONMENT") == DEV_CELCER
        and DEV_SES_PROFILE in runtime.settings
    )


def _mail_senders(
    runtime: Runtime, objects: ObjectStore
) -> tuple[dict[EmailProvider, Callable[[], EmailSender]], dict[str, frozenset[str]]]:
    factories: dict[EmailProvider, Callable[[], EmailSender]] = {}
    if PILOT_ISSUER in runtime.settings:
        settings_map = runtime.settings
        if (
            settings_map[SES_CONFIGURATION] != PRODUCTION_PREFIX + "delivery"
            or settings_map[BREVO_SEND_KEY] != BREVO_PARAMETER
            or settings_map[PUBLISHER_ISSUER] != settings_map[PILOT_ISSUER]
        ):
            raise ValueError("Invalid pilot delivery binding")
        factories[EmailProvider.SES] = lambda: SesEmailSender(
            runtime.session.client("sesv2", config=SIDE_EFFECT_CONFIG),
            objects,
            settings_map[SES_SENDER],
            configuration_set=settings_map[SES_CONFIGURATION],
            environment=runtime.environment,
        )
        factories[EmailProvider.BREVO] = lambda: BrevoEmailSender(
            objects,
            settings_map[SES_SENDER],
            runtime.environment,
            runtime.secret(BREVO_SEND_KEY).decode(),
        )
        return factories, {}
    if runtime.dev:
        factories[EmailProvider.SIMULATOR] = lambda: SimulatedEmailSender(
            runtime.session.client("lambda", config=SIDE_EFFECT_CONFIG),
            runtime.settings["EMAIL_SIMULATOR_ARN"],
            runtime.settings["DEPLOYMENT_ACCOUNT"],
        )
    elif not _celcer_delivery(runtime):
        return {}, {}
    profile = runtime.settings.get(DEV_SES_PROFILE)
    settings = DevSesSettings.read(loads(profile)) if profile is not None else None
    if not runtime.dev and (
        settings is None
        or settings.single_issuer() != runtime.settings[PUBLISHER_ISSUER]
        or runtime.settings.get(DEV_SES_CONFIGURATION_SET) != PREFIX + "delivery"
    ):
        raise ValueError("Invalid Celcer email binding")
    if settings is None:
        return factories, {}
    factories[EmailProvider.SES] = lambda: SesEmailSender(
        runtime.session.client("sesv2", config=SIDE_EFFECT_CONFIG),
        objects,
        settings.sender,
        configuration_set=runtime.settings[DEV_SES_CONFIGURATION_SET],
        environment=runtime.environment,
        subject_prefix="[DEV] ",
    )
    return factories, settings.allowlist


def delivery_handler(event: JsonValue, context: LambdaContext) -> dict[str, JsonValue]:
    runtime, worker, visibility = _delivery()

    def process(intent: OutboxIntent) -> OutboxEffectOutcome:
        key = StateKey(f"DOC#{intent.message.resource_id}", f"INTENT#{intent.message.intent_id}")
        operation = DeliveryOperation(intent.operation)
        return runtime.observer.timed(
            "DeliveryLatency",
            lambda: worker.process(key, runtime.environment, intent.revision, operation),
        )

    token = DELIVERY_TIME_REMAINING.set(context.get_remaining_time_in_millis)
    try:
        return consume(runtime, event, process, visibility=visibility)
    finally:
        DELIVERY_TIME_REMAINING.reset(token)


def event_services(
    runtime: Runtime, cipher: RecipientCipher, control: SsmEmailControl
) -> tuple[EmailIngress, DeliveryAttemptIndex]:
    attempts = DeliveryAttemptIndex(runtime.store, cipher, runtime.observer)
    ingress = EmailIngress(
        runtime.environment,
        control,
        runtime.objects(),
        SuppressionStore(runtime.store, cipher),
        runtime.faults,
        clock=runtime.clock,
        reputation=_reputation(runtime),
    )
    return ingress, attempts


@cache
def _events() -> EmailEventHandler:
    runtime = Runtime()
    ingress, attempts = event_services(runtime, recipient_cipher(runtime), email_control(runtime))
    return EmailEventHandler(
        ingress,
        attempts,
        runtime.environment,
        ses_topic=runtime.settings["SES_TOPIC_ARN"],
        brevo_secret=None
        if runtime.settings["DEPLOYMENT_ENVIRONMENT"] == DEV_CELCER
        else runtime.secret("BREVO_WEBHOOK_KEY"),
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
            if PILOT_ISSUER in environ:
                return {"statusCode": 403}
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
