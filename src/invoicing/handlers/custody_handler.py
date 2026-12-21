import json
import re

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.security.access_error import AccessError
from invoicing.application.security.access_error_code import AccessErrorCode
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.security.token_claims import TokenClaims
from invoicing.application.signing.certificate_lifecycle import CertificateLifecycle
from invoicing.application.signing.custody_policy import MANAGED
from invoicing.application.signing.custody_session import CustodySession
from invoicing.domain.hashing.canonical_json import JsonValue, json_object
from invoicing.domain.states.transition_observer import TransitionObserver
from invoicing.handlers.http_json import json_response
from invoicing.handlers.http_response import HttpResponse
from invoicing.handlers.m2m_handler import NO_STORE, STATUS, _claims
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.certificate_enrollment import CertificateEnrollment
from invoicing.ports.services.clock import Clock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.services.signature_validation import SignatureValidation
from invoicing.ports.services.signer_wire import decode_xml
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_store import StateStore
from invoicing.ports.write_conflict import WriteConflict

ADMIN = "invoicing/custody.manage"
ROUTES = {
    "Credentials": ("POST /v1/issuers/{issuerId}/signing-credentials/{operation}", ADMIN),
}
PATH = re.compile(r"/v1/issuers/([A-Za-z0-9_-]{1,80})/signing-credentials/([a-z]+)")


class CustodyHandler:
    def __init__(
        self,
        environment: FiscalEnvironment,
        store: StateStore,
        clock: Clock,
        *,
        pilot_issuer: str | None = None,
        enrollment: CertificateEnrollment,
        validation: SignatureValidation,
        observer: TransitionObserver,
    ) -> None:
        self._environment = environment
        self._pilot_issuer = pilot_issuer
        self._store = store
        self._clock = clock
        self._access = ClientAccess(store, clock)
        self._enrollment = enrollment
        self._validation = validation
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

    def _authorize(self, event: JsonValue, issuer: str) -> CustodySession:
        token = TokenClaims.read(_claims(event))
        token.require_scope(ADMIN)
        self._access.authenticate(token, fresh=True)
        target = AdmissionTarget(issuer, self._environment)
        key = StateKey(f"CLIENT#{token.client_id}", f"CUSTODY#{self._environment}#{issuer}")
        grant = self._access.read_strong(key)
        if (
            (self._pilot_issuer is not None and issuer != self._pilot_issuer)
            or grant is None
            or grant.attributes.get("permission") != ADMIN
            or "disabledAt" in grant.attributes
        ):
            raise AccessError(AccessErrorCode.ISSUER_NOT_PERMITTED)
        return CustodySession(self._store, self._clock, target, token.client_id)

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
        issuer, action = route.groups()
        session = self._authorize(event, issuer)
        body = event.get("body")
        if method != "POST" or not isinstance(body, str):
            raise ValueError("Invalid method")
        payload: JsonValue = json.loads(body, object_pairs_hook=json_object)
        if not isinstance(payload, dict) or payload.get("mode", MANAGED) != MANAGED:
            raise ValueError("Invalid certificate administration request")
        return self._manage(session, action, payload)

    def _manage(
        self, session: CustodySession, action: str, payload: dict[str, JsonValue]
    ) -> dict[str, JsonValue]:
        lifecycle = CertificateLifecycle(session, self._enrollment, self._validation)
        match action, payload:
            case "prepare", {"certificateDer": str(der)}:
                return lifecycle.prepare(decode_xml(der))
            case "upload", {"version": str(version), "pkcs12": str(content)}:
                lifecycle.provision(version, decode_xml(content))
            case "password", {"version": str(version), "password": str(password)}:
                lifecycle.provision(version, password)
            case "activate", {"version": str(version)} if payload.get("proof", "") == "":
                lifecycle.activate(version)
            case "pause" | "revoke", {"version": str(version)}:
                return lifecycle.restrict(action, version)
            case _:
                raise ValueError("Invalid operation")
        return {"accepted": True}
