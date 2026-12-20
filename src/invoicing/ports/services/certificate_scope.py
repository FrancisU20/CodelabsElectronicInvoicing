import re
from dataclasses import dataclass

from invoicing.ports.services.fiscal_environment import FiscalEnvironment

DEV_CELCER = "dev-celcer"


def password_path(
    environment: FiscalEnvironment, issuer: str, version: str, *, isolated: bool
) -> str:
    prefix = f"/invoicing/{DEV_CELCER}" if isolated else "/invoicing"
    return f"{prefix}/{environment}/certificates/{issuer}/{version}/password"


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
        return password_path(self.environment, self.issuer_id, self.version, isolated=False)

    def password_for_bucket(self, bucket: str) -> str:
        isolated = bucket.startswith(f"invoicing-{DEV_CELCER}-certs-")
        return password_path(self.environment, self.issuer_id, self.version, isolated=isolated)

    @property
    def session_tags(self) -> dict[str, str]:
        return {
            "FiscalEnvironment": self.environment,
            "IssuerId": self.issuer_id,
            "CertificateVersion": self.version,
        }
