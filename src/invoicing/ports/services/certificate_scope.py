import re
from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class CertificateScope:
    issuer_id: str
    environment: FiscalEnvironment
    version: str

    def __post_init__(self) -> None:
        if not all(
            re.fullmatch(r"[A-Za-z0-9_-]{1,80}", part) for part in (self.issuer_id, self.version)
        ):
            raise ValueError("Invalid certificate scope")

    @property
    def object_key(self) -> str:
        return f"{self.environment}/{self.issuer_id}/{self.version}.p12"

    @property
    def password_parameter(self) -> str:
        return (
            f"/invoicing/{self.environment}/certificates/{self.issuer_id}/{self.version}/password"
        )

    @property
    def session_tags(self) -> dict[str, str]:
        return {
            "FiscalEnvironment": self.environment,
            "IssuerId": self.issuer_id,
            "CertificateVersion": self.version,
        }
