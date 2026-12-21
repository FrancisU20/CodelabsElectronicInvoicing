import pytest
from aws_cdk import App, Stack, Stage
from aws_cdk.assertions import Match, Matcher, Template

from invoicing.application.admission.retention_window import INITIAL_RETENTION

FISCAL_EXPIRY_DAYS = 2557
OIDC_HOST = "token.actions.githubusercontent.com"
DEV_SUBJECT = "repo:FrancisU20@97714806/CodelabsElectronicInvoicing@1490581780:ref:refs/heads/dev"
PROD_STORAGE = "invoicing-production-{purpose}-222222222222-us-east-1"
EVIDENCE_STORAGE = "invoicing-production-{purpose}-333333333333-us-west-2"


def _expiring(prefix: str, days: int) -> Matcher:
    return Match.object_like({"Prefix": prefix, "ExpirationInDays": days, "Status": "Enabled"})


@pytest.mark.arch("§7.5")
@pytest.mark.parametrize(
    ("purpose", "rules"),
    [
        ("staging", [("staging/", 7), ("raw-sensitive/", 1)]),
        ("journal", [("email-events/", 90), ("manifests/", 1), ("restores/", 400)]),
        (
            "fiscal",
            [
                (prefix, FISCAL_EXPIRY_DAYS)
                for prefix in (
                    "signed/",
                    "attempts/",
                    "authorized/",
                    "delivered/",
                    "deliveries/",
                    "signing/",
                )
            ],
        ),
    ],
)
def test_foundation_lifecycle_matches_retention_table(
    prod_foundation: Template, purpose: str, rules: list[tuple[str, int]]
) -> None:
    prod_foundation.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": PROD_STORAGE.format(purpose=purpose),
            "LifecycleConfiguration": {
                "Rules": Match.exact([_expiring(prefix, days) for prefix, days in rules])
            },
        },
    )


@pytest.mark.arch("§7.5")
@pytest.mark.arch("§12")
@pytest.mark.parametrize(
    "bucket_name",
    [
        PROD_STORAGE.format(purpose="journal"),
        EVIDENCE_STORAGE.format(purpose="journal"),
        EVIDENCE_STORAGE.format(purpose="fiscal"),
    ],
)
def test_journal_and_evidence_buckets_are_versioned_with_object_lock(
    prod_foundation: Template, evidence: Template, bucket_name: str
) -> None:
    template = evidence if "333333333333" in bucket_name else prod_foundation
    template.has_resource_properties(
        "AWS::S3::Bucket",
        {
            "BucketName": bucket_name,
            "ObjectLockEnabled": True,
            "VersioningConfiguration": {"Status": "Enabled"},
        },
    )


@pytest.mark.arch("§3")
def test_foundation_table_streams_new_and_old_images(prod_foundation: Template) -> None:
    prod_foundation.has_resource_properties(
        "AWS::DynamoDB::Table",
        {"StreamSpecification": {"StreamViewType": "NEW_AND_OLD_IMAGES"}},
    )


def test_every_stack_has_termination_protection(infrastructure: App) -> None:
    stacks = [
        child
        for stage in infrastructure.node.children
        if isinstance(stage, Stage)
        for child in stage.node.children
        if isinstance(child, Stack)
    ]
    assert len(stacks) == 10
    assert all(stack.termination_protection for stack in stacks)


@pytest.mark.arch("Anexo 02 §A6")
def test_dev_trust_requires_exact_dev_subject(dev_oidc: Template) -> None:
    expected = {f"{OIDC_HOST}:aud": "sts.amazonaws.com", f"{OIDC_HOST}:sub": DEV_SUBJECT}
    dev_oidc.has_resource_properties(
        "AWS::IAM::Role",
        {
            "RoleName": "GithubDeployDev",
            "AssumeRolePolicyDocument": {
                "Statement": [
                    Match.object_like({"Condition": Match.exact({"StringEquals": expected})})
                ]
            },
        },
    )


@pytest.mark.arch("§7.4.3 §9")
def test_inventory_policy_is_scoped_to_restore_coordinator(dev_foundation: Template) -> None:
    (policy,) = dev_foundation.find_resources("AWS::IAM::ManagedPolicy").values()
    statements = policy["Properties"]["PolicyDocument"]["Statement"]
    assert all(
        entry["Condition"]["ArnEquals"]["aws:PrincipalArn"]["Fn::Join"][1][-1].endswith(
            "/invoicing-dev-restore-orchestrator"
        )
        for entry in statements
    )
    listing, reading, writing, encryption = statements
    assert listing["Condition"]["StringLike"]["s3:prefix"] == ["admissions/*", "restores/*"]
    assert reading["Action"] == "s3:GetObject"
    assert writing["Action"] == "s3:PutObject" and "restores/*" in str(writing["Resource"])
    assert "admissions/" not in str(writing["Resource"])
    assert "kms:ViaService" in encryption["Condition"]["StringEquals"]


@pytest.mark.arch("§7.5 §12")
def test_admission_retention_cannot_be_bypassed(
    dev_foundation: Template, prod_foundation: Template, evidence: Template
) -> None:
    def protected(template: Template) -> set[str]:
        return {
            name
            for name, policy in template.find_resources("AWS::S3::BucketPolicy").items()
            for statement in policy["Properties"]["PolicyDocument"]["Statement"]
            if statement["Effect"] == "Deny"
            and "s3:BypassGovernanceRetention" in statement["Action"]
            and "admissions/*" in str(statement["Resource"])
            and "Journal" in name
        }

    assert len(protected(dev_foundation)) == len(protected(prod_foundation)) == 1
    assert len(protected(evidence)) == 2


@pytest.mark.arch("§7.5 §12")
def test_replicated_admissions_outlive_object_lock_and_pitr(evidence: Template) -> None:
    replicas = [
        rule
        for name, bucket in evidence.find_resources("AWS::S3::Bucket").items()
        if "Journal" in name
        for rule in bucket["Properties"]["LifecycleConfiguration"]["Rules"]
        if rule.get("Prefix") == "admissions/" and rule["Status"] == "Enabled"
    ]
    assert len(replicas) == 2
    pitr_days = 35
    expected_days = 120
    assert expected_days > max(INITIAL_RETENTION.days, pitr_days)
    assert all(
        rule["ExpirationInDays"]
        == rule["NoncurrentVersionExpiration"]["NoncurrentDays"]
        == expected_days
        for rule in replicas
    )
