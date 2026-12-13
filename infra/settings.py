import json
import re
from dataclasses import dataclass
from os import environ
from typing import Self

from aws_cdk import Environment

from infra.stage2_settings import Stage2Settings

SETTINGS_VARIABLE = "INVOICING_CDK_TARGETS"
ACCOUNT_ID = re.compile(r"[0-9]{12}")
AWS_REGION = re.compile(r"[a-z]{2}-(?:[a-z]+-)+[0-9]")
KMS_KEY_ID = r"key/[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}"


@dataclass(frozen=True, slots=True)
class Targets:
    dev_account: str
    prod_account: str
    evidence_account: str
    write_region: str
    evidence_region: str
    certification_key_arn: str
    production_key_arn: str
    stage2: Stage2Settings = Stage2Settings()

    def __post_init__(self) -> None:
        accounts = {self.dev_account, self.prod_account, self.evidence_account}
        if len(accounts) != 3 or not all(ACCOUNT_ID.fullmatch(account) for account in accounts):
            raise ValueError("Dev, prod and evidence require distinct AWS account IDs")
        if not all(
            AWS_REGION.fullmatch(region) for region in (self.write_region, self.evidence_region)
        ):
            raise ValueError("Invalid AWS region in CDK targets")
        prefix = re.escape(f"arn:aws:kms:{self.evidence_region}:{self.evidence_account}:")
        keys = {self.certification_key_arn, self.production_key_arn}
        if len(keys) != 2 or not all(re.fullmatch(f"{prefix}{KMS_KEY_ID}", key) for key in keys):
            raise ValueError(
                "Each fiscal environment requires its own key ARN in the evidence account"
            )

    @classmethod
    def from_environment(cls) -> Self:
        encoded = environ.get(SETTINGS_VARIABLE)
        if encoded is None:
            raise ValueError(f"Set {SETTINGS_VARIABLE} before synthesizing")
        settings: object = json.loads(encoded)
        if not isinstance(settings, dict):
            raise ValueError("CDK targets must be a JSON object")
        return cls(
            dev_account=_required_text(settings.get("devAccount"), "devAccount"),
            prod_account=_required_text(settings.get("prodAccount"), "prodAccount"),
            evidence_account=_required_text(settings.get("evidenceAccount"), "evidenceAccount"),
            write_region=_required_text(settings.get("writeRegion"), "writeRegion"),
            evidence_region=_required_text(settings.get("evidenceRegion"), "evidenceRegion"),
            certification_key_arn=_required_text(
                settings.get("certificationKeyArn"), "certificationKeyArn"
            ),
            production_key_arn=_required_text(settings.get("productionKeyArn"), "productionKeyArn"),
            stage2=Stage2Settings.read(settings.get("stage2")),
        )

    @property
    def dev(self) -> Environment:
        return Environment(account=self.dev_account, region=self.write_region)

    @property
    def prod(self) -> Environment:
        return Environment(account=self.prod_account, region=self.write_region)

    @property
    def evidence(self) -> Environment:
        return Environment(account=self.evidence_account, region=self.evidence_region)


def _required_text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError(f"Missing or invalid CDK target {field}")
    return value
