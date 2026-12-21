from functools import cache

from invoicing.adapters.signing.aws_certificate_store import AwsCertificateStore
from invoicing.adapters.signing.registered_signature import confirms_pair
from invoicing.adapters.signing.scoped_xml_signer import ScopedXmlSigner
from invoicing.adapters.signing.sri_invoice_xml import SriInvoiceXml
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.admission.invoice_size_limits import LAMBDA_SYNC_BYTES
from invoicing.application.signing.custody_policy import MANAGED, MODE
from invoicing.application.signing.custody_records import FINGERPRINT, custody_key, number
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.composition.production_pilot import PILOT_ISSUER
from invoicing.composition.runtime import Runtime
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.handlers.signer_handler import SignerHandler
from invoicing.ports.services.certificate_scope import CertificateScope


@cache
def _certificates(runtime: Runtime) -> AwsCertificateStore:
    return AwsCertificateStore(
        runtime.session.client("sts"),
        runtime.settings["CERTIFICATE_ROLE"],
        runtime.settings["CERTIFICATE_BUCKET"],
        runtime.settings["AWS_REGION"],
    )


@cache
def _signer() -> tuple[Runtime, SignerHandler]:
    runtime = Runtime()
    return (
        runtime,
        SignerHandler(
            ScopedXmlSigner(
                runtime.store,
                _certificates(runtime),
                runtime.clock,
                SriInvoiceXml(),
                observer=runtime.observer,
            )
        ),
    )


def handler(event: JsonValue, context: object) -> dict[str, JsonValue]:
    runtime, signer = _signer()
    if (
        isinstance(event, dict)
        and "issuerId" in event
        and PILOT_ISSUER in runtime.settings
        and (
            event["issuerId"] != runtime.settings[PILOT_ISSUER]
            or event.get("fiscalEnvironment", runtime.environment) != runtime.environment
        )
    ):
        return {"code": SigningErrorCode.INVALID_INVOICE}
    match event:
        case {
            "confirmVersion": str(version),
            "issuerId": str(issuer),
            "fingerprint": str(fingerprint),
        }:
            try:
                scope = CertificateScope(issuer, runtime.environment, version)
                pending = runtime.store.get_strong(
                    custody_key(AdmissionTarget(issuer, runtime.environment), f"VERSION#{version}")
                )
                if (
                    pending is None
                    or pending.attributes.get(MODE) != MANAGED
                    or pending.attributes.get(FINGERPRINT) != fingerprint
                    or "activatedAt" in pending.attributes
                    or number(pending, "deadline") <= runtime.clock.now().timestamp()
                ):
                    return {"confirmed": False}
                return {"confirmed": confirms_pair(_certificates(runtime).read(scope), fingerprint)}
            except ValueError:
                return {"confirmed": False}
    response = signer.handle(event)
    if response.get("code") == SigningErrorCode.CERTIFICATE_NOT_ACTIVE:
        runtime.observer.increment("CertificateNotActive")
    if len(canonical_json_bytes(response)) > LAMBDA_SYNC_BYTES:
        return {"code": SigningErrorCode.INVALID_INVOICE}
    return response
