import json
import re

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.token_claims import TokenClaims
from invoicing.application.signing.certificate_lifecycle import CertificateLifecycle
from invoicing.application.signing.client_signing import ClientSigning
from invoicing.application.signing.custody_session import CustodySession
from invoicing.application.signing.signing_custody import SigningCustody
from invoicing.application.signing.signing_exchange import SigningExchange
from invoicing.domain.hashing.canonical_json import JsonValue, json_object
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_handler import NO_STORE, STATUS, _claims
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.certificate_enrollment import CertificateEnrollment
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.invoice_xml import InvoiceXml
from invoicing.ports.services.signature_validation import SignatureValidation
from invoicing.ports.services.signer_wire import decode_xml
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.write_conflict import WriteConflict

ADMIN = "invoicing/custody.manage"
CONNECT = "invoicing/signatures.write"
RESOURCE = "/v1/issuers/{issuerId}/"
ROUTES = {
    "Credentials": ("POST " + RESOURCE + "signing-credentials/{operation}", ADMIN),
    "SigningRequests": ("GET " + RESOURCE + "signing-requests", CONNECT),
    "SigningDownload": ("GET " + RESOURCE + "signing-requests/{requestId}", CONNECT),
    "SigningComplete": ("POST " + RESOURCE + "signing-requests/{requestId}/complete", CONNECT),
}
PATH = re.compile(
    r"/v1/issuers/([A-Za-z0-9_-]{1,80})/(signing-credentials/[a-z]+|signing-requests(?:/([a-f0-9]{48})(?:/complete)?)?)"
)


class CustodyHandler:
    def __init__(
        self,
        environment: FiscalEnvironment,
        exchange: SigningExchange,
        enrollment: CertificateEnrollment,
        validation: SignatureValidation,
        *,
        renderer: InvoiceXml,
        observer: TransitionObserver,
    ) -> None:
        self._environment = environment
        self._exchange = exchange
        self._access = ClientAccess(exchange.store, exchange.clock)
        self._enrollment = enrollment
        self._validation = validation
        self._renderer = renderer
        self._observer = observer

    def handle(self, event: JsonValue) -> HttpResponse:
        try:
            return json_response(200, self._dispatch(event), NO_STORE)
        except AccessError as error:
            return json_response(STATUS[error.code], {"code": error.code}, NO_STORE)
        except (PreconditionFailed, WriteConflict):
            return json_response(409, {"code": "CUSTODY_CONFLICT"}, NO_STORE)
        except (ValueError, RecursionError):
            self._observer.increment("CustodyRejected")
            return json_response(400, {"code": "INVALID_CUSTODY_REQUEST"}, NO_STORE)

    def _authorize(self, event: JsonValue, issuer: str, permission: str) -> CustodySession:
        token = TokenClaims.read(_claims(event))
        token.require_scope(permission)
        self._access.authenticate(token, fresh=True)
        target = AdmissionTarget(issuer, self._environment)
        key = StateKey(f"CLIENT#{token.client_id}", f"CUSTODY#{self._environment}#{issuer}")
        grant = self._access.read_strong(key)
        if (
            grant is None
            or grant.attributes.get("permission") != permission
            or "disabledAt" in grant.attributes
        ):
            raise AccessError(AccessErrorCode.ISSUER_NOT_PERMITTED)
        return CustodySession(self._exchange.store, self._exchange.clock, target, token.client_id)

    def _dispatch(self, event: JsonValue) -> dict[str, JsonValue]:
        if not isinstance(event, dict):
            raise ValueError("Invalid event")
        match event:
            case {
                "version": "2.0",
                "rawPath": str(path),
                "requestContext": {"http": {"method": str(method)}},
            }:
                route = PATH.fullmatch(path)
            case _:
                raise ValueError("Invalid request")
        if route is None or event.get("isBase64Encoded"):
            raise ValueError("Invalid path")
        issuer, action, identifier = route.groups()
        admin = action.startswith("signing-credentials/")
        session = self._authorize(event, issuer, ADMIN if admin else CONNECT)
        connector = ClientSigning(session, self._exchange, self._validation, self._renderer)
        if method == "GET" and not admin:
            if identifier and not action.endswith("/complete"):
                return connector.download(identifier)
            if not identifier:
                return self._page(connector, event.get("rawQueryString", ""))
        body = event.get("body")
        if method != "POST" or not isinstance(body, str):
            raise ValueError("Invalid method")
        payload: JsonValue = json.loads(body, object_pairs_hook=json_object)
        if admin:
            return self._manage(session, action.split("/")[1], payload)
        match payload:
            case {"signedXml": str(signed), "sha256": str(digest)} if (
                action.endswith("/complete") and identifier
            ):
                connector.complete(identifier, decode_xml(signed), digest)
                return {"accepted": True}
        raise ValueError("Invalid response")

    def _page(self, connector: ClientSigning, query: JsonValue) -> dict[str, JsonValue]:
        cursor = (
            re.fullmatch(r"(?:cursor=([0-9]{12}-[a-f0-9]{48}))?", query)
            if isinstance(query, str)
            else None
        )
        if cursor is None:
            raise ValueError("Invalid cursor")
        return connector.page(cursor[1])

    def _manage(
        self, session: CustodySession, action: str, payload: JsonValue
    ) -> dict[str, JsonValue]:
        lifecycle = CertificateLifecycle(session, self._enrollment, self._validation)
        match action, payload:
            case "prepare", {"mode": str(mode), "certificateDer": str(der)}:
                return lifecycle.prepare(SigningCustody(mode), decode_xml(der))
            case "upload", {"version": str(version), "pkcs12": str(content)}:
                lifecycle.provision(version, decode_xml(content))
            case "password", {"version": str(version), "password": str(password)}:
                lifecycle.provision(version, password)
            case "activate", {"version": str(version), "proof": str(proof)}:
                lifecycle.activate(version, decode_xml(proof))
            case "pause" | "revoke", {"version": str(version)}:
                return lifecycle.restrict(action, version)
            case "reassign", {"requestId": str(identifier)} if re.fullmatch(
                "[a-f0-9]{48}", identifier
            ):
                return ClientSigning(
                    session, self._exchange, self._validation, self._renderer
                ).reassign(identifier)
            case _:
                raise ValueError("Invalid operation")
        return {"accepted": True}
