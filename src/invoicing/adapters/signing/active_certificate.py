from __future__ import annotations

import re
from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.ports.services.certificate_scope import CertificateScope
from invoicing.ports.state.state_item import StateItem

ACTIVE_CERTIFICATE = "ACTIVE"


@dataclass(frozen=True, slots=True)
class ActiveCertificate:
    scope: CertificateScope
    fingerprint: str

    @classmethod
    def read(cls, profile: StateItem | None, target: AdmissionTarget) -> ActiveCertificate:
        fields = profile.attributes if profile is not None else {}
        match fields:
            case {
                "certificateStatus": status,
                "activeCertificateVersion": str(version),
                "activeCertificateFingerprint": str(fingerprint),
            } if status == ACTIVE_CERTIFICATE and re.fullmatch(r"[0-9a-fA-F]{64}", fingerprint):
                return cls(
                    CertificateScope(target.issuer_id, target.environment, version),
                    fingerprint.lower(),
                )
            case _:
                raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
