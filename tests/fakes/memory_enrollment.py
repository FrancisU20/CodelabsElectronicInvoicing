from invoicing.adapters.signing.registered_signature import confirms_pair
from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.certificate_scope import CertificateScope


class MemoryEnrollment:
    def __init__(self) -> None:
        self.uploads: dict[CertificateScope, bytes] = {}
        self.passwords: dict[CertificateScope, bytes] = {}

    def upload(self, scope: CertificateScope, content: bytes) -> None:
        if scope in self.uploads:
            raise ValueError("Existing certificate")
        self.uploads[scope] = content

    def password(self, scope: CertificateScope, password: str) -> None:
        if scope in self.passwords:
            raise ValueError("Existing password")
        self.passwords[scope] = password.encode()

    def confirm(self, scope: CertificateScope, fingerprint: str) -> None:
        if not confirms_pair(
            CertificateMaterial(self.uploads[scope], self.passwords[scope]), fingerprint
        ):
            raise ValueError("Invalid certificate")
