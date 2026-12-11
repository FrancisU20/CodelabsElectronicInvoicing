from botocore.exceptions import ClientError

from invoicing.adapters.email.brevo_account_balance import BrevoAccountBalance
from invoicing.application.delivery.brevo_reconciliation import BrevoReconciliation
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue

API_KEY_SETTING = "BREVO_API_KEY"


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime = Runtime()
    if not runtime.dev:
        return {}
    provider = BrevoAccountBalance(_api_key(runtime))
    BrevoReconciliation(
        runtime.store, runtime.clock, provider, runtime.observer.increment, runtime.faults
    ).run()
    return {}


def _api_key(runtime: Runtime) -> str | None:
    try:
        return runtime.secret(API_KEY_SETTING).decode()
    except ClientError as error:
        if error.response["Error"].get("Code") != "ParameterNotFound":
            raise
        return None
