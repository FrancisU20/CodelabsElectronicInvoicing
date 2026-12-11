from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.certificate_scope import CertificateScope


class MemoryCertificateStore:
    def __init__(self) -> None:
        self.material: dict[CertificateScope, CertificateMaterial] = {}
        self.accesses: list[CertificateScope] = []

    def read(self, scope: CertificateScope) -> CertificateMaterial:
        self.accesses.append(scope)
        material = self.material.get(scope)
        if material is None:
            raise SigningError(SigningErrorCode.CERTIFICATE_NOT_ACTIVE)
        return material
