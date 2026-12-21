from dataclasses import replace
from json import dumps
from pathlib import Path

import pytest
from aws_cdk import App, Stack
from aws_cdk import aws_sns as sns
from aws_cdk.assertions import Match, Template

from infra.m2m_events import ISSUED, monitor_m2m
from infra.management_trail import ManagementTrail
from infra.pilot_api import API_ROUTES
from infra.settings import Targets
from infra.stage2_settings import Stage2Settings
from invoicing.application.dispatch.dispatch_settings import SEND_LEASE
from invoicing.domain.hashing.canonical_json import JsonValue
from tests.unit.infrastructure.simulation_app import create_simulation_app
from tools.check_pilot_template import blockers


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
    "lane",
    [
        "issue-interactive",
        "issue-bulk",
        "authorization-poller",
        "delivery-worker",
        "batch-importer",
    ],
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
            "BatchSize": 1,
        },
    )
    assert transport.get("FifoQueue", False) is False
    assert transport["VisibilityTimeout"] >= 6 * function["Timeout"]
    assert transport["RedrivePolicy"]["maxReceiveCount"] >= 5
    role, _attribute = function["Role"]["Fn::GetAtt"]
    (policy,) = stage2.find_resources(
        "AWS::IAM::Policy", {"Properties": {"Roles": [{"Ref": role}]}}
    ).values()
    send = [
        statement["Resource"]
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if "sqs:SendMessage" in statement["Action"]
    ]
    assert send == ([] if lane == "delivery-worker" else [{"Fn::GetAtt": [queue, "Arn"]}])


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
    assert matrix["POST /v1/issuers/{issuerId}/waybills"] == "invoicing/documents.write"
    assert matrix["POST /v1/issuers/{issuerId}/credit-notes"] == "invoicing/documents.write"
    assert matrix["POST /v1/issuers/{issuerId}/debit-notes"] == "invoicing/documents.write"
    assert matrix["POST /v1/issuers/{issuerId}/purchase-settlements"] == "invoicing/documents.write"
    assert (
        matrix["POST /v1/issuers/{issuerId}/withholding-certificates"]
        == "invoicing/documents.write"
    )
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
            "State": "ENABLED_WITH_ALL_CLOUDTRAIL_MANAGEMENT_EVENTS",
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


@pytest.fixture(scope="module")
def m2m_template() -> Template:
    stack = Stack(App(), "Existing")
    monitor_m2m(
        stack,
        "fixture-pool",
        ("fixture-a", "fixture-b"),
        ManagementTrail.EXISTING,
        threshold=12,
        alarm_topic=sns.Topic(stack, "FixtureTopic"),
    )
    return Template.from_stack(stack)


@pytest.mark.arch("§11")
def test_existing_management_trail_has_per_client_alarms_without_another_trail(
    m2m_template: Template,
) -> None:
    template = m2m_template
    template.resource_count_is("AWS::CloudTrail::Trail", 0)
    template.has_resource_properties("AWS::Logs::LogGroup", {"RetentionInDays": 7})
    template.has_resource_properties(
        "AWS::Events::Rule", {"State": "ENABLED_WITH_ALL_CLOUDTRAIL_MANAGEMENT_EVENTS"}
    )
    targets = {
        name: resource["Properties"]["Targets"][0]
        for name, resource in template.find_resources("AWS::Events::Rule").items()
    }
    assert targets["M2mEvents"]["Arn"] == targets["M2mBasicEvents"]["Arn"]
    form = targets["M2mEvents"]["InputTransformer"]
    basic = targets["M2mBasicEvents"]["InputTransformer"]
    assert form["InputTemplate"] == basic["InputTemplate"]
    assert form["InputPathsMap"]["client"].endswith(".requestParameters.client_id[0]")
    assert basic["InputPathsMap"]["client"].endswith(".additionalEventData.clientId")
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
    ("pool", "form_client", "basic_client", "grant", "status", "expected"),
    [
        pytest.param(
            "fixture-pool", "fixture-a", None, "client_credentials", 200, {"M2mEvents"}, id="form"
        ),
        pytest.param(
            "fixture-pool",
            None,
            "fixture-a",
            "client_credentials",
            200,
            {"M2mBasicEvents"},
            id="basic",
        ),
        pytest.param(
            "fixture-pool",
            "fixture-a",
            "fixture-a",
            "client_credentials",
            200,
            {"M2mEvents"},
            id="both",
        ),
        pytest.param(
            "fixture-pool",
            "other-client",
            None,
            "client_credentials",
            200,
            set(),
            id="form-outside",
        ),
        pytest.param(
            "fixture-pool",
            None,
            "other-client",
            "client_credentials",
            200,
            set(),
            id="basic-outside",
        ),
        pytest.param(
            "fixture-pool",
            "other-client",
            "fixture-a",
            "client_credentials",
            200,
            set(),
            id="form-outside-with-basic",
        ),
        pytest.param(
            "other-pool", "fixture-a", None, "client_credentials", 200, set(), id="wrong-pool"
        ),
        pytest.param(
            "fixture-pool", "fixture-a", None, "refresh_token", 200, set(), id="wrong-grant"
        ),
        pytest.param(
            "fixture-pool", "fixture-a", None, "client_credentials", 400, set(), id="error-status"
        ),
    ],
)
def test_cloudtrail_event_pattern_counts_only_successful_dev_client_credentials(
    m2m_template: Template,
    pool: str,
    form_client: str | None,
    basic_client: str | None,
    grant: str,
    status: int,
    expected: set[str],
) -> None:
    request: dict[str, JsonValue] = {"grant_type": [grant]}
    if form_client is not None:
        request["client_id"] = [form_client]
    fixture: JsonValue = {
        "source": "aws.cognito-idp",
        "detail-type": "AWS Service Event via CloudTrail",
        "detail": {
            "eventSource": "cognito-idp.amazonaws.com",
            "eventName": "Token_POST",
            "additionalEventData": {
                "userPoolId": pool,
                "requestParameters": request,
                "responseParameters": {"status": status},
                **({"clientId": basic_client} if basic_client is not None else {}),
            },
        },
    }
    matched = {
        name
        for name, resource in m2m_template.find_resources("AWS::Events::Rule").items()
        if _matches(resource["Properties"]["EventPattern"], fixture)
    }
    assert matched == expected


def _matches(pattern: object, event: JsonValue) -> bool:
    if isinstance(pattern, dict) and isinstance(event, dict):
        return all(
            _matches(value, event[name]) if name in event else value == [{"exists": False}]
            for name, value in pattern.items()
        )
    if isinstance(pattern, list):
        candidates = event if isinstance(event, list) else [event]
        return any(value in pattern for value in candidates)
    return False


@pytest.fixture
def funded_stage(monkeypatch: pytest.MonkeyPatch) -> Template:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    configured = replace(
        Targets.from_environment(), stage2=Stage2Settings(brevo_credit_capacity=300)
    )
    return _template(create_simulation_app(configured), "DevStage", "dev")


@pytest.mark.arch("§11")
def test_stage2_synthesizes_guard_alarms_and_credit_thresholds(
    stage2: Template, funded_stage: Template
) -> None:
    expected = {
        "SourcePayloadUnavailable",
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
        "Reputation.BounceRate",
        "Reputation.ComplaintRate",
        "ApproximateNumberOfMessagesVisible",
    }
    alarms = [
        entry["Properties"] for entry in stage2.find_resources("AWS::CloudWatch::Alarm").values()
    ]
    assert expected <= {alarm.get("MetricName") for alarm in alarms}
    assert {
        alarm["Properties"]["Threshold"]
        for alarm in funded_stage.find_resources("AWS::CloudWatch::Alarm").values()
        if alarm["Properties"].get("MetricName") == "BrevoCreditPercent"
    } == {50, 20, 5}
    error_alarms = stage2.find_resources(
        "AWS::CloudWatch::Alarm",
        {
            "Properties": {
                "MetricName": "Errors",
                "Statistic": "Sum",
                "Period": 300,
                "Threshold": 1,
                "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            }
        },
    )
    assert {
        alarm["Properties"]["Dimensions"][0]["Value"]["Ref"] for alarm in error_alarms.values()
    } == {_function_ref(stage2, "api")["Ref"], _function_ref(stage2, "email-events-ingress")["Ref"]}
    stage2.has_resource_properties(
        "AWS::Lambda::EventInvokeConfig",
        {
            "FunctionName": _function_ref(stage2, "email-events-ingress"),
            "MaximumRetryAttempts": 2,
            "MaximumEventAgeInSeconds": 21_600,
            "DestinationConfig": Match.absent(),
        },
    )


def _function_ref(template: Template, worker: str) -> dict[str, str]:
    return {
        "Ref": template.get_resource_id(
            "AWS::Lambda::Function", {"Properties": {"FunctionName": f"invoicing-dev-{worker}"}}
        )
    }


@pytest.mark.arch("§1.1 §7.1")
def test_stream_filter_excludes_other_deployments(infrastructure: App) -> None:
    destinations = (
        ("DevStage", "dev"),
        ("ProdStage", "certification"),
        ("ProdStage", "production"),
    )

    def unfiltered(stage: str, name: str) -> bool:
        template = _template(infrastructure, stage, name)
        mappings = template.find_resources("AWS::Lambda::EventSourceMapping")
        return bool(mappings) and all(
            "FilterCriteria" not in mapping["Properties"] for mapping in mappings.values()
        )

    assert all(unfiltered(stage, name) for stage, name in destinations)


@pytest.mark.arch("§3 §9")
@pytest.mark.parametrize(
    ("stage", "name", "enabled"),
    [
        ("ProdStage", "certification", False),
        ("ProdStage", "production", False),
        ("DevStage", "dev", True),
    ],
)
def test_certification_and_production_workloads_are_disabled(
    infrastructure: App, stage: str, name: str, enabled: bool
) -> None:
    template = _template(infrastructure, stage, name)
    mappings = template.find_resources("AWS::Lambda::EventSourceMapping")
    assert mappings and all(
        mapping["Properties"]["Enabled"] is enabled for mapping in mappings.values()
    )
    (reconcile_due,) = [
        rule["Properties"]
        for identifier, rule in template.find_resources("AWS::Events::Rule").items()
        if identifier.startswith("ReconcileDue")
    ]
    assert reconcile_due["State"] == ("ENABLED" if enabled else "DISABLED")
    template.has_resource_properties(
        "AWS::Events::Rule",
        {
            "ScheduleExpression": "rate(1 hour)",
            "State": "ENABLED" if enabled else "DISABLED",
        },
    )


@pytest.mark.arch("§11")
def test_every_alarm_notifies_the_operations_topic(stage2: Template) -> None:
    topic = stage2.get_resource_id(
        "AWS::SNS::Topic",
        {
            "Properties": {
                "TopicName": "invoicing-dev-alarms",
            }
        },
    )
    alarms = stage2.find_resources("AWS::CloudWatch::Alarm")
    assert alarms and all(
        alarm["Properties"]["AlarmActions"] == [{"Ref": topic}] for alarm in alarms.values()
    )
    stage2.has_resource_properties(
        "AWS::SNS::Topic",
        {
            "TopicName": "invoicing-dev-alarms",
            "KmsMasterKeyId": Match.any_value(),
        },
    )
    stage2.has_resource_properties(
        "AWS::SNS::Subscription",
        {
            "Protocol": "email",
            "TopicArn": {"Ref": topic},
        },
    )


@pytest.mark.arch("§11")
def test_operations_topic_allows_cloudwatch_to_publish_encrypted(
    stage2: Template,
    dev_foundation: Template,
) -> None:
    (data_key,) = [
        resource
        for identifier, resource in dev_foundation.find_resources("AWS::KMS::Key").items()
        if identifier.startswith("DataKey")
    ]
    statements = data_key["Properties"]["KeyPolicy"]["Statement"]
    assert any(
        statement["Effect"] == "Allow"
        and "cloudwatch.amazonaws.com" in statement.get("Principal", {}).get("Service", [])
        and {"kms:Decrypt", "kms:GenerateDataKey*"} <= set(_actions(statement))
        and statement["Condition"]["StringEquals"]["kms:EncryptionContext:aws:sns:topicArn"][
            "Fn::Join"
        ][1][-1].endswith(":invoicing-dev-alarms")
        for statement in statements
    )

    topic = stage2.get_resource_id(
        "AWS::SNS::Topic", {"Properties": {"TopicName": "invoicing-dev-alarms"}}
    )
    stage2.has_resource_properties(
        "AWS::SNS::TopicPolicy",
        {
            "Topics": [{"Ref": topic}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Effect": "Allow",
                                "Principal": {"Service": "cloudwatch.amazonaws.com"},
                                "Action": "sns:Publish",
                                "Condition": {
                                    "StringEquals": {"aws:SourceAccount": Match.any_value()}
                                },
                            }
                        )
                    ]
                )
            },
        },
    )


@pytest.mark.arch("§9")
def test_stage2_roles_follow_least_privilege(stage2: Template) -> None:
    signer = _role_policies(stage2, "signer")
    assert signer
    dynamo = {
        action
        for statement in signer
        for action in _actions(statement)
        if action.startswith("dynamodb:")
    }
    assert dynamo == {"dynamodb:GetItem"}
    assert any(
        "Invoicing" in dumps(statement["Resource"])
        for statement in signer
        if "dynamodb:GetItem" in _actions(statement)
    )
    assert "attempts/*" not in dumps(_role_policies(stage2, "api"))

    statements = [
        statement
        for policy in stage2.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]
    s3_keys = [
        statement
        for statement in statements
        if "kms:Decrypt" in _actions(statement)
        and "s3."
        in dumps(statement.get("Condition", {}).get("StringEquals", {}).get("kms:ViaService"))
    ]
    assert s3_keys and all(
        "kms:EncryptionContext:aws:s3:arn" in statement["Condition"]["StringEquals"]
        for statement in s3_keys
    )
    listings = [statement for statement in statements if "s3:ListBucket" in _actions(statement)]
    assert listings and all(
        statement.get("Condition", {}).get("StringLikeIfExists", {}).get("s3:prefix")
        for statement in listings
    )


def _role_policies(template: Template, component: str) -> list[dict[str, JsonValue]]:
    role = template.get_resource_id(
        "AWS::IAM::Role",
        {
            "Properties": {
                "RoleName": f"invoicing-dev-{component}",
            }
        },
    )
    return [
        statement
        for policy in template.find_resources(
            "AWS::IAM::Policy", {"Properties": {"Roles": [{"Ref": role}]}}
        ).values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
    ]


def _actions(statement: dict[str, JsonValue]) -> tuple[str, ...]:
    action = statement["Action"]
    if isinstance(action, str):
        return (action,)
    assert isinstance(action, list)
    return tuple(entry for entry in action if isinstance(entry, str))


@pytest.mark.arch("§9 §10.2")
def test_only_brevo_reconciler_can_read_brevo_api_key(stage2: Template) -> None:
    role = stage2.get_resource_id(
        "AWS::IAM::Role",
        {
            "Properties": {"RoleName": "invoicing-dev-brevo-reconciler"},
        },
    )
    policies = stage2.find_resources("AWS::IAM::Policy")
    matching = [
        record["Properties"]
        for record in policies.values()
        if "/email/brevo-api-key" in dumps(record)
    ]
    assert len(matching) == 1 and matching[0]["Roles"] == [{"Ref": role}]
    statements = matching[0]["PolicyDocument"]["Statement"]
    actions = {
        action
        for statement in statements
        for action in (
            [statement["Action"]] if isinstance(statement["Action"], str) else statement["Action"]
        )
    }
    assert actions >= {"ssm:GetParameter", "kms:Decrypt", "dynamodb:UpdateItem"}
    dynamo = [statement for statement in statements if "dynamodb:" in dumps(statement["Action"])]
    assert {
        (tuple(statement["Condition"]["ForAllValues:StringEquals"]["dynamodb:LeadingKeys"]), action)
        for statement in dynamo
        for action in _actions(statement)
    } == {
        (("CREDITS#BREVO",), "dynamodb:GetItem"),
        (("CREDITS#BREVO",), "dynamodb:UpdateItem"),
        (("CREDIT_RESERVATIONS#BREVO",), "dynamodb:Query"),
    }
    decrypt = next(statement for statement in statements if statement["Action"] == "kms:Decrypt")
    assert "ssm.us-east-1." in dumps(decrypt["Condition"]["StringEquals"]["kms:ViaService"])
    stage2.has_resource_properties(
        "AWS::Lambda::EventInvokeConfig",
        {
            "FunctionName": _function_ref(stage2, "brevo-reconciler"),
            "MaximumRetryAttempts": 0,
        },
    )


@pytest.mark.arch("§11")
def test_brevo_reconciliation_alarm_requires_capacity(
    stage2: Template, funded_stage: Template
) -> None:
    predicate = {"Properties": {"MetricName": "BrevoReconcileSucceeded"}}
    assert not stage2.find_resources("AWS::CloudWatch::Alarm", predicate)
    assert not stage2.find_resources(
        "AWS::CloudWatch::Alarm", {"Properties": {"MetricName": "BrevoCreditPercent"}}
    )
    template = funded_stage
    topic = template.get_resource_id(
        "AWS::SNS::Topic",
        {
            "Properties": {"TopicName": "invoicing-dev-alarms"},
        },
    )
    template.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "BrevoReconcileSucceeded",
            "Threshold": 1,
            "Period": 3600,
            "Statistic": "Sum",
            "EvaluationPeriods": 3,
            "DatapointsToAlarm": 3,
            "TreatMissingData": "breaching",
            "ComparisonOperator": "LessThanThreshold",
            "AlarmActions": [{"Ref": topic}],
        },
    )


@pytest.mark.arch("§9 §10.2")
def test_delivery_capacity_route_requires_documents_read_scope(stage2: Template) -> None:
    stage2.has_resource_properties(
        "AWS::ApiGatewayV2::Route",
        {
            "RouteKey": "GET /v1/issuers/{issuerId}/delivery-capacity",
            "AuthorizationScopes": ["invoicing/documents.read"],
        },
    )


@pytest.mark.arch("§9")
def test_codelabs_mapper_is_private_and_only_the_dev_api_can_invoke_its_alias(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    settings = Stage2Settings.read({"devCodelabsInvoiceIssuer": "codelabs-test"})
    app = create_simulation_app(replace(Targets.from_environment(), stage2=settings))
    template = _template(app, "DevStage", "dev")
    production = _template(app, "ProdStage", "production")
    alias = template.get_resource_id("AWS::Lambda::Alias", {"Properties": {"Name": "active"}})
    private_role = template.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-client-codelabs"}}
    )
    api_role = template.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-api"}}
    )
    template.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": "invoicing-dev-api",
            "Environment": {
                "Variables": {
                    "INVOICE_MAPPER_ARN": {"Ref": alias},
                    "INVOICE_MAPPER_CLIENT": Match.object_like({"Ref": Match.any_value()}),
                    "INVOICE_MAPPER_ISSUER": "codelabs-test",
                }
            },
        },
    )
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "Roles": [{"Ref": api_role}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        {
                            "Action": "lambda:InvokeFunction",
                            "Effect": "Allow",
                            "Resource": {"Ref": alias},
                        }
                    ]
                )
            },
        },
    )
    private_policies = template.find_resources(
        "AWS::IAM::Policy",
        {
            "Properties": {"Roles": [{"Ref": private_role}]},
        },
    )
    assert len(private_policies) == 1
    assert all(
        statement["Action"].startswith("logs:")
        if isinstance(statement["Action"], str)
        else all(action.startswith("logs:") for action in statement["Action"])
        for resource in private_policies.values()
        for statement in resource["Properties"]["PolicyDocument"]["Statement"]
    )
    assert "client-codelabs" not in dumps(template.find_resources("AWS::Lambda::Permission"))
    production.resource_count_is("AWS::Lambda::Alias", 0)


@pytest.mark.arch("§9 §10.5")
def test_ride_generator_only_accesses_fiscal_artifacts(stage2: Template) -> None:
    generator = stage2.get_resource_id(
        "AWS::Lambda::Function", {"Properties": {"FunctionName": "invoicing-dev-ride-generator"}}
    )
    role = stage2.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-ride-generator"}}
    )
    delivery_role = stage2.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-delivery-worker"}}
    )
    policy = dumps(
        stage2.find_resources("AWS::IAM::Policy", {"Properties": {"Roles": [{"Ref": role}]}})
    )
    assert all(
        needle in policy for needle in ("signed/*", "delivered/*", "s3:PutObject", "kms:ViaService")
    )
    assert all(
        needle not in policy
        for needle in (
            "dynamodb:",
            "ses:",
            "sqs:",
            "admissions/*",
            "authorized/*",
            "s3:PutObjectVersionTagging",
        )
    )
    stage2.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "Roles": [{"Ref": delivery_role}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        {
                            "Action": "lambda:InvokeFunction",
                            "Effect": "Allow",
                            "Resource": {"Fn::GetAtt": [generator, "Arn"]},
                        }
                    ]
                )
            },
        },
    )


@pytest.mark.arch("§1.1 §9 §10.1")
def test_dev_ses_wires_only_the_delivery_worker_and_exact_identities(
    stage2: Template, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = {
        "sender": "documents@example.invalid",
        "allowlist": {"fixture": ["mailbox@example.invalid"]},
    }
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    app = create_simulation_app(
        replace(Targets.from_environment(), stage2=Stage2Settings.read({"devSes": settings}))
    )
    dev = _template(app, "DevStage", "dev")
    stage2.resource_count_is("AWS::SES::ConfigurationSet", 0)
    _template(app, "ProdStage", "certification").resource_count_is("AWS::SES::ConfigurationSet", 0)
    _template(app, "ProdStage", "production").resource_count_is("AWS::SES::ConfigurationSet", 0)
    dev.has_resource_properties("AWS::SES::ConfigurationSet", {"Name": "invoicing-dev-delivery"})
    dev.has_resource_properties(
        "AWS::SES::ConfigurationSetEventDestination",
        {
            "ConfigurationSetName": {"Ref": Match.any_value()},
            "EventDestination": {
                "Enabled": True,
                "MatchingEventTypes": ["DELIVERY", "BOUNCE", "COMPLAINT", "DELIVERY_DELAY"],
                "SnsDestination": {"TopicARN": Match.any_value()},
            },
        },
    )
    topic_policy = dev.get_resource_id(
        "AWS::SNS::TopicPolicy",
        {
            "Properties": {
                "PolicyDocument": {
                    "Statement": Match.array_with(
                        [
                            Match.object_like(
                                {
                                    "Effect": "Allow",
                                    "Action": "sns:Publish",
                                    "Principal": {"Service": "ses.amazonaws.com"},
                                    "Resource": Match.any_value(),
                                    "Condition": {
                                        "StringEquals": {
                                            "aws:SourceAccount": Match.any_value(),
                                            "aws:SourceArn": {
                                                "Fn::Join": [
                                                    "",
                                                    [
                                                        "arn:",
                                                        {"Ref": "AWS::Partition"},
                                                        ":ses:us-east-1:111111111111:configuration-set/"
                                                        "invoicing-dev-delivery",
                                                    ],
                                                ],
                                            },
                                        },
                                    },
                                }
                            ),
                        ]
                    ),
                },
            }
        },
    )
    dev.has_resource(
        "AWS::SES::ConfigurationSetEventDestination",
        {"DependsOn": Match.array_with([topic_policy])},
    )
    assert [
        function["Properties"]["FunctionName"]
        for function in dev.find_resources("AWS::Lambda::Function").values()
        if "DEV_SES_PROFILE" in function["Properties"].get("Environment", {}).get("Variables", {})
    ] == ["invoicing-dev-delivery-worker"]
    role = dev.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-delivery-worker"}}
    )
    policies = dev.find_resources("AWS::IAM::Policy")
    grants = [
        (policy["Properties"]["Roles"], statement)
        for policy in policies.values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Action") == "ses:SendEmail"
    ]
    [(roles, statement)] = grants
    assert roles == [{"Ref": role}]
    assert statement["Condition"] == {
        "StringEquals": {"ses:FromAddress": "documents@example.invalid"},
        "ForAllValues:StringEquals": {"ses:Recipients": ["mailbox@example.invalid"]},
        "Null": {"ses:Recipients": "false"},
    }
    assert "identity/documents@example.invalid" in dumps(statement["Resource"])
    assert "configuration-set/invoicing-dev-delivery" in dumps(statement["Resource"])


@pytest.mark.arch("§9 §10.5")
def test_template_publisher_can_query_only_its_issuer_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    targets = Targets.from_environment()
    settings = Stage2Settings.read(
        {
            "devCodelabsInvoiceIssuer": "codelabs-test",
            "devTemplatePublisherRoleArn": (
                f"arn:aws:iam::{targets.dev_account}:role/aws-reserved/sso.amazonaws.com/"
                "AWSReservedSSO_InvoicingTemplatePublisherDev_0000000000000000"
            ),
        }
    )
    template = _template(
        create_simulation_app(replace(targets, stage2=settings)), "DevStage", "dev"
    )
    publisher = template.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-template-publisher"}}
    )
    template.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "Roles": [{"Ref": publisher}],
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like(
                            {
                                "Action": Match.array_with(["dynamodb:Query"]),
                                "Condition": {
                                    "ForAllValues:StringEquals": {
                                        "dynamodb:LeadingKeys": [
                                            "TEMPLATE#CERTIFICATION#codelabs-test"
                                        ],
                                    }
                                },
                            }
                        )
                    ]
                )
            },
        },
    )


@pytest.mark.arch("§9")
def test_table_access_scopes_workers_by_action_and_partition(stage2: Template) -> None:
    statements = [
        statement
        for statement in _role_policies(stage2, "outbox-publisher")
        if any(
            action.startswith("dynamodb:")
            and action
            not in {
                "dynamodb:DescribeStream",
                "dynamodb:GetRecords",
                "dynamodb:GetShardIterator",
                "dynamodb:ListStreams",
            }
            for action in _actions(statement)
        )
    ]
    assert {action for statement in statements for action in _actions(statement)} == {
        "dynamodb:GetItem",
        "dynamodb:UpdateItem",
    }
    assert all(
        _matches_partition_access(statement, action, ["DOC#*"])
        for statement in statements
        for action in _actions(statement)
    )


@pytest.mark.arch("§9")
def test_delivery_role_can_record_the_first_deferral_in_one_transaction(stage2: Template) -> None:
    statements = _role_policies(stage2, "delivery-worker")
    required = {
        "dynamodb:ConditionCheckItem": ["DOC#*"],
        "dynamodb:PutItem": ["DOC#*", "FEED#CERTIFICATION#*", "DEFERRED_EMAIL#CERTIFICATION#*"],
        "dynamodb:UpdateItem": ["DOC#*", "FEED#CERTIFICATION#*"],
    }
    assert all(
        any(_matches_partition_access(statement, action, partitions) for statement in statements)
        for action, partitions in required.items()
    )


def _matches_partition_access(
    statement: dict[str, JsonValue], action: str, partitions: list[str]
) -> bool:
    conditions: dict[str, object] = {
        "ForAllValues:StringLike": {"dynamodb:LeadingKeys": Match.array_with(partitions)},
        "Null": {"dynamodb:LeadingKeys": "false"},
    }
    if action != "dynamodb:GetItem":
        conditions["ForAnyValue:StringEquals"] = {
            "dynamodb:EnclosingOperation": ["TransactWriteItems"]
        }
    return (
        not Match.object_like({"Action": action, "Condition": conditions})
        .test(statement)
        .has_failed()
    )


@pytest.mark.arch("§7.1 §10.4")
def test_reconcile_record_failure_notifies_operations_after_one_error(stage2: Template) -> None:
    stage2.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "ReconcileRecordFailure",
            "Period": 300,
            "Statistic": "Sum",
            "EvaluationPeriods": 1,
            "Threshold": 1,
            "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "AlarmActions": Match.any_value(),
        },
    )


@pytest.mark.arch("§3 §9 §17 P-02")
def test_stage_two_upgrade_preserves_existing_route_identities(stage2: Template) -> None:
    routes = stage2.find_resources("AWS::ApiGatewayV2::Route")
    deployed = (
        "POST /v1/issuers/{issuerId}/invoices",
        "GET /v1/documents/{documentId}",
        "POST /v1/documents/{documentId}/download-urls",
        "GET /v1/issuers/{issuerId}/delivery-capacity",
        "GET /v1/issuers/{issuerId}/changes",
        "GET /v1/issuers/{issuerId}/snapshot",
        "POST /v1/issuers/{issuerId}/series/{seriesId}/gap-resolutions",
        "POST /v1/issuers/{issuerId}/credit-notes",
        "POST /v1/documents/{documentId}/deliveries",
        "POST /v1/documents/{documentId}/cancellation-requests",
        "POST /v1/documents/{documentId}/corrections",
    )
    assert (
        tuple(
            routes[f"PilotRoute{index}"]["Properties"]["RouteKey"] for index in range(len(deployed))
        )
        == deployed
    )
    assert len(routes) == len({route["Properties"]["RouteKey"] for route in routes.values()})


@pytest.mark.arch("§8")
def test_bulk_pressure_uses_fiscal_progress_and_queue_pressure(stage2: Template) -> None:
    alarms = stage2.find_resources("AWS::CloudWatch::Alarm")
    (alarm,) = (
        entry["Properties"] for key, entry in alarms.items() if key.startswith("BulkPressure")
    )
    assert alarm["EvaluationPeriods"] == 3
    metrics = dumps(alarm["Metrics"])
    assert all(
        field in metrics
        for field in (
            "BulkFiscalProgress",
            "ApproximateAgeOfOldestMessage",
            "ApproximateNumberOfMessagesVisible",
            "FILL(progress, 0)",
            "(depth > 20000) AND (FILL(deleted, 0) < 2 * FILL(sent, 0))",
            "age >= 360",
            "(FILL(sent, 0) > 3 * FILL(deleted, 0)) AND (depth > 1000)",
        )
    )
    sources = {
        metric["Id"]: metric["MetricStat"] for metric in alarm["Metrics"] if "MetricStat" in metric
    }
    assert all(
        sources[key]["Period"] == 300
        and sources[key]["Stat"] == "Sum"
        and sources[key]["Metric"]["MetricName"] == name
        for key, name in (("sent", "NumberOfMessagesSent"), ("deleted", "NumberOfMessagesDeleted"))
    )


@pytest.mark.arch("§7.5 §9")
def test_only_the_sweeper_deletes_admission_versions(stage2: Template) -> None:
    role = stage2.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": "invoicing-dev-admission-sweeper"}}
    )
    policies = [
        resource["Properties"]
        for kind in ("AWS::IAM::Policy", "AWS::IAM::ManagedPolicy")
        for resource in stage2.find_resources(kind).values()
    ]
    inline = [
        {**policy, "Roles": [{"Ref": name}]}
        for name, definition in stage2.find_resources("AWS::IAM::Role").items()
        for policy in definition["Properties"].get("Policies", [])
    ]
    grants = [
        policy.get("Roles")
        for policy in policies + inline
        for statement in policy["PolicyDocument"]["Statement"]
        if statement["Effect"] == "Allow"
        and "s3:DeleteObjectVersion" in _actions(statement)
        and "admissions/*" in dumps(statement["Resource"])
    ]
    assert grants == [[{"Ref": role}]]


@pytest.mark.arch("§7.5 §12")
def test_admission_sweep_alarms_notify_operations(stage2: Template) -> None:
    alarms = stage2.get_resource_id(
        "AWS::SNS::Topic", {"Properties": {"TopicName": "invoicing-dev-alarms"}}
    )
    worker = stage2.get_resource_id(
        "AWS::Lambda::Function", {"Properties": {"FunctionName": "invoicing-dev-admission-sweeper"}}
    )
    daily = {
        "Period": 86400,
        "EvaluationPeriods": 1,
        "Statistic": "Sum",
        "Threshold": 1,
        "ComparisonOperator": "GreaterThanOrEqualToThreshold",
        "AlarmActions": [{"Ref": alarms}],
    }
    stage2.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {**daily, "MetricName": "AdmissionSweepFailure", "Namespace": "Codelabs/Invoicing"},
    )
    stage2.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            **daily,
            "MetricName": "Errors",
            "Namespace": "AWS/Lambda",
            "Dimensions": [{"Name": "FunctionName", "Value": {"Ref": worker}}],
        },
    )


@pytest.mark.arch("§8")
def test_bulk_backlog_alarm_tracks_depth_level(stage2: Template) -> None:
    (alarm,) = (
        entry["Properties"]
        for key, entry in stage2.find_resources("AWS::CloudWatch::Alarm").items()
        if key.startswith("BulkBacklog")
    )
    assert alarm["MetricName"] == "ApproximateNumberOfMessagesVisible"
    assert "issuebulk" in dumps(alarm["Dimensions"]).lower()
    assert alarm["Threshold"] == 20000 and alarm["ComparisonOperator"] == "GreaterThanThreshold"
    assert alarm["Period"] == 300 and alarm["Statistic"] == "Maximum"
    assert alarm["EvaluationPeriods"] == 3 and alarm["TreatMissingData"] == "notBreaching"
    assert alarm["AlarmActions"]


@pytest.mark.arch("§6.1 §11")
def test_feed_conflict_alarm_uses_conflicts_per_write(stage2: Template) -> None:
    (alarm,) = (
        entry["Properties"]
        for key, entry in stage2.find_resources("AWS::CloudWatch::Alarm").items()
        if key.startswith("FeedWriteConflict")
    )
    assert alarm["EvaluationPeriods"] == 3 and alarm["TreatMissingData"] == "notBreaching"
    assert alarm["AlarmActions"] and alarm["Threshold"] == 1
    metrics = alarm["Metrics"]
    assert [entry["Expression"] for entry in metrics if "Expression" in entry] == [
        "IF((FILL(conflicts, 0) >= 10) AND (FILL(conflicts, 0) > 0.1 * FILL(writes, 0)), 1, 0)"
    ]
    assert {
        entry["Id"]: (source["Metric"]["MetricName"], source["Period"], source["Stat"])
        for entry in metrics
        if (source := entry.get("MetricStat"))
    } == {"conflicts": ("FeedWriteConflict", 300, "Sum"), "writes": ("FeedWrite", 300, "Sum")}


@pytest.mark.arch("§8 §11")
def test_reconciler_throttles_and_event_age_are_alarmed(stage2: Template) -> None:
    reconciler = _function_ref(stage2, "reconciler")
    reconciler_dimensions = [{"Name": "FunctionName", "Value": reconciler}]
    assert stage2.find_resources(
        "AWS::CloudWatch::Alarm",
        {
            "Properties": {
                "MetricName": "Throttles",
                "Dimensions": reconciler_dimensions,
            }
        },
    )
    stage2.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "AsyncEventAge",
            "Dimensions": reconciler_dimensions,
            "Statistic": "Maximum",
            "Threshold": 60_000,
            "Period": 60,
            "EvaluationPeriods": 2,
            "ComparisonOperator": "GreaterThanThreshold",
        },
    )
    stage2.has_resource_properties(
        "AWS::CloudWatch::Alarm",
        {
            "MetricName": "ReconcilePositionDeferred",
            "Threshold": 1,
            "Period": 60,
            "EvaluationPeriods": 3,
            "ComparisonOperator": "GreaterThanOrEqualToThreshold",
            "AlarmActions": Match.any_value(),
        },
    )


@pytest.mark.arch("§8")
@pytest.mark.parametrize(
    ("stage", "deployment"),
    [("DevStage", "dev"), ("ProdStage", "certification"), ("ProdStage", "production")],
)
def test_only_self_redriving_functions_allow_recursive_loops(
    infrastructure: App, stage: str, deployment: str
) -> None:
    functions = _template(infrastructure, stage, deployment).find_resources("AWS::Lambda::Function")
    allowed = sorted(
        function["Properties"]["FunctionName"]
        for function in functions.values()
        if function["Properties"].get("RecursiveLoop") == "Allow"
    )
    assert allowed == [
        f"invoicing-{deployment}-{component}"
        for component in (
            "admission-sweeper",
            "authorization-poller",
            "batch-importer",
            "issue-bulk",
            "issue-interactive",
            "reconciler",
        )
    ]


@pytest.mark.arch("§9")
def test_custody_only_grants_administration_to_a_dedicated_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    app = create_simulation_app(
        Targets.from_environment(), context={"invoicing:signingCustody": "dev"}
    )
    template = _template(app, "DevStage", "dev")
    scopes = {
        route["Properties"]["RouteKey"]: route["Properties"]["AuthorizationScopes"]
        for route in template.find_resources("AWS::ApiGatewayV2::Route").values()
        if "signing-" in route["Properties"]["RouteKey"]
    }
    assert scopes == {
        "POST /v1/issuers/{issuerId}/signing-credentials/{operation}": ["invoicing/custody.manage"]
    }
    clients = template.find_resources("AWS::Cognito::UserPoolClient")
    permissions = [entry["Properties"]["AllowedOAuthScopes"] for entry in clients.values()]
    assert (
        sum(len(grants) == 1 and "/custody.manage" in dumps(grants) for grants in permissions) == 1
    )
    assert "signatures.write" not in dumps(template.to_json())
    assert all(
        "/custody.manage" not in dumps(grants)
        for grants in permissions
        if "/documents.write" in dumps(grants)
    )
    provisioner = dumps(_role_policies(template, "custody"))
    assert "ssm:PutParameter" in provisioner and "ssm:GetParameter" not in provisioner
    assert "ssm:Overwrite" in provisioner and "s3:if-none-match" in provisioner
    assert "DOC#" not in provisioner
    assert all(
        "signing/" not in dumps(_role_policies(template, name))
        for name in ("issue-bulk", "issue-interactive", "custody")
    )


@pytest.mark.arch("§6.1 §9")
def test_feed_projection_is_opt_in_and_dev_only(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    app = create_simulation_app(
        Targets.from_environment(), context={"invoicing:deferredFeed": "dev"}
    )
    template = _template(app, "DevStage", "dev")
    configured = {
        entry["Properties"]["FunctionName"]
        for entry in template.find_resources("AWS::Lambda::Function").values()
        if entry["Properties"].get("Environment", {}).get("Variables", {}).get("DEFERRED_FEED")
        == "enabled"
    }
    assert configured == {
        f"invoicing-dev-{component}"
        for component in (
            "api",
            "admission-activator",
            "batch-importer",
            "issue-bulk",
            "issue-interactive",
            "authorization-poller",
            "delivery-worker",
            "reconciler",
            "outbox-publisher",
        )
    }
    assert "PENDING_FEED#CERTIFICATION#*" in dumps(template.to_json())
    assert "DEFERRED_FEED" not in dumps(_template(app, "ProdStage", "production").to_json())


@pytest.mark.arch("§1.1 §9 §10.4 §11")
def test_pilot_preflight_identifies_disabled_release_components(infrastructure: App) -> None:
    template = _template(infrastructure, "ProdStage", "production")

    failures = blockers(template)

    assert {"custody", "erp-audience", "mail-contingency", "reconciler", "outbox-publisher"} <= set(
        failures
    )
    assert "issue-interactive" in failures and "api" not in failures and "signer" not in failures
    assert "BrevoEventsOverdue" not in dumps(template.to_json())


@pytest.mark.arch("§1.1 §11")
@pytest.mark.parametrize(
    ("binding", "queue", "audience"),
    [
        ("Dispatch", "Interactive", "fixtureclient"),
        ("Unrelated", "Interactive", "fixtureclient"),
        ("Dispatch", "Bulk", "certification-disabled"),
    ],
)
def test_pilot_preflight_requires_the_mapping_of_the_expected_function(
    binding: str, queue: str, audience: str
) -> None:
    variables = {"DEPLOYMENT_ENVIRONMENT": "production", "FISCAL_ENVIRONMENT": "PRODUCTION"}
    dispatch = {
        "FunctionName": "invoicing-production-issue-interactive",
        "Environment": {"Variables": variables},
    }
    authorizer = {
        "Name": "M2mJwt",
        "AuthorizerType": "JWT",
        "JwtConfiguration": {"Audience": [audience]},
    }
    mapping = {
        "Enabled": True,
        "FunctionName": {"Ref": binding},
        "EventSourceArn": {"Fn::GetAtt": [queue, "Arn"]},
    }
    resources = {
        "Dispatch": {"Type": "AWS::Lambda::Function", "Properties": dispatch},
        "Interactive": {
            "Type": "AWS::SQS::Queue",
            "Properties": {"QueueName": dispatch["FunctionName"]},
        },
        "Authorizer": {"Type": "AWS::ApiGatewayV2::Authorizer", "Properties": authorizer},
        "Consumer": {"Type": "AWS::Lambda::EventSourceMapping", "Properties": mapping},
    }

    failures = blockers(Template.from_json({"Resources": resources}))

    assert ("issue-interactive" in failures) == (binding != "Dispatch" or queue != "Interactive")
    assert ("erp-audience" in failures) == (audience != "fixtureclient")
