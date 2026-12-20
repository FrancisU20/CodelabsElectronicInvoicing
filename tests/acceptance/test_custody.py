import json
from dataclasses import replace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12

from invoicing.adapters.signing.registered_signature import RegisteredSignature
from invoicing.application.admission.custody_guard import custody_guard
from invoicing.application.signing.certificate_lifecycle import CertificateLifecycle
from invoicing.application.signing.custody_policy import MANAGED
from invoicing.application.signing.custody_records import SERIAL, text_field
from invoicing.application.signing.custody_session import CustodySession
from invoicing.application.signing.custody_watch import EXPIRING, monitor
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.custody_handler import ADMIN, CustodyHandler
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.services.signer_wire import encode_xml
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.acceptance.test_sign_invoice import PAYLOAD, SigningTestRig
from tests.fakes.memory_enrollment import MemoryEnrollment
from tests.fakes.signing_identity import generate_identity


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
        self.storage = MemoryEnrollment()
        self.lifecycle = CertificateLifecycle(self.session, self.storage, RegisteredSignature())
        self.rotate()

    def rotate(self) -> None:
        self.material, self.fingerprint = generate_identity()
        private, certificate, _chain = pkcs12.load_key_and_certificates(
            self.material.pkcs12, self.material.password
        )
        assert isinstance(private, rsa.RSAPrivateKey) and isinstance(certificate, x509.Certificate)
        self.der = certificate.public_bytes(serialization.Encoding.DER)

    def approve(self, name: str) -> None:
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
                            "mode": MANAGED,
                        },
                    )
                ),
            )
        )

    def enroll(self) -> str:
        self.approve("CERT#" + self.fingerprint)
        version = str(self.lifecycle.prepare(self.der)["version"])
        self.lifecycle.provision(version, self.material.pkcs12)
        self.lifecycle.provision(version, self.material.password.decode())
        return version


@pytest.fixture
def custody() -> CustodyRig:
    return CustodyRig()


@pytest.mark.arch("§9")
def test_management_requires_separate_grants_and_fresh_scope(custody: CustodyRig) -> None:
    session = custody.session
    handler = CustodyHandler(
        SCOPE.environment,
        session.store,
        session.clock,
        enrollment=custody.storage,
        validation=RegisteredSignature(),
        observer=custody.series.observer,
    )
    session.store.transact((StatePut(StateItem(StateKey("CLIENT#operator", "PROFILE"), {})),))
    claims: dict[str, JsonValue] = {
        "client_id": "operator",
        "token_use": "access",
        "iat": session.now,
        "exp": session.now + 300,
        "scope": "invoicing/documents.write",
    }
    context: dict[str, JsonValue] = {
        "authorizer": {"jwt": {"claims": claims}},
        "http": {"method": "POST"},
    }

    def invoke(operation: str = "pause", body: str = '{"version":"v1"}') -> int:
        return handler.handle(
            {
                "version": "2.0",
                "rawPath": f"/v1/issuers/{SCOPE.issuer_id}/signing-credentials/{operation}",
                "requestContext": context,
                "body": body,
            }
        ).status_code

    assert invoke() == 403
    claims["scope"] = ADMIN
    assert invoke() == 403
    grant = StateKey("CLIENT#operator", f"CUSTODY#{SCOPE.environment}#{SCOPE.issuer_id}")
    session.store.transact((StatePut(StateItem(grant, {"permission": ADMIN})),))
    custody.approve("CERT#" + custody.fingerprint)
    certificate = {"certificateDer": encode_xml(custody.der)}
    assert invoke("prepare", json.dumps(certificate | {"mode": "CLIENT_MANAGED"})) == 400
    assert invoke("prepare", json.dumps(certificate)) == 200
    assert invoke("reassign") == 400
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
def test_renewal_requires_independent_approval_and_blocks_enrollment_replay(
    custody: CustodyRig,
) -> None:
    with pytest.raises(ValueError):
        custody.lifecycle.prepare(custody.der)
    version = custody.enroll()
    custody.lifecycle.activate(version)
    assert text_field(custody.session.profile(), SERIAL) == version
    with pytest.raises(ValueError):
        custody.lifecycle.activate(version)
    custody.lifecycle.restrict("revoke", version)
    with pytest.raises(PreconditionFailed):
        custody.lifecycle.activate(custody.enroll())


@pytest.mark.arch("§9")
def test_renewal_preserves_the_existing_custody_version(custody: CustodyRig) -> None:
    custody.rig.patch_profile(StateChanges(assign={"signingCustody": MANAGED, "custodyVersion": 3}))
    version = custody.enroll()
    custody.lifecycle.activate(version)
    profile = custody.session.profile().attributes
    assert profile["custodyVersion"] == 3 and profile[SERIAL] == version


@pytest.mark.arch("§9")
def test_expiring_certificate_is_still_monitored(custody: CustodyRig) -> None:
    custody.lifecycle.activate(custody.enroll())
    expiry = custody.session.profile().attributes["certificateExpiresAt"]
    assert type(expiry) is int
    monitor(custody.series.state, SCOPE.environment, expiry, custody.series.observer)
    assert EXPIRING in custody.series.observer.metrics


@pytest.mark.arch("§9")
def test_legacy_uppercase_fingerprint_cannot_be_reactivated_after_revocation(
    custody: CustodyRig,
) -> None:
    custody.rig.patch_profile(
        StateChanges(assign={"activeCertificateFingerprint": custody.fingerprint.upper()})
    )
    custody.lifecycle.restrict("revoke", "v1")
    with pytest.raises(PreconditionFailed):
        custody.lifecycle.activate(custody.enroll())


@pytest.mark.arch("§4.1 §9")
def test_admission_rejects_invalid_legacy_fingerprint(custody: CustodyRig) -> None:
    custody.rig.patch_profile(StateChanges(assign={"activeCertificateFingerprint": "x"}))
    scope = replace(SCOPE, enforce_profile=True)
    assert (
        custody.series.invoice.post(scope, "invalid-profile", json.dumps(PAYLOAD)).status_code
        == 503
    )
