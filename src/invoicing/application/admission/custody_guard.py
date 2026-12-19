from hashlib import sha256
from re import fullmatch

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.signing.custody_policy import VERSION, CustodyPolicy
from invoicing.application.signing.custody_records import (
    ACTIVE,
    EXPIRES,
    FINGERPRINT,
    PAUSED,
    PUBLIC,
    SERIAL,
    STATUS,
    WAIT_SECONDS,
    number,
    profile_for,
    snapshot,
    text_field,
)
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_store import StateStore


def custody_guard(store: StateStore, scope: AdmissionScope, now: int) -> StateCheck:
    try:
        profile = profile_for(store, scope.target)
        fields = profile.attributes
        CertificateScope(scope.issuer_id, scope.environment, text_field(profile, SERIAL))
        fingerprint = text_field(profile, FINGERPRINT)
        if VERSION in fields:
            der = fields.get(PUBLIC)
            if (
                not isinstance(der, bytes)
                or sha256(der).hexdigest() != fingerprint
                or EXPIRES not in fields
            ):
                raise AdmissionError(UNAVAILABLE)
        if (
            CustodyPolicy.read(fields) != scope.custody
            or PAUSED in fields
            or fields.get("ruc") != scope.issuer_ruc
            or fields.get("activationGeneration") != scope.activation_generation
            or fields.get(STATUS) != ACTIVE
            or not fullmatch("[a-fA-F0-9]{64}", fingerprint)
        ):
            raise AdmissionError(UNAVAILABLE)
        if EXPIRES in fields and number(profile, EXPIRES) <= now:
            raise AdmissionError(UNAVAILABLE)
        if not scope.custody.managed and number(profile, "connectorSeenAt") <= now - WAIT_SECONDS:
            raise AdmissionError(UNAVAILABLE)
        return StateCheck(profile.key, (snapshot(profile),))
    except ValueError:
        raise AdmissionError(UNAVAILABLE) from None
