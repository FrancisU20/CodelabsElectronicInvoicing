from hashlib import sha256
from secrets import token_hex

from invoicing.application.admission.admission_writes import create
from invoicing.application.signing.custody_policy import MODE, VERSION, CustodyPolicy
from invoicing.application.signing.custody_records import (
    ACTIVE,
    EXPIRES,
    FINGERPRINT,
    PAUSED,
    PUBLIC,
    SERIAL,
    STATUS,
    TOKEN_BYTES,
    custody_key,
    number,
    snapshot,
    text_field,
)
from invoicing.application.signing.custody_session import CustodySession
from invoicing.application.signing.custody_watch import rotation
from invoicing.application.signing.signing_custody import SigningCustody
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.services.certificate_enrollment import CertificateEnrollment
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.services.signature_validation import SignatureValidation
from invoicing.ports.services.signer_wire import encode_xml
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_store import StateOperation
from invoicing.ports.state.state_value import StateValue

CHALLENGE_SECONDS = 600
MAX_CONTAINER = 65536
MAX_PUBLIC = 16384
MAX_PASSWORD = 4096
REVOKED = "REVOKED"


class CertificateLifecycle:
    def __init__(
        self,
        session: CustodySession,
        enrollment: CertificateEnrollment,
        validation: SignatureValidation,
    ) -> None:
        self._session = session
        self._enrollment = enrollment
        self._validation = validation

    def prepare(self, mode: SigningCustody, der: bytes) -> dict[str, JsonValue]:
        if not 0 < len(der) <= MAX_PUBLIC:
            raise ValueError("Invalid certificate length")
        session = self._session
        profile = session.profile()
        fingerprint = sha256(der).hexdigest()
        expiry = self._validation.expiration(der, session.clock.now())
        version = token_hex(TOKEN_BYTES)
        challenge = canonical_json_bytes(
            {
                "purpose": "invoicing-signing",
                "issuerId": session.target.issuer_id,
                "environment": session.target.environment,
                "mode": mode,
                "version": version,
                "fingerprint": fingerprint,
            }
        )
        pending = create(
            custody_key(session.target, f"VERSION#{version}"),
            {
                MODE: mode,
                PUBLIC: der,
                FINGERPRINT: fingerprint,
                EXPIRES: expiry,
                "actor": session.actor,
                "challenge": challenge,
                "deadline": session.now + CHALLENGE_SECONDS,
                "previous": profile.attributes.get(SERIAL),
                "previousStatus": profile.attributes.get(STATUS),
                "pause": profile.attributes.get(PAUSED),
                VERSION: CustodyPolicy.read(profile.attributes).version,
            },
        )
        session.store.transact(
            (
                session.approval(f"CERT#{fingerprint}", profile, mode),
                pending,
                session.event("PREPARE", version, fingerprint),
            )
        )
        return {"version": version, "challenge": encode_xml(challenge)}

    def _pending(self, version: str) -> StateItem:
        session = self._session
        pending = session.store.get_strong(custody_key(session.target, f"VERSION#{version}"))
        if (
            pending is None
            or pending.attributes.get("actor") != session.actor
            or "activatedAt" in pending.attributes
            or number(pending, "deadline") <= session.now
        ):
            raise ValueError("Unavailable challenge")
        return pending

    def _scope(self, version: str) -> CertificateScope:
        target = self._session.target
        return CertificateScope(target.issuer_id, target.environment, version)

    def provision(self, version: str, material: bytes | str) -> None:
        pending = self._pending(version)
        if text_field(pending, MODE) != SigningCustody.CODELABS_MANAGED:
            raise ValueError("Private material prohibited")
        scope = self._scope(version)
        if isinstance(material, bytes) and 0 < len(material) <= MAX_CONTAINER:
            self._enrollment.upload(scope, material)
            operation = "UPLOAD"
        elif isinstance(material, str) and 0 < len(material.encode()) <= MAX_PASSWORD:
            self._enrollment.password(scope, material)
            operation = "PASSWORD"
        else:
            raise ValueError("Invalid credential length")
        self._session.store.transact(
            (self._session.event(operation, version, text_field(pending, FINGERPRINT)),)
        )

    def activate(self, version: str, proof: bytes) -> None:
        session = self._session
        pending = self._pending(version)
        profile = session.profile()
        current = CustodyPolicy.read(profile.attributes)
        mode = SigningCustody(text_field(pending, MODE))
        fingerprint = text_field(pending, FINGERPRINT)
        if (
            pending.attributes["previous"] != profile.attributes.get(SERIAL)
            or pending.attributes["previousStatus"] != profile.attributes.get(STATUS)
            or pending.attributes["pause"] != profile.attributes.get(PAUSED)
            or number(pending, VERSION) != current.version
        ):
            raise ValueError("Stale enrollment")
        self._prove(pending, version, proof)
        checks: tuple[StateOperation, ...] = (
            StateCheck(
                custody_key(session.target, f"REVOKED#{fingerprint}"),
                (StateCondition(item_exists=False),),
            ),
            session.approval(f"CERT#{fingerprint}", profile, mode),
        )
        if current.mode != mode:
            pause = text_field(profile, PAUSED)
            checks += (session.approval(f"DRAIN#{pause}", profile, mode),)
        policy = CustodyPolicy(mode, current.version + int(current.mode != mode))
        fields: dict[str, StateValue] = {
            **policy.fields(),
            SERIAL: version,
            FINGERPRINT: fingerprint,
            STATUS: ACTIVE,
            PUBLIC: pending.attributes[PUBLIC],
            EXPIRES: number(pending, EXPIRES),
        }
        change = StateChanges(assign=fields, remove=frozenset({PAUSED, "connectorSeenAt"}))
        consume = StatePatch(
            pending.key,
            StateChanges(assign={"activatedAt": session.now}),
            (StateCondition(item_exists=True, absent=frozenset({"activatedAt"})),),
        )
        if number(pending, "deadline") <= session.now:
            raise ValueError("Challenge expired")
        session.store.transact(
            (
                *checks,
                *rotation(session.target.environment, profile, pending, version),
                consume,
                StatePatch(profile.key, change, (snapshot(profile),)),
                session.event("ACTIVATE", version, fingerprint),
            )
        )

    def _prove(self, pending: StateItem, version: str, proof: bytes) -> None:
        der, challenge = pending.attributes[PUBLIC], pending.attributes["challenge"]
        if not isinstance(der, bytes) or not isinstance(challenge, bytes):
            raise ValueError("Invalid pending certificate")
        self._validation.expiration(der, self._session.clock.now())
        if text_field(pending, MODE) == SigningCustody.CLIENT_MANAGED:
            self._validation.possession(der, challenge, proof)
            return
        self._enrollment.confirm(self._scope(version), text_field(pending, FINGERPRINT))

    def restrict(self, operation: str, version: str) -> dict[str, JsonValue]:
        session = self._session
        profile = session.profile()
        if version != profile.attributes.get(SERIAL, ""):
            raise ValueError("Stale certificate")
        pause = token_hex(TOKEN_BYTES)
        fields: dict[str, StateValue] = {PAUSED: pause}
        if operation == "revoke":
            fields[STATUS] = REVOKED
        elif operation != "pause":
            raise ValueError("Invalid operation")
        fingerprint = str(profile.attributes.get(FINGERPRINT, "")).lower()
        blocks = (
            (create(custody_key(session.target, f"REVOKED#{fingerprint}"), {"at": session.now}),)
            if operation == "revoke"
            else ()
        )
        session.store.transact(
            (
                *blocks,
                StatePatch(profile.key, StateChanges(assign=fields), (snapshot(profile),)),
                session.event(operation.upper(), version, fingerprint),
            )
        )
        return {"pauseId": pause}
