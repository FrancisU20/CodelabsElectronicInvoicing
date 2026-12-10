from typing import Protocol

from invoicing.ports.services.certificate_material import CertificateMaterial
from invoicing.ports.services.certificate_scope import CertificateScope


class CertificateMaterialStore(Protocol):
    def read(self, scope: CertificateScope) -> CertificateMaterial: ...
