from functools import cache

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.adapters.signing.aws_enrollment import AwsEnrollment
from invoicing.adapters.signing.registered_signature import RegisteredSignature
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.signing.custody_watch import monitor
from invoicing.application.signing.signing_exchange import SigningExchange
from invoicing.composition.api import proxy_response
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.custody_handler import CustodyHandler
from invoicing.handlers.http_json import json_response
from invoicing.ports.objects.object_unavailable import ObjectUnavailable


@cache
def _custody() -> CustodyHandler:
    runtime = Runtime()
    settings = runtime.settings
    return CustodyHandler(
        runtime.environment,
        SigningExchange(runtime.store, runtime.objects(), runtime.clock),
        AwsEnrollment(
            runtime.session,
            settings["CERTIFICATE_BUCKET"],
            settings["CERTIFICATE_KEY"],
            settings["SIGNER_ARN"],
        ),
        RegisteredSignature(),
        renderer=SriInvoiceXml(),
        observer=runtime.observer,
    )


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    try:
        if event == {"operation": "custody-watch"}:
            runtime = Runtime()
            monitor(
                runtime.store,
                runtime.environment,
                int(runtime.clock.now().timestamp()),
                runtime.observer,
            )
            return {}
        return proxy_response(_custody().handle(event))
    except (ClientError, BotoCoreError, ObjectUnavailable):
        return proxy_response(
            json_response(503, {"code": "CUSTODY_UNAVAILABLE"}, {"Cache-Control": "no-store"})
        )
