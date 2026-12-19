from pathlib import Path
from uuid import UUID

import pytest
from aws_cdk import App
from aws_cdk.assertions import Template

from infra.rehearsal_foundation import RehearsalFoundation
from infra.settings import SETTINGS_VARIABLE, Targets


@pytest.mark.arch("§7.4 §12")
def test_rehearsal_foundation_has_only_isolated_storage(monkeypatch: pytest.MonkeyPatch) -> None:
    example = Path(__file__).resolve().parents[3] / "infra" / "targets.example.json"
    monkeypatch.setenv(SETTINGS_VARIABLE, example.read_text())
    targets = Targets.from_environment()
    source = UUID(int=1)
    stack = RehearsalFoundation(App(), targets, source)
    template = Template.from_stack(stack)
    assert stack.account == targets.dev_account and stack.termination_protection
    assert {entry["Type"] for entry in template.to_json()["Resources"].values()} == {
        "AWS::DynamoDB::Table",
        "AWS::KMS::Key",
        "AWS::S3::Bucket",
        "AWS::S3::BucketPolicy",
    }
    template.resource_count_is("AWS::DynamoDB::Table", 1)
    template.has_resource_properties(
        "AWS::DynamoDB::Table",
        {
            "TableName": f"invoicing-rehearsal-restore-{source.hex}",
            "PointInTimeRecoverySpecification": {"PointInTimeRecoveryEnabled": True},
            "DeletionProtectionEnabled": True,
        },
    )
    buckets = template.find_resources("AWS::S3::Bucket")
    assert {entry["Properties"]["BucketName"] for entry in buckets.values()} == {
        f"invoicing-rehearsal-{purpose}-{stack.account}-{stack.region}"
        for purpose in ("journal", "fiscal", "staging")
    }
    template.resource_properties_count_is("AWS::S3::Bucket", {"ObjectLockEnabled": True}, 2)
