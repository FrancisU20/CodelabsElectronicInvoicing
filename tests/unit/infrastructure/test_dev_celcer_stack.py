from dataclasses import replace
from hashlib import sha256
from json import dumps, loads
from pathlib import Path

import pytest
from aws_cdk import Stack
from aws_cdk.assertions import Template

from infra.app import create_app
from infra.deployment_names import DEV_CELCER_FOUNDATION
from infra.management_trail import ManagementTrail
from infra.settings import Targets
from infra.stage2_settings import Stage2Settings
from invoicing.composition.dev_celcer import BULK_RECOVERY_GROUPS, DEV_CELCER, PREFIX
from tests.unit.infrastructure.test_stage2 import _template

pytestmark = pytest.mark.arch("§1.1 §7.3 §9")
OBSERVED_STATES = frozenset(
    {"CONFLICT", "GAP_DECISION_REQUIRED", "UNCERTAIN", "DEFERRED_QUOTA", "SRI_RECEIVED", "RETURNED"}
)


@pytest.fixture
def targets(monkeypatch: pytest.MonkeyPatch) -> Targets:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    return Targets.from_environment()


def test_dev_celcer_contains_only_new_dev_resources(targets: Targets) -> None:
    settings = replace(targets.stage2, brevo_credit_capacity=12)
    app = create_app(replace(targets, stage2=settings), context={"invoicing:devSri": "celcer"})
    stage = app.node.find_child("DevStage")
    assert not app.node.try_find_child("ProdStage")
    stacks = [child for child in stage.node.children if isinstance(child, Stack)]
    assert {stack.stack_name for stack in stacks} == {DEV_CELCER_FOUNDATION, PREFIX + "stage2"}
    assert all(stack.account == targets.dev_account for stack in stacks)
    foundation = stage.node.find_child(DEV_CELCER_FOUNDATION)
    assert isinstance(foundation, Stack)
    storage = Template.from_stack(foundation)
    storage.resource_count_is("AWS::KMS::Key", 2)
    storage.has_resource_properties("AWS::DynamoDB::Table", {"TableName": "invoicing-dev-celcer"})
    assert all(
        entry["Properties"]["BucketName"].startswith(PREFIX)
        for entry in storage.find_resources("AWS::S3::Bucket").values()
    )
    template = _template(app, "DevStage", DEV_CELCER)
    _check_routes(template)
    assert not template.find_resources(
        "AWS::CloudWatch::Alarm", {"Properties": {"Namespace": "AWS/SES"}}
    )
    _check_workers(template)
    _check_throttles(template)


@pytest.mark.arch("§6.1 §7.1 §8")
def test_celcer_stream_preserves_pending_intents_feed_and_transition_metrics(
    targets: Targets,
) -> None:
    app = create_app(targets, context={"invoicing:devSri": "celcer"})
    template = _template(app, "DevStage", DEV_CELCER)
    publisher = template.get_resource_id(
        "AWS::Lambda::Function", {"Properties": {"FunctionName": PREFIX + "outbox-publisher"}}
    )
    mappings = template.find_resources("AWS::Lambda::EventSourceMapping")
    (stream,) = (
        mapping["Properties"]
        for mapping in mappings.values()
        if "FilterCriteria" in mapping["Properties"]
    )
    assert stream["FunctionName"] == {"Ref": publisher}
    assert stream["StartingPosition"] == "TRIM_HORIZON" and stream["BatchSize"] == 10
    assert stream["BisectBatchOnFunctionError"] and stream["MaximumRetryAttempts"] == 5
    assert stream["FunctionResponseTypes"] == ["ReportBatchItemFailures"]
    assert stream["DestinationConfig"]["OnFailure"]["Destination"]
    patterns = [loads(rule["Pattern"]) for rule in stream["FilterCriteria"]["Filters"]]
    assert len(patterns) == 4
    intent = {"SK": {"S": [{"prefix": "INTENT#"}]}}
    group = {"PK": {"S": [{"prefix": "PENDING_FEED#"}]}, "SK": {"S": [{"prefix": "GROUP#"}]}}
    pending = {"state": {"S": ["PENDING"]}}
    assert {"dynamodb": {"Keys": intent, "NewImage": pending}} in patterns
    assert {"dynamodb": {"Keys": group}} in patterns
    states = {"S": sorted(OBSERVED_STATES)}
    assert all(
        {"dynamodb": {"NewImage": {field: states}}} in patterns
        for field in ("fiscalStatus", "status")
    )


def _check_throttles(template: Template) -> None:
    (alarm,) = template.find_resources(
        "AWS::CloudWatch::Alarm", {"Properties": {"MetricName": "Throttles"}}
    ).values()
    properties = alarm["Properties"]
    assert not properties.get("Dimensions") and properties["Namespace"] == "AWS/Lambda"
    assert properties["Statistic"] == "Sum" and properties["Period"] == 300
    assert properties["Threshold"] == properties["EvaluationPeriods"] == 1
    assert properties["AlarmActions"] and properties["TreatMissingData"] == "notBreaching"


def _check_routes(template: Template) -> None:
    routes = template.find_resources("AWS::ApiGatewayV2::Route")
    assert all(entry["Properties"]["AuthorizationType"] == "JWT" for entry in routes.values())
    keys = {entry["Properties"]["RouteKey"] for entry in routes.values()}
    assert {
        "POST /v1/issuers/{issuerId}/invoices",
        "POST /v1/issuers/{issuerId}/batches",
        "GET /v1/batches/{batchId}",
        "POST /v1/issuers/{issuerId}/signing-credentials/{operation}",
    } <= keys
    queues = template.find_resources("AWS::SQS::Queue")
    assert all(entry["Properties"]["QueueName"].startswith(PREFIX) for entry in queues.values())
    mappings = template.find_resources("AWS::Lambda::EventSourceMapping")
    assert len(mappings) == 6 and all(entry["Properties"]["Enabled"] for entry in mappings.values())


def _check_workers(template: Template) -> None:
    functions = template.find_resources("AWS::Lambda::Function")
    workers = {
        entry["Properties"]["FunctionName"]: entry["Properties"] for entry in functions.values()
    }
    assert all(name.startswith(PREFIX) for name in workers)
    assert PREFIX + "signer" in workers
    assert all(
        workers[PREFIX + component]["Environment"]["Variables"]["FISCAL_ENVIRONMENT"]
        == "CERTIFICATION"
        for component in ("issue-interactive", "issue-bulk", "authorization-poller")
    )
    body = dumps(template.to_json())
    assert "/aws/events/invoicing-dev-celcer-m2m" in body
    assert "invoicing/CERTIFICATION/certificates/" not in body
    assert "invoicing/dev-celcer/CERTIFICATION/certificates/*/*/password" in body
    assert "invoicing/dev-celcer/CERTIFICATION/certificates/${aws:PrincipalTag/IssuerId}" in body
    assert PREFIX + "certificate-reader" in body
    assert "BrevoReconciliationOverdue" not in body
    assert "EmailControlClosed" not in body
    monitored = {
        alarm["Properties"].get("MetricName")
        for alarm in template.find_resources("AWS::CloudWatch::Alarm").values()
    }
    assert {"ReconcileOverdue", "CustodyMonitorSucceeded", "ExpiredIntent"} <= monitored
    assert monitored.isdisjoint(
        {
            "UNCERTAIN",
            "DEFERRED_QUOTA",
            "IssuerEmailSuspended",
            "BrevoReconcileInvalid",
            "BrevoCreditPercent",
        }
    )
    assert workers[PREFIX + "api"]["Environment"]["Variables"]["BREVO_CREDIT_CAPACITY"] == "0"
    assert not any(
        key in body
        for key in (
            "SRI_SIMULATOR_URL",
            "EMAIL_SIMULATOR_ARN",
            "ses:SendEmail",
            "BREVO_API_KEY",
            "lambda:InvokeFunctionUrl",
        )
    )


@pytest.mark.parametrize(
    "context",
    [
        {"invoicing:devSri": "production"},
        {"invoicing:loadRestartRun": "a" * 16},
        {"invoicing:devSri": "celcer", "invoicing:loadRestartRun": "a" * 16},
    ],
)
def test_dev_celcer_forbids_production_and_injected_failures(
    targets: Targets, context: dict[str, str]
) -> None:
    with pytest.raises(ValueError, match="Invalid dev SRI"):
        create_app(targets, context=context)


@pytest.mark.arch("§11")
def test_default_dev_contains_only_audit_and_deployment_identity(targets: Targets) -> None:
    stage = create_app(targets).node.find_child("DevStage")
    stacks = {child.stack_name: child for child in stage.node.children if isinstance(child, Stack)}
    assert set(stacks) == {"invoicing-dev-stage2", "invoicing-dev-oidc"}
    audit = Template.from_stack(stacks["invoicing-dev-stage2"]).to_json()["Resources"]
    assert {name: entry["Type"] for name, entry in audit.items()} == {
        "ManagementEventsC6D238C8": "AWS::S3::Bucket",
        "ManagementEventsPolicy7D618361": "AWS::S3::BucketPolicy",
        "ManagementTrail879F59F2": "AWS::CloudTrail::Trail",
    }


@pytest.mark.arch("§11")
def test_existing_trail_omits_dev_audit_stack(targets: Targets) -> None:
    settings = replace(targets.stage2, management_trail=ManagementTrail.EXISTING)
    stage = create_app(replace(targets, stage2=settings)).node.find_child("DevStage")
    assert stage.node.try_find_child("invoicing-dev-stage2") is None


def test_recovery_assignment_reaches_dev_writers_without_exposing_issuer_names(
    targets: Targets,
) -> None:
    slots = [None, sha256(b"synthetic-issuer").hexdigest(), None, None]
    settings = Stage2Settings.read({"devBulkRecoveryGroups": slots})
    app = create_app(replace(targets, stage2=settings), context={"invoicing:devSri": "celcer"})
    template = _template(app, "DevStage", DEV_CELCER)
    workers = {
        entry["Properties"]["FunctionName"]: entry["Properties"]["Environment"]["Variables"]
        for entry in template.find_resources("AWS::Lambda::Function").values()
    }
    writers = (
        "api",
        "issue-interactive",
        "issue-bulk",
        "authorization-poller",
        "reconciler",
        "batch-importer",
        "admission-activator",
    )
    assert all(workers[PREFIX + worker][BULK_RECOVERY_GROUPS] == dumps(slots) for worker in writers)
    assert "synthetic-issuer" not in dumps(template.to_json())


@pytest.mark.parametrize(
    "slots", [[None] * 4, ["a" * 64] * 4, ["issuer", None, None, None], ["a" * 64] * 5]
)
def test_invalid_bulk_assignment_blocks_synthesis(slots: list[str | None]) -> None:
    with pytest.raises(ValueError):
        Stage2Settings.read({"devBulkRecoveryGroups": slots})


def _publisher_role(targets: Targets) -> str:
    return (
        f"arn:aws:iam::{targets.dev_account}:role/aws-reserved/sso.amazonaws.com/"
        "AWSReservedSSO_InvoicingTemplatePublisherDev_" + "0" * 16
    )


def test_celcer_delivery_binds_templates_and_email_to_the_assigned_issuer(targets: Targets) -> None:
    issuer = "test-issuer"
    role = _publisher_role(targets)
    settings = Stage2Settings.read(
        {
            "devBulkRecoveryGroups": [sha256(issuer.encode()).hexdigest(), None, None, None],
            "devTemplatePublisherRoleArn": role,
            "devCelcerDelivery": {
                "sender": "sender@example.invalid",
                "allowlist": {issuer: ["approved@example.invalid"]},
            },
        }
    )
    app = create_app(replace(targets, stage2=settings), context={"invoicing:devSri": "celcer"})
    template = _template(app, "DevStage", DEV_CELCER)
    template.has_resource_properties("AWS::Lambda::Url", {"AuthType": "AWS_IAM"})
    template.has_resource_properties(
        "AWS::Lambda::Permission", {"Principal": role, "InvokedViaFunctionUrl": True}
    )
    template.has_resource_properties("AWS::SES::ConfigurationSet", {"Name": PREFIX + "delivery"})
    template.resource_count_is("AWS::SES::ConfigurationSetEventDestination", 1)
    _check_reputation(template)
    policies = dumps(template.find_resources("AWS::IAM::Policy"))
    assert policies.count("ses:SendEmail") == 1
    assert "TEMPLATE#CERTIFICATION#test-issuer" in policies
    assert '"ses:Recipients": ["approved@example.invalid"]' in policies
    assert "BREVO_WEBHOOK_KEY" not in dumps(template.to_json())
    _check_routes(template)


def _check_reputation(template: Template) -> None:
    alarms = template.find_resources(
        "AWS::CloudWatch::Alarm", {"Properties": {"Namespace": "AWS/SES"}}
    )
    assert sorted(entry["Properties"]["MetricName"] for entry in alarms.values()) == [
        "Reputation.BounceRate",
        "Reputation.BounceRate",
        "Reputation.ComplaintRate",
        "Reputation.ComplaintRate",
    ]


@pytest.mark.parametrize(
    ("issuer", "recipients"),
    [
        ("unknown", ["first@example.invalid"]),
        ("assigned", ["first@example.invalid", "second@example.invalid"]),
    ],
)
def test_celcer_delivery_rejects_unknown_issuer_or_multiple_recipients(
    targets: Targets,
    issuer: str,
    recipients: list[str],
) -> None:
    with pytest.raises(ValueError, match="Celcer delivery"):
        Stage2Settings.read(
            {
                "devBulkRecoveryGroups": [sha256(b"assigned").hexdigest(), None, None, None],
                "devTemplatePublisherRoleArn": _publisher_role(targets),
                "devCelcerDelivery": {
                    "sender": "sender@example.invalid",
                    "allowlist": {issuer: recipients},
                },
            }
        )
