from json import dumps

import pytest
from aws_cdk import App, Stack
from aws_cdk.assertions import Match, Template

from infra.m2m_events import CLOUDTRAIL_STATE, ISSUED, monitor_m2m, token_event_pattern
from infra.management_trail import ManagementTrail
from infra.pilot_api import API_ROUTES
from invoicing.application.dispatch.dispatch_settings import SEND_LEASE
from invoicing.domain.hashing.canonical_json import JsonValue


@pytest.fixture
def stage2(infrastructure: App) -> Template:
    return _template(infrastructure, "DevStage", "dev")


def _template(app: App, stage: str, name: str) -> Template:
    stack = app.node.find_child(stage).node.find_child(f"invoicing-{name}-stage2")
    assert isinstance(stack, Stack)
    return Template.from_stack(stack)


@pytest.mark.arch("§5.1 §8")
def test_synthesized_dispatch_timeout_is_strictly_below_send_lease(stage2: Template) -> None:
    dispatchers = stage2.find_resources(
        "AWS::Lambda::Function",
        {"Properties": {"Handler": "invoicing.composition.soap.dispatch_handler"}},
    )
    assert len(dispatchers) == 2
    assert all(
        worker["Properties"]["Timeout"] < SEND_LEASE.total_seconds()
        for worker in dispatchers.values()
    )


@pytest.mark.arch("§8")
@pytest.mark.parametrize(
    "lane", ["issue-interactive", "issue-bulk", "authorization-poller", "delivery-worker"]
)
def test_standard_queues_have_visibility_batch_failure_and_dlq(stage2: Template, lane: str) -> None:
    name = f"invoicing-dev-{lane}"
    worker = stage2.get_resource_id("AWS::Lambda::Function", {"Properties": {"FunctionName": name}})
    queue = stage2.get_resource_id("AWS::SQS::Queue", {"Properties": {"QueueName": name}})
    function = stage2.find_resources("AWS::Lambda::Function")[worker]["Properties"]
    transport = stage2.find_resources("AWS::SQS::Queue")[queue]["Properties"]
    stage2.has_resource_properties(
        "AWS::Lambda::EventSourceMapping",
        {
            "EventSourceArn": {"Fn::GetAtt": [queue, "Arn"]},
            "FunctionResponseTypes": ["ReportBatchItemFailures"],
        },
    )
    assert transport.get("FifoQueue", False) is False
    assert transport["VisibilityTimeout"] >= 6 * function["Timeout"]
    assert transport["RedrivePolicy"]["maxReceiveCount"] >= 5


@pytest.mark.arch("§9")
def test_runtime_and_versioned_downloads_are_scoped(stage2: Template) -> None:
    functions = stage2.find_resources("AWS::Lambda::Function")
    assert functions and all(
        resource["Properties"]["Runtime"] == "python3.12"
        and resource["Properties"]["Architectures"] == ["arm64"]
        and "VpcConfig" not in resource["Properties"]
        for resource in functions.values()
    )
    stage2.resource_count_is("AWS::EC2::NatGateway", 0)
    stage2.resource_count_is("AWS::EC2::VPC", 0)
    stage2.resource_count_is("AWS::Lambda::Alias", 0)
    api_role = stage2.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-api"}}
    )
    policies = stage2.find_resources(
        "AWS::IAM::Policy", {"Properties": {"Roles": [{"Ref": api_role}]}}
    )
    assert len(policies) == 1
    encoded = dumps(policies)
    assert all(
        needle in encoded
        for needle in ("s3:GetObjectVersion", "signed/*", "authorized/*", "delivered/*")
    )
    assert "sts:AssumeRole" not in encoded and "certs/" not in encoded


@pytest.mark.arch("§9 §11")
def test_dev_m2m_uses_default_stage_scopes_and_issuance_while_prod_cannot_issue(
    stage2: Template,
    infrastructure: App,
) -> None:
    stage2.has_resource_properties("AWS::ApiGatewayV2::Stage", {"StageName": "$default"})
    routes = stage2.find_resources("AWS::ApiGatewayV2::Route").values()
    matrix = {
        resource["Properties"]["RouteKey"]: resource["Properties"]["AuthorizationScopes"][0]
        for resource in routes
        if resource["Properties"]["AuthorizationType"] == "JWT"
    }
    assert matrix == API_ROUTES
    stage2.has_resource_properties(
        "AWS::Cognito::UserPoolClient",
        {
            "AllowedOAuthFlows": ["client_credentials"],
            "GenerateSecret": True,
            "AccessTokenValidity": 240,
            "TokenValidityUnits": {"AccessToken": "minutes"},
        },
    )
    stage2.resource_count_is("AWS::Cognito::UserPoolResourceServer", 1)
    stage2.resource_count_is("AWS::CloudTrail::Trail", 1)
    stage2.has_resource_properties(
        "AWS::Events::Rule",
        {
            "State": CLOUDTRAIL_STATE,
            "EventPattern": {
                "source": ["aws.cognito-idp"],
                "detail": Match.object_like({"eventName": ["Token_POST"]}),
            },
        },
    )
    inactive = tuple(
        _template(infrastructure, "ProdStage", name) for name in ("certification", "production")
    )
    assert all(
        not template.find_resources(resource)
        for template in inactive
        for resource in (
            "AWS::Cognito::UserPoolClient",
            "AWS::Cognito::UserPoolDomain",
            "AWS::CloudTrail::Trail",
        )
    )


@pytest.mark.arch("§11")
def test_existing_management_trail_has_per_client_alarms_without_another_trail() -> None:
    stack = Stack(App(), "Existing")
    monitor_m2m(
        stack, "fixture-pool", ("fixture-a", "fixture-b"), ManagementTrail.EXISTING, threshold=12
    )
    template = Template.from_stack(stack)
    template.resource_count_is("AWS::CloudTrail::Trail", 0)
    template.has_resource_properties("AWS::Logs::LogGroup", {"RetentionInDays": 7})
    template.resource_count_is("AWS::CloudWatch::Alarm", 2)
    alarms = [
        entry["Properties"] for entry in template.find_resources("AWS::CloudWatch::Alarm").values()
    ]
    assert {alarm["Dimensions"][0]["Value"] for alarm in alarms} == {"fixture-a", "fixture-b"}
    assert all(
        alarm["MetricName"] == ISSUED
        and alarm["Threshold"] == 12
        and alarm["Period"] == 3600
        and alarm["TreatMissingData"] == "notBreaching"
        for alarm in alarms
    )


@pytest.mark.arch("§11")
@pytest.mark.parametrize(
    ("pool", "client", "grant", "status", "expected"),
    [
        ("fixture-pool", "fixture-a", "client_credentials", 200, True),
        ("other-pool", "fixture-a", "client_credentials", 200, False),
        ("fixture-pool", "other-client", "client_credentials", 200, False),
        ("fixture-pool", "fixture-a", "refresh_token", 200, False),
        ("fixture-pool", "fixture-a", "client_credentials", 400, False),
    ],
)
def test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials(
    pool: str,
    client: str,
    grant: str,
    status: int,
    expected: bool,
) -> None:
    fixture: JsonValue = {
        "source": "aws.cognito-idp",
        "detail-type": "AWS Service Event via CloudTrail",
        "detail": {
            "eventSource": "cognito-idp.amazonaws.com",
            "eventName": "Token_POST",
            "additionalEventData": {
                "userPoolId": pool,
                "requestParameters": {"grant_type": [grant], "client_id": [client]},
                "responseParameters": {"status": status},
            },
        },
    }
    assert _matches(token_event_pattern("fixture-pool", ("fixture-a",)), fixture) is expected


def _matches(pattern: object, event: JsonValue) -> bool:
    if isinstance(pattern, dict) and isinstance(event, dict):
        return all(
            name in event and _matches(value, event[name]) for name, value in pattern.items()
        )
    if isinstance(pattern, list):
        candidates = event if isinstance(event, list) else [event]
        return any(value in pattern for value in candidates)
    return False


@pytest.mark.arch("§11")
def test_stage2_synthesizes_guard_alarms_and_credit_thresholds(stage2: Template) -> None:
    expected = {
        "AdmissionPendingOverdue",
        "CommittedAdmissionOverdue",
        "ExpiredIntent",
        "ReconcileOverdue",
        "GAP_DECISION_REQUIRED",
        "CONFLICT",
        "SoapLimiterSaturated",
        "Throttles",
        "CertificateNotActive",
        "SigningBlocked",
        "UNCERTAIN",
        "DEFERRED_QUOTA",
        "EmailControlClosed",
        "FeedWriteConflict",
        "Reputation.BounceRate",
        "Reputation.ComplaintRate",
        "ApproximateNumberOfMessagesVisible",
    }
    alarms = [
        entry["Properties"] for entry in stage2.find_resources("AWS::CloudWatch::Alarm").values()
    ]
    assert expected <= {alarm["MetricName"] for alarm in alarms}
    assert {
        alarm["Threshold"] for alarm in alarms if alarm["MetricName"] == "BrevoCreditPercent"
    } == {50, 20, 5}
