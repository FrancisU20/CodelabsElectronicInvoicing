from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class CertificateMaterial:
    pkcs12: bytes = field(repr=False)
    password: bytes = field(repr=False)
