from dataclasses import dataclass
from re import fullmatch
from typing import Self
from urllib.parse import quote

PORTAL_PATTERN = r"https://[a-z0-9-]+[.]awsapps[.]com/start"
ROLE_PATTERN = r"[A-Za-z0-9_+=,.@-]{1,32}"


@dataclass(frozen=True, slots=True)
class AlarmPortal:
    address: str
    role: str

    @classmethod
    def read(cls, value: object) -> Self | None:
        match value:
            case None:
                return None
            case {"address": str(address), "role": str(role)} if fullmatch(
                PORTAL_PATTERN, address
            ) and fullmatch(ROLE_PATTERN, role):
                return cls(address, role)
            case _:
                raise ValueError("Invalid stage2.alarmPortal")

    def gateway(self, account: str) -> str:
        role = quote(self.role, safe="")
        return f"{self.address}/#/console?account_id={account}&role_name={role}&destination="
