from dataclasses import dataclass
from re import fullmatch
from typing import Self

NAME_PATTERN = r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?[.]){2,}[a-z]{2,63}"
CERTIFICATE_PATTERN = r"arn:aws:acm:[a-z0-9-]+:[0-9]{12}:certificate/[0-9a-f-]{36}"


@dataclass(frozen=True, slots=True)
class ApiDomain:
    name: str
    certificate: str

    @classmethod
    def read(cls, value: object) -> Self | None:
        match value:
            case None:
                return None
            case {"name": str(name), "certificateArn": str(certificate), **extra} if (
                not extra
                and fullmatch(NAME_PATTERN, name)
                and fullmatch(CERTIFICATE_PATTERN, certificate)
            ):
                return cls(name, certificate)
            case _:
                raise ValueError("Invalid stage2.apiDomain")

    def belongs_to(self, account: str, region: str) -> bool:
        return self.certificate.split(":")[3:5] == [region, account]
