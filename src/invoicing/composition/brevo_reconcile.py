from botocore.exceptions import ClientError

from invoicing.adapters.email.brevo_account_balance import BrevoAccountBalance
from invoicing.adapters.email.brevo_events import BrevoEvents
from invoicing.application.delivery.brevo_poll import POLL_EVENT, BrevoPoll
from invoicing.application.delivery.brevo_reconciliation import BrevoReconciliation
from invoicing.application.delivery.delivery_journal import DeliveryJournal
from invoicing.composition.mail import email_control, event_services, recipient_cipher
from invoicing.composition.production_pilot import BREVO_PARAMETER, PILOT_ISSUER
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue

API_KEY_SETTING = "BREVO_API_KEY"


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime = Runtime()
    if not runtime.dev and PILOT_ISSUER not in runtime.settings:
        return {}
    if event == POLL_EVENT:
        if PILOT_ISSUER not in runtime.settings:
            raise ValueError("Event reports require the production pilot")
        control = email_control(runtime)
        cipher = recipient_cipher(runtime)
        ingress, attempts = event_services(runtime, cipher, control)
        BrevoPoll(
            issuer=runtime.settings[PILOT_ISSUER],
            store=runtime.store,
            clock=runtime.clock,
            journal=DeliveryJournal(runtime.objects(), cipher),
            attempts=attempts,
            control=control,
            reports=BrevoEvents(_api_key(runtime) or ""),
            ingress=ingress,
            metric=runtime.observer.increment,
        ).run()
        return {}
    provider = BrevoAccountBalance(_api_key(runtime))
    BrevoReconciliation(
        runtime.store, runtime.clock, provider, runtime.observer.increment, runtime.faults
    ).run()
    return {}


def _api_key(runtime: Runtime) -> str | None:
    if (
        PILOT_ISSUER in runtime.settings
        and runtime.settings.get(API_KEY_SETTING) != BREVO_PARAMETER
    ):
        raise ValueError("Invalid pilot Brevo balance binding")
    try:
        return runtime.secret(API_KEY_SETTING).decode()
    except ClientError as error:
        if error.response["Error"].get("Code") != "ParameterNotFound":
            raise
        return None
