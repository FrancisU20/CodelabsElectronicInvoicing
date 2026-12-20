from collections.abc import Callable
from functools import cache
from re import escape, fullmatch

from invoicing.adapters.signing.lambda_xml_signer import LambdaXmlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.adapters.sqs.sqs_message_visibility import SqsMessageVisibility
from invoicing.adapters.sri_soap.authorization_classifier import AuthorizationClassifier
from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth
from invoicing.adapters.sri_soap.soap_authorizer import AUTHORIZATION_PATH, SoapAuthorizer
from invoicing.adapters.sri_soap.soap_protocol import SRI_HOSTS
from invoicing.adapters.sri_soap.soap_receiver import RECEPTION_PATH, SoapReceiver
from invoicing.application.admission.admission_journal import AdmissionJournal
from invoicing.application.authorization.authorization_poller import AuthorizationPoller
from invoicing.application.authorization.authorization_settings import AuthorizationSettings
from invoicing.application.dispatch.attempt_journal import AttemptJournal
from invoicing.application.dispatch.dispatch_completion import DispatchCompletion
from invoicing.application.dispatch.dispatch_invoice import DispatchInvoice
from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS
from invoicing.application.dispatch.soap_limiter import SoapLimiter
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.outbox.outbox_intent import OutboxIntent
from invoicing.application.series.release_series_turn import ReleaseSeriesTurn
from invoicing.application.series.series_claims import SeriesClaims
from invoicing.application.series.series_turn_worker import SeriesTurnWorker
from invoicing.application.series.series_turns import SeriesTurns
from invoicing.application.signing.sign_invoice import SignInvoice
from invoicing.application.signing.signed_invoice_archive import SignedInvoiceArchive
from invoicing.composition.dev_celcer import DEV_CELCER, DISPATCHERS
from invoicing.composition.intent_batch import consume
from invoicing.composition.outbox import outbox
from invoicing.composition.runtime import SIDE_EFFECT_CONFIG, Runtime
from invoicing.domain.dispatch.dispatch_lane import DispatchLane
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.messaging.message_visibility import MessageVisibility
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_key import StateKey


def _destination(runtime: Runtime) -> tuple[str, DevDispatcherAuth | None]:
    if not runtime.dev:
        _require_dispatcher(runtime)
        return f"https://{SRI_HOSTS[runtime.environment]}", None
    url = runtime.settings["SRI_SIMULATOR_URL"]
    credentials = runtime.session.get_credentials()
    if credentials is None:
        raise ValueError("AWS credentials required for synthetic SOAP")
    auth = DevDispatcherAuth(url, runtime.settings["AWS_REGION"], credentials)
    return url.rstrip("/"), auth


def _require_dispatcher(runtime: Runtime) -> None:
    settings = runtime.settings
    deployment = settings["DEPLOYMENT_ENVIRONMENT"]
    fiscal = {
        DEV_CELCER: FiscalEnvironment.CERTIFICATION,
        "certification": FiscalEnvironment.CERTIFICATION,
        "production": FiscalEnvironment.PRODUCTION,
    }.get(deployment)
    table = f"invoicing-{deployment}"
    name = settings.get("AWS_LAMBDA_FUNCTION_NAME")
    if (
        runtime.environment != fiscal
        or not fullmatch(
            escape(table) + r"(?:-restore-[a-f0-9]{32})*", settings.get("STATE_TABLE", "")
        )
        or name not in {f"{table}-{component}" for component in DISPATCHERS}
        or "SRI_SIMULATOR_URL" in settings
    ):
        raise ValueError("Invalid fiscal dispatcher")


def _limits(runtime: Runtime) -> SoapLimiter:
    return SoapLimiter(runtime.store, runtime.clock, CERTIFICATION_LIMITS, runtime.observer)


def _release(runtime: Runtime) -> ReleaseSeriesTurn:
    return ReleaseSeriesTurn(runtime.store, runtime.clock, runtime.observer)


@cache
def _dispatch() -> tuple[Runtime, SeriesTurnWorker, SqsMessageVisibility]:
    runtime = Runtime()
    objects = runtime.objects()
    base, auth = _destination(runtime)
    turns = SeriesTurns(runtime.store, SeriesClaims(objects), runtime.clock, runtime.observer)
    journal = AttemptJournal(objects)
    limiter = _limits(runtime)
    completion = DispatchCompletion(
        runtime.store,
        journal,
        limiter,
        _release(runtime),
        clock=runtime.clock,
        observer=runtime.observer,
    )
    dispatch = DispatchInvoice(
        runtime.store,
        journal,
        limiter,
        SoapReceiver(runtime.environment, base + RECEPTION_PATH, auth=auth),
        completion=completion,
        clock=runtime.clock,
        observer=runtime.observer,
        faults=runtime.faults,
    )
    worker = SeriesTurnWorker(turns, outbox(runtime), _sign_invoice(runtime), dispatch)
    return runtime, worker, SqsMessageVisibility(runtime.session.client("sqs"))


def _sign_invoice(runtime: Runtime) -> SignInvoice:
    objects, renderer = runtime.objects(), SriInvoiceXml()
    signer = LambdaXmlSigner(
        runtime.session.client("lambda", config=SIDE_EFFECT_CONFIG), runtime.settings["SIGNER_ARN"]
    )
    return SignInvoice(
        runtime.store,
        AdmissionJournal(objects),
        renderer,
        signer,
        archive=SignedInvoiceArchive(objects, renderer),
        clock=runtime.clock,
        observer=runtime.observer,
        faults=runtime.faults,
    )


@cache
def _poller() -> tuple[Runtime, AuthorizationPoller, SqsMessageVisibility]:
    runtime = Runtime()
    base, auth = _destination(runtime)
    poller = AuthorizationPoller(
        runtime.store,
        outbox(runtime),
        runtime.objects(),
        SoapAuthorizer(runtime.environment, base + AUTHORIZATION_PATH, auth=auth),
        classifier=AuthorizationClassifier(),
        limiter=_limits(runtime),
        release=_release(runtime),
        clock=runtime.clock,
        observer=runtime.observer,
        settings=AuthorizationSettings(),
    )
    return runtime, poller, SqsMessageVisibility(runtime.session.client("sqs"))


def dispatch_handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, worker, visibility = _dispatch()
    lane = DispatchLane(runtime.settings["DISPATCH_LANE"])
    return _process(
        runtime,
        event,
        lambda key, revision: worker.process(key, runtime.environment, revision, lane=lane),
        "DispatchLatency",
        visibility=visibility,
    )


def authorization_handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, worker, visibility = _poller()
    return _process(
        runtime,
        event,
        lambda key, revision: worker.process(key, runtime.environment, revision),
        "AuthorizationLatency",
        visibility=visibility,
    )


def _process(
    runtime: Runtime,
    event: JsonValue,
    call: Callable[[StateKey, int], OutboxEffectOutcome],
    metric: str,
    *,
    visibility: MessageVisibility,
) -> dict[str, JsonValue]:
    def process(intent: OutboxIntent) -> OutboxEffectOutcome:
        key = StateKey(f"DOC#{intent.message.resource_id}", f"INTENT#{intent.message.intent_id}")
        return runtime.observer.timed(metric, lambda: call(key, intent.revision))

    return consume(runtime, event, process, visibility=visibility)
