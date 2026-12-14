from functools import cache

from invoicing.adapters.signing.aws_certificate_store import AwsCertificateStore
from invoicing.adapters.signing.scoped_xml_signer import ScopedXmlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.invoice_size_limits import LAMBDA_SYNC_BYTES
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.handlers.signer_handler import SignerHandler


@cache
def _signer() -> tuple[Runtime, SignerHandler]:
    runtime = Runtime()
    certificate_store = AwsCertificateStore(
        runtime.session.client("sts"),
        runtime.settings["CERTIFICATE_ROLE"],
        runtime.settings["CERTIFICATE_BUCKET"],
        runtime.settings["AWS_REGION"],
    )
    return runtime, SignerHandler(
        ScopedXmlSigner(
            runtime.store,
            certificate_store,
            runtime.clock,
            SriInvoiceXml(),
            observer=runtime.observer,
        )
    )


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, signer = _signer()
    response = signer.handle(event)
    if response.get("code") == SigningErrorCode.CERTIFICATE_NOT_ACTIVE:
        runtime.observer.increment("CertificateNotActive")
    if len(canonical_json_bytes(response)) > LAMBDA_SYNC_BYTES:
        return {"code": SigningErrorCode.INVALID_INVOICE}
    return response
