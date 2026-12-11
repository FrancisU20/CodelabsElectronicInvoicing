from dataclasses import dataclass
from re import fullmatch
from typing import Self

from infra.management_trail import ManagementTrail

MANAGED_DEV_CLIENT = "managed-dev-client"
ALARM_EMAIL_PATTERN = r"[^\s@]+@[^\s@]+\.[^\s@]+"


@dataclass(frozen=True, slots=True)
class Stage2Settings:
    management_trail: ManagementTrail = ManagementTrail.CREATE
    dev_audiences: tuple[str, ...] = (MANAGED_DEV_CLIENT,)
    certification_audiences: tuple[str, ...] = ("certification-disabled",)
    production_audiences: tuple[str, ...] = ("production-disabled",)
    token_alarm_threshold: int = 12
    brevo_credit_capacity: int = 0
    alarm_email: str | None = None
    delivery_recipients_per_document: int = 1
    delivery_notices_per_document: int = 2

    @classmethod
    def read(cls, value: object) -> Self:
        if value is None:
            return cls()
        if not isinstance(value, dict):
            raise ValueError("Invalid stage2 settings")
        mode = value.get("managementTrail", ManagementTrail.CREATE)
        threshold, credits = (
            value.get("tokenAlarmThreshold", 12),
            value.get("brevoCreditCapacity", 0),
        )
        if (
            not isinstance(mode, str)
            or type(threshold) is not int
            or type(credits) is not int
            or threshold < 1
            or credits < 0
        ):
            raise ValueError("Invalid trail, alarm threshold or credit capacity")
        email = value.get("alarmEmail")
        if email is not None and (
            not isinstance(email, str) or not fullmatch(ALARM_EMAIL_PATTERN, email)
        ):
            raise ValueError("Invalid stage2.alarmEmail")
        defaults = cls()
        return cls(
            ManagementTrail(mode),
            _audiences(value.get("devAudiences"), defaults.dev_audiences),
            _audiences(value.get("certificationAudiences"), defaults.certification_audiences),
            _audiences(value.get("productionAudiences"), defaults.production_audiences),
            threshold,
            credits,
            email,
            _positive(
                value.get(
                    "deliveryRecipientsPerDocument", defaults.delivery_recipients_per_document
                )
            ),
            _positive(
                value.get("deliveryNoticesPerDocument", defaults.delivery_notices_per_document)
            ),
        )

    def audiences(self, environment: str) -> tuple[str, ...]:
        return {
            "dev": self.dev_audiences,
            "certification": self.certification_audiences,
            "production": self.production_audiences,
        }[environment]


def _audiences(value: object, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    if (
        not isinstance(value, list)
        or not value
        or not all(
            isinstance(entry, str) and fullmatch(r"[a-zA-Z0-9-]{1,128}", entry) for entry in value
        )
    ):
        raise ValueError("Invalid Cognito client ID audiences")
    unique = tuple(dict.fromkeys(entry for entry in value if isinstance(entry, str)))
    if len(unique) != len(value):
        raise ValueError("Duplicate Cognito audiences")
    return unique


def _positive(value: object) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("Delivery factors must be positive integers")
    return value
