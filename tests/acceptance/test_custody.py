import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import timedelta
from hashlib import sha256

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.adapters.signing.registered_signature import RegisteredSignature
from invoicing.application.admission.admission_records import document_header_key
from invoicing.application.admission.custody_guard import custody_guard
from invoicing.application.outbox.outbox_effect_outcome import OutboxEffectOutcome
from invoicing.application.signing.certificate_lifecycle import CertificateLifecycle
from invoicing.application.signing.client_signing import ClientSigning
from invoicing.application.signing.custody_policy import CustodyPolicy
from invoicing.application.signing.custody_records import REQUEST, SERIAL, WAIT_SECONDS, text_field
from invoicing.application.signing.custody_session import CustodySession
from invoicing.application.signing.custody_watch import EXPIRING, OVERDUE, monitor
from invoicing.application.signing.signing_custody import SigningCustody
from invoicing.application.signing.signing_exchange import SigningExchange
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.handlers.custody_handler import ADMIN, CONNECT, CustodyHandler
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.signer_wire import decode_xml
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.write_conflict import WriteConflict
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.fakes.memory_enrollment import MemoryEnrollment
from tests.fakes.signing_identity import generate_identity

CLIENT = SigningCustody.CLIENT_MANAGED
MANAGED = SigningCustody.CODELABS_MANAGED


class CustodyRig:
    def __init__(self) -> None:
        self.rig = SigningTestRig(generate_identity())
        self.rig.patch_profile(
            StateChanges(assign={"activationGeneration": SCOPE.activation_generation})
        )
        self.series = self.rig.series
        self.session = CustodySession(
            self.series.state, self.series.clock, SCOPE.target, "administrator"
        )
        self.exchange = SigningExchange(self.series.state, self.series.objects, self.series.clock)
        self.storage = MemoryEnrollment()
        self.lifecycle = CertificateLifecycle(self.session, self.storage, RegisteredSignature())
        self.connector = ClientSigning(
            replace(self.session, actor="connector"),
            self.exchange,
            RegisteredSignature(),
            self.rig.xml,
        )
        self.rotate()

    def rotate(self) -> None:
        self.material, self.fingerprint = generate_identity()
        private, certificate, _chain = pkcs12.load_key_and_certificates(
            self.material.pkcs12, self.material.password
        )
        assert isinstance(private, rsa.RSAPrivateKey) and isinstance(certificate, x509.Certificate)
        self.private = private
        self.certificate = certificate
        self.der = certificate.public_bytes(serialization.Encoding.DER)

    def approve(self, name: str, mode: SigningCustody) -> None:
        key = StateKey(f"APPROVAL#{SCOPE.environment}#{SCOPE.issuer_id}", name)
        self.series.state.transact(
            (
                StatePut(
                    StateItem(
                        key,
                        {
                            "ruc": SCOPE.issuer_ruc,
                            "approved": True,
                            "validUntil": self.session.now + 600,
                            "mode": mode,
                        },
                    )
                ),
            )
        )

    def enroll(self, mode: SigningCustody) -> tuple[str, bytes]:
        self.approve("CERT#" + self.fingerprint, mode)
        prepared = self.lifecycle.prepare(mode, self.der)
        version = str(prepared["version"])
        proof = self.private.sign(
            decode_xml(str(prepared["challenge"])), padding.PKCS1v15(), hashes.SHA256()
        )
        if mode == MANAGED:
            self.lifecycle.provision(version, self.material.pkcs12)
            self.lifecycle.provision(version, self.material.password.decode())
        return version, proof

    def switch(self) -> str:
        pause = self.lifecycle.restrict("pause", "v1")
        self.approve("DRAIN#" + str(pause["pauseId"]), CLIENT)
        version, proof = self.enroll(CLIENT)
        self.lifecycle.activate(version, proof)
        return version

    def request(self) -> tuple[str, str]:
        self.switch()
        self.connector.page(None)
        scope = replace(SCOPE, custody=CustodyPolicy(CLIENT, 2), enforce_profile=True)
        reply = self.series.invoice.post(scope, "external-signing", json.dumps(PAYLOAD))
        assert reply.status_code == 202
        document = reply.headers["Location"].rsplit("/", 1)[-1]
        assert self.series.start(document) == OutboxEffectOutcome.APPLIED
        pending = next(
            key
            for key in self.series.intents(document)
            if self.series.attributes(key)["state"] == "PENDING"
        )
        assert self.series.outbox.publish_pending(pending, SCOPE.environment)
        assert self.series.process(pending) == OutboxEffectOutcome.APPLIED
        return document, str(self.series.attributes(document_header_key(document))[REQUEST])

    def sign(self, identifier: str) -> bytes:
        original = decode_xml(str(self.connector.download(identifier)["unsignedXml"]))
        return self.rig.xml.sign(original, self.private, self.certificate, self.series.clock.now())


@pytest.fixture
def custody() -> CustodyRig:
    return CustodyRig()


@pytest.mark.arch("§9")
def test_management_requires_separate_grants_and_fresh_scope(custody: CustodyRig) -> None:
    session = custody.session
    handler = CustodyHandler(
        SCOPE.environment,
        custody.exchange,
        custody.storage,
        RegisteredSignature(),
        renderer=custody.rig.xml,
        observer=custody.series.observer,
    )
    session.store.transact((StatePut(StateItem(StateKey("CLIENT#operator", "PROFILE"), {})),))
    claims: dict[str, JsonValue] = {
        "client_id": "operator",
        "token_use": "access",
        "iat": session.now,
        "exp": session.now + 300,
        "scope": CONNECT,
    }
    context: dict[str, JsonValue] = {
        "authorizer": {"jwt": {"claims": claims}},
        "http": {"method": "POST"},
    }

    def invoke() -> int:
        return handler.handle(
            {
                "version": "2.0",
                "rawPath": f"/v1/issuers/{SCOPE.issuer_id}/signing-credentials/pause",
                "requestContext": context,
                "body": '{"version":"v1"}',
            }
        ).status_code

    assert invoke() == 403
    claims["scope"] = ADMIN
    assert invoke() == 403
    grant = StateKey("CLIENT#operator", f"CUSTODY#{SCOPE.environment}#{SCOPE.issuer_id}")
    session.store.transact((StatePut(StateItem(grant, {"permission": ADMIN})),))
    assert invoke() == 200
    session.store.transact(
        (StatePut(StateItem(grant, {"permission": ADMIN, "disabledAt": session.now})),)
    )
    assert invoke() == 403


@pytest.mark.arch("§4.1 §9")
def test_pause_between_read_and_reservation_prevents_stale_write(custody: CustodyRig) -> None:
    guard = custody_guard(custody.session.store, SCOPE, custody.session.now)
    custody.lifecycle.restrict("pause", "v1")
    reservation = StateKey("DOC#synthetic", "HEADER")
    with pytest.raises(PreconditionFailed):
        custody.session.store.transact((guard, StatePut(StateItem(reservation, {}))))
    assert custody.session.store.get_strong(reservation) is None


@pytest.mark.arch("§9")
def test_renewal_requires_independent_approval_and_blocks_challenge_replay(
    custody: CustodyRig,
) -> None:
    with pytest.raises(ValueError):
        custody.lifecycle.prepare(MANAGED, custody.der)
    version, proof = custody.enroll(MANAGED)
    custody.lifecycle.activate(version, proof)
    assert text_field(custody.session.profile(), SERIAL) == version
    with pytest.raises(ValueError):
        custody.lifecycle.activate(version, proof)
    custody.lifecycle.restrict("revoke", version)
    with pytest.raises(PreconditionFailed):
        custody.lifecycle.activate(*custody.enroll(MANAGED))


@pytest.mark.arch("§9")
def test_switch_requires_possession_and_independent_drain_for_this_pause(
    custody: CustodyRig,
) -> None:
    custody.lifecycle.restrict("pause", "v1")
    version, proof = custody.enroll(CLIENT)
    with pytest.raises(ValueError):
        custody.lifecycle.provision(version, b"private")
    with pytest.raises(ValueError):
        custody.lifecycle.activate(version, b"invalid")
    with pytest.raises(ValueError):
        custody.lifecycle.activate(version, proof)
    assert not custody.storage.uploads and not custody.storage.passwords


@pytest.mark.arch("§7.2 §7.3 §9")
def test_client_signature_survives_write_conflict_and_concurrent_replay(
    custody: CustodyRig,
) -> None:
    document, identifier = custody.request()
    key = custody.rig.access_key(document)
    signed = custody.sign(identifier)
    previous = set(custody.series.intents(document))

    def submit(content: bytes) -> None:
        custody.connector.complete(identifier, content, sha256(content).hexdigest())

    custody.series.arm_write_conflicts(1)
    with pytest.raises(WriteConflict):
        submit(signed)
    with ThreadPoolExecutor(max_workers=2) as executor:
        tuple(executor.map(submit, (signed, signed)))
    with pytest.raises(PreconditionFailed):
        submit(signed + b" ")
    (resume,) = set(custody.series.intents(document)) - previous
    assert custody.series.outbox.publish_pending(resume, SCOPE.environment)
    assert custody.series.process(resume) == OutboxEffectOutcome.APPLIED
    assert (
        custody.series.attributes(document_header_key(document))["fiscalStatus"]
        == FiscalStatus.SIGNED
    )
    assert custody.rig.access_key(document) == key and not custody.rig.certificates.accesses
    assert custody.connector.page(None)["requests"] == []


@pytest.mark.arch("§9")
def test_revoked_response_requires_reassignment_and_preserves_original(custody: CustodyRig) -> None:
    _document, identifier = custody.request()
    original = custody.connector.download(identifier)
    signed = custody.sign(identifier)
    custody.lifecycle.restrict("revoke", text_field(custody.session.profile(), SERIAL))
    with pytest.raises(ValueError):
        custody.connector.complete(identifier, signed, sha256(signed).hexdigest())
    custody.rotate()
    custody.lifecycle.activate(*custody.enroll(CLIENT))
    replacement = str(custody.connector.reassign(identifier)[REQUEST])
    assert custody.connector.download(replacement) == original
    with pytest.raises(PreconditionFailed):
        custody.connector.download(identifier)
    with pytest.raises(ValueError):
        custody.connector.complete(replacement, signed, sha256(signed).hexdigest())


@pytest.mark.arch("§4.1 §9")
def test_offline_connector_refuses_new_admission_without_losing_pending_request(
    custody: CustodyRig,
) -> None:
    document, identifier = custody.request()
    custody.series.clock.advance(timedelta(seconds=WAIT_SECONDS))
    monitor(custody.session.store, SCOPE.environment, custody.session.now, custody.series.observer)
    assert {OVERDUE, EXPIRING} <= set(custody.series.observer.metrics)
    assert custody.connector.page(None)["requests"]
    scope = replace(SCOPE, custody=CustodyPolicy(CLIENT, 2), enforce_profile=True)
    reply = custody.series.invoice.post(
        scope, "next", json.dumps({**PAYLOAD, "externalId": "next", "secuencial": "000001043"})
    )
    assert reply.status_code == 503
    assert custody.series.attributes(document_header_key(document))[REQUEST] == identifier
    assert custody.connector.download(identifier)


@pytest.mark.arch("§9")
def test_legacy_uppercase_fingerprint_cannot_be_reactivated_after_revocation(
    custody: CustodyRig,
) -> None:
    custody.rig.patch_profile(
        StateChanges(assign={"activeCertificateFingerprint": custody.fingerprint.upper()})
    )
    custody.lifecycle.restrict("revoke", "v1")
    with pytest.raises(PreconditionFailed):
        custody.lifecycle.activate(*custody.enroll(MANAGED))


@pytest.mark.arch("§4.1 §9")
def test_admission_rejects_invalid_legacy_fingerprint(custody: CustodyRig) -> None:
    custody.rig.patch_profile(StateChanges(assign={"activeCertificateFingerprint": "x"}))
    scope = replace(SCOPE, enforce_profile=True)
    assert (
        custody.series.invoice.post(scope, "invalid-profile", json.dumps(PAYLOAD)).status_code
        == 503
    )
