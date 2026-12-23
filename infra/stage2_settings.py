from dataclasses import dataclass
from re import fullmatch
from typing import Self

from infra.alarm_portal import AlarmPortal
from infra.api_domain import ApiDomain
from infra.management_trail import ManagementTrail
from infra.production_pilot import ProductionPilot
from invoicing.application.delivery.dev_ses_settings import DevSesSettings
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.ports.state.bulk_recovery_groups import UNASSIGNED_GROUPS, BulkRecoveryGroups

DISABLED_CERTIFICATION = ("certification-disabled",)
MANAGED_CERTIFICATION_CLIENT = "managed-certification-client"
MANAGED_DEV_CLIENT = "managed-dev-client"
ALARM_EMAIL_PATTERN = r"[^\s@]+@[^\s@]+\.[^\s@]+"


@dataclass(frozen=True, slots=True)
class Stage2Settings:
    management_trail: ManagementTrail = ManagementTrail.CREATE
    dev_audiences: tuple[str, ...] = (MANAGED_DEV_CLIENT,)
    certification_audiences: tuple[str, ...] = DISABLED_CERTIFICATION
    production_audiences: tuple[str, ...] = ("production-disabled",)
    brevo_credit_capacity: int = 0
    alarm_email: str | None = None
    delivery_recipients_per_document: int = 1
    delivery_notices_per_document: int = 2
    dev_codelabs_invoice_issuer: str | None = None
    dev_ses: DevSesSettings | None = None
    dev_template_publisher_role_arn: str | None = None
    dev_bulk_recovery_groups: BulkRecoveryGroups = UNASSIGNED_GROUPS
    dev_celcer_delivery: DevSesSettings | None = None

    production_pilot: ProductionPilot | None = None
    alarm_portal: AlarmPortal | None = None
    api_domain: ApiDomain | None = None

    def __post_init__(self) -> None:
        if self.production_pilot and (
            self.production_audiences != ("production-disabled",)
            or self.certification_audiences != DISABLED_CERTIFICATION
            or self.brevo_credit_capacity <= 0
            or not self.alarm_email
        ):
            raise ValueError("Production preparation requires managed access, credits and alarms")
        if self.api_domain and not self.production_pilot:
            raise ValueError("The API domain requires production")
        if self.dev_celcer_delivery is not None:
            issuer = self.dev_celcer_delivery.single_issuer()
            if (
                not self.dev_template_publisher_role_arn
                or self.dev_bulk_recovery_groups.group(issuer) is None
            ):
                raise ValueError("Celcer delivery requires a publisher and an assigned issuer")
        if MANAGED_CERTIFICATION_CLIENT in self.dev_audiences + self.production_audiences:
            raise ValueError("The certification client requires certification")
        if self.certification_audiences != DISABLED_CERTIFICATION and not self.certification_pilot:
            raise ValueError("The certification pilot requires an exclusive client")

    @property
    def certification_pilot(self) -> bool:
        return self.certification_audiences == (MANAGED_CERTIFICATION_CLIENT,)

    @classmethod
    def read(cls, value: object) -> Self:
        if value is None:
            return cls()
        if not isinstance(value, dict):
            raise ValueError("Invalid stage2 settings")
        mode = value.get("managementTrail", ManagementTrail.CREATE)
        credits = value.get("brevoCreditCapacity", 0)
        if not isinstance(mode, str) or type(credits) is not int or credits < 0:
            raise ValueError("Invalid trail or credit capacity")
        email = value.get("alarmEmail")
        if email is not None and (
            not isinstance(email, str) or not fullmatch(ALARM_EMAIL_PATTERN, email)
        ):
            raise ValueError("Invalid stage2.alarmEmail")
        defaults = cls()
        dev_audiences = _audiences(value.get("devAudiences"), defaults.dev_audiences)
        return cls(
            ManagementTrail(mode),
            dev_audiences,
            _audiences(value.get("certificationAudiences"), defaults.certification_audiences),
            _audiences(value.get("productionAudiences"), defaults.production_audiences),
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
            _codelabs_issuer(value.get("devCodelabsInvoiceIssuer"), dev_audiences),
            DevSesSettings.read(value.get("devSes")),
            _publisher_role(value.get("devTemplatePublisherRoleArn")),
            BulkRecoveryGroups.read(value["devBulkRecoveryGroups"])
            if "devBulkRecoveryGroups" in value
            else UNASSIGNED_GROUPS,
            DevSesSettings.read(value.get("devCelcerDelivery")),
            ProductionPilot.read(value.get("productionPilot")),
            AlarmPortal.read(value.get("alarmPortal")),
            ApiDomain.read(value.get("apiDomain")),
        )

    def audiences(self, environment: str) -> tuple[str, ...]:
        return {
            "dev": self.dev_audiences,
            DEV_CELCER: (MANAGED_DEV_CLIENT,),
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


def _codelabs_issuer(value: object, audiences: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    if (
        not isinstance(value, str)
        or not fullmatch(r"[a-zA-Z0-9_-]{1,128}", value)
        or MANAGED_DEV_CLIENT not in audiences
    ):
        raise ValueError("The Codelabs test mapper requires an issuer and the managed dev client")
    return value


def _positive(value: object) -> int:
    if type(value) is not int or value < 1:
        raise ValueError("Delivery factors must be positive integers")
    return value


def _publisher_role(value: object) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not fullmatch(
        r"arn:aws:iam::[0-9]{12}:role/aws-reserved/sso[.]amazonaws[.]com/"
        r"(?:[a-z0-9-]+/)?AWSReservedSSO_InvoicingTemplatePublisherDev_[0-9a-f]{16}",
        value,
    ):
        raise ValueError("Invalid dev template publisher role ARN")
    return value
