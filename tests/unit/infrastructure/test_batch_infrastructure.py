from json import dumps, loads
from pathlib import Path
from unittest.mock import Mock, patch

import pytest
from aws_cdk import App, Stack, Stage
from aws_cdk.assertions import Match, Template

from infra.settings import Targets
from invoicing.composition import reconcile
from tests.unit.infrastructure.simulation_app import create_simulation_app
from tests.unit.infrastructure.test_stage2 import _actions, _role_policies, _template

IMPORTER = "batch-importer"
WORKER = "invoicing-dev-batch-importer"


@pytest.fixture
def deployment(infrastructure: App) -> Template:
    return _template(infrastructure, "DevStage", "dev")


@pytest.mark.arch("§3 §8 §11")
def test_import_has_bounded_concurrency_and_monitored_queues(deployment: Template) -> None:
    name = {"Properties": {"FunctionName": WORKER}}
    (worker,) = deployment.find_resources("AWS::Lambda::Function", name).values()
    properties = worker["Properties"]
    assert properties["Handler"] == "invoicing.composition.batch_import.handler"
    assert 120 < properties["Timeout"] < 900
    assert properties["RecursiveLoop"] == "Allow"
    reserved = properties["ReservedConcurrentExecutions"]
    assert reserved >= 2
    queue = _queue(deployment, WORKER)
    failed = _queue(deployment, f"{WORKER}-dlq")
    deployment.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "EventSourceArn": {"Fn::GetAtt": [queue, "Arn"]},
            "ScalingConfig": {"MaximumConcurrency": reserved},
            "FunctionResponseTypes": ["ReportBatchItemFailures"],
        },
    )
    deployment.has_resource_properties(
        "AWS::SQS::Queue",
        {
            "QueueName": WORKER,
            "RedrivePolicy": {"deadLetterTargetArn": {"Fn::GetAtt": [failed, "Arn"]}},
        },
    )
    _assert_queue_alarm(deployment, queue, "ApproximateAgeOfOldestMessage")
    _assert_queue_alarm(deployment, failed, "ApproximateNumberOfMessagesVisible")


def _queue(template: Template, name: str) -> str:
    return template.get_resource_id("AWS::SQS::Queue", {"Properties": {"QueueName": name}})


def _assert_queue_alarm(template: Template, queue: str, metric: str) -> None:
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "Namespace": "AWS/SQS",
            "MetricName": metric,
            "Dimensions": [{"Name": "QueueName", "Value": {"Fn::GetAtt": [queue, "QueueName"]}}],
            "AlarmActions": Match.any_value(),
        },
    )


@pytest.mark.arch("§7.1 §8 §9")
@pytest.mark.parametrize("component", ["outbox-publisher", "reconciler", IMPORTER])
def test_import_intentions_can_be_published_and_resumed(
    deployment: Template, component: str
) -> None:
    queue = _queue(deployment, WORKER)
    variables = {"IMPORT_QUEUE": {"Ref": queue}}
    policy = _role_policies(deployment, component)
    sends = dumps([entry["Resource"] for entry in policy if "sqs:SendMessage" in _actions(entry)])
    assert queue in sends
    bulk = _queue(deployment, "invoicing-dev-issue-bulk")
    if component != IMPORTER:
        variables["BULK_QUEUE"] = {"Ref": bulk}
        assert bulk in sends
    assert all(
        any(
            action in _actions(entry) and "BATCH#*" in dumps(entry["Condition"]) for entry in policy
        )
        for action in ("dynamodb:GetItem", "dynamodb:UpdateItem")
    )
    deployment.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": f"invoicing-dev-{component}",
            "Environment": {"Variables": variables},
        },
    )


@pytest.mark.arch("§3 §9")
def test_importer_reads_only_admissions_and_pinned_manifests(deployment: Template) -> None:
    policy = _role_policies(deployment, IMPORTER)
    grants = {action for entry in policy for action in _actions(entry) if action.startswith("s3:")}
    assert grants == {"s3:GetObject", "s3:GetObjectVersionTagging", "s3:GetObjectVersion"}
    assert all(
        not isinstance(entry["Resource"], list)
        and (
            "manifests/*" in dumps(entry["Resource"])
            if action == "s3:GetObjectVersion"
            else "admissions/*" in dumps(entry["Resource"])
        )
        for entry in policy
        for action in _actions(entry)
        if action.startswith("s3:")
    )
    assert any(
        "sqs:ChangeMessageVisibility" in _actions(entry)
        and _queue(deployment, WORKER) in dumps(entry["Resource"])
        for entry in policy
    )
    assert not {"sts:AssumeRole", "kms:GenerateDataKey", "dynamodb:DeleteItem"}.intersection(
        action for entry in policy for action in _actions(entry)
    )


@pytest.mark.arch("§7.5 §9")
def test_manifest_permissions_preserve_retention_without_tagging(deployment: Template) -> None:
    policies = deployment.find_resources("AWS::IAM::Policy").values()
    grants = [
        entry
        for policy in policies
        for entry in policy["Properties"]["PolicyDocument"]["Statement"]
    ]
    assert all("s3:BypassGovernanceRetention" not in _actions(entry) for entry in grants)
    assert not any(
        "Tagging" in action
        for entry in grants
        if "manifests/*" in dumps(entry["Resource"])
        for action in _actions(entry)
    )
    assert all(
        {"s3:GetObjectRetention", "s3:PutObjectRetention"}
        <= {
            action
            for entry in _role_policies(deployment, component)
            if "manifests/*" in dumps(entry["Resource"])
            for action in _actions(entry)
        }
        for component in ("api", "reconciler")
    )


@pytest.mark.arch("§7.5 §9 §13")
def test_manifests_expire_by_version_without_tags_or_governance_bypass(
    dev_foundation: Template,
) -> None:
    journal = dev_foundation.get_resource_id(
        "AWS::S3::Bucket", {"Properties": {"BucketName": Match.string_like_regexp("-journal-")}}
    )
    bucket = dev_foundation.find_resources("AWS::S3::Bucket")[journal]["Properties"]
    assert bucket["ObjectLockEnabled"] and "Rule" not in bucket.get("ObjectLockConfiguration", {})
    (rule,) = [
        rule for rule in bucket["LifecycleConfiguration"]["Rules"] if rule["Prefix"] == "manifests/"
    ]
    assert rule["NoncurrentVersionExpiration"]["NoncurrentDays"] == rule["ExpirationInDays"] == 1
    assert "TagFilters" not in rule and rule["Status"] == "Enabled"
    (policy,) = dev_foundation.find_resources(
        "AWS::S3::BucketPolicy", {"Properties": {"Bucket": {"Ref": journal}}}
    ).values()
    assert any(
        statement["Effect"] == "Deny"
        and "s3:BypassGovernanceRetention" in _actions(statement)
        and "manifests/*" in dumps(statement["Resource"])
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    )


@pytest.mark.arch("§6 §9 §11")
def test_staging_is_scoped_and_batch_routes_require_jwt(deployment: Template) -> None:
    routes = deployment.find_resources("AWS::ApiGatewayV2::Route").values()
    scopes = {
        entry["Properties"]["RouteKey"]: entry["Properties"]["AuthorizationScopes"]
        for entry in routes
        if entry["Properties"]["AuthorizationType"] == "JWT"
    }
    assert scopes["POST /v1/issuers/{issuerId}/batch-uploads"] == ["invoicing/documents.write"]
    assert scopes["POST /v1/issuers/{issuerId}/batches"] == ["invoicing/documents.write"]
    assert scopes["GET /v1/batches/{batchId}"] == ["invoicing/documents.read"]
    assert scopes["GET /v1/batches/{batchId}/items"] == ["invoicing/documents.read"]
    deployment.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": "invoicing-dev-api",
            "Environment": {"Variables": {"STAGING_BUCKET": Match.any_value()}},
        },
    )
    assert {
        action
        for entry in _role_policies(deployment, "api")
        if "staging/*" in dumps(entry["Resource"])
        for action in _actions(entry)
    } == {"s3:PutObject", "s3:GetObjectVersion"}
    deployment.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "Namespace": "AWS/S3",
            "MetricName": "BucketSizeBytes",
            "Period": 86400,
            "Dimensions": Match.array_with([{"Name": "StorageType", "Value": "StandardStorage"}]),
        },
    )


@pytest.mark.arch("§4.1 §7.1 §9")
@pytest.mark.parametrize("component", ["api", "admission-activator", "reconciler"])
def test_batch_activation_roles_can_write_the_import_intent(
    deployment: Template, component: str
) -> None:
    assert any(
        entry["Effect"] == "Allow"
        and "dynamodb:PutItem" in _actions(entry)
        and _allows_batch_transaction(entry.get("Condition"))
        for entry in _role_policies(deployment, component)
    )


def _allows_batch_transaction(condition: object) -> bool:
    match condition:
        case {
            "ForAllValues:StringLike": {"dynamodb:LeadingKeys": list(keys)},
            "ForAnyValue:StringEquals": {"dynamodb:EnclosingOperation": ["TransactWriteItems"]},
        }:
            return "BATCH#*" in keys
    return False


@pytest.mark.arch("§3 §8 §17 P-15")
def test_load_restart_switch_exists_only_in_dev_with_context(
    infrastructure: App, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = "abcdef01" * 2
    setting = "INVOICING_IMPORT_HALT_AT_ROW"
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    enabled = create_simulation_app(
        Targets.from_environment(), context={"invoicing:loadRestartRun": run}
    )

    def switches(app: App) -> dict[str, str]:
        stacks = [
            stack
            for stage in app.node.children
            if isinstance(stage, Stage)
            for stack in stage.node.children
            if isinstance(stack, Stack)
        ]
        return {
            props["FunctionName"]: variables[setting]
            for stack in stacks
            for function in Template.from_stack(stack)
            .find_resources("AWS::Lambda::Function")
            .values()
            if (props := function["Properties"])
            and setting in (variables := props.get("Environment", {}).get("Variables", {}))
        }

    assert switches(infrastructure) == {}
    assert switches(enabled) == {WORKER: f"{run}:250"}


@pytest.mark.arch("§8 §11")
def test_reconciler_fanout_fits_reserved_concurrency(deployment: Template) -> None:
    name = {"Properties": {"FunctionName": "invoicing-dev-reconciler"}}
    (worker,) = deployment.find_resources("AWS::Lambda::Function", name).values()
    properties = worker["Properties"]
    configured = properties["Environment"]["Variables"]["RECONCILE_FANOUT"]
    fanout = int(configured)
    assert 1 <= fanout <= 32
    assert properties["ReservedConcurrentExecutions"] >= fanout + 2
    runtime = Mock(settings={"RECONCILE_FANOUT": configured, "AWS_LAMBDA_FUNCTION_NAME": "fixture"})
    with (
        patch.object(reconcile, "_runtime", return_value=(runtime, Mock())),
        patch.object(reconcile, "_sample_control"),
    ):
        reconcile.handler({"scheduled": True}, None)
    calls = runtime.session.client.return_value.invoke.call_args_list
    assert [loads(invocation.kwargs["Payload"]) for invocation in calls] == [
        {"group": group} for group in range(fanout)
    ]
