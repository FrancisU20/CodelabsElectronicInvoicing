from json import dumps, loads
from pathlib import Path

import pytest
from aws_cdk.assertions import Template

from infra.app import create_app
from infra.settings import SETTINGS_VARIABLE, Targets
from invoicing.composition.production_pilot import BREVO_SEND_KEY, SEND_PARAMETER
from tests.unit.infrastructure.test_stage2 import _template
from tools.check_pilot_template import blockers

pytestmark = pytest.mark.arch("§1.1 §9 §10.2 §11")


@pytest.fixture
def pilot_targets(monkeypatch: pytest.MonkeyPatch) -> Targets:
    configuration = loads(Path("infra/targets.example.json").read_text())
    account = configuration["prodAccount"]
    configuration["stage2"].update(
        brevoCreditCapacity=300,
        productionPilot={
            "issuer": "issuer-one",
            "workerGeneration": 8,
            "writerRun": "a" * 32,
            "tableIdentity": "b" * 64,
            "tenant": "tenant-one",
            "sender": "sender@example.invalid",
            "publisherRoleArn": f"arn:aws:iam::{account}:role/aws-reserved/sso.amazonaws.com/"
            "AWSReservedSSO_InvoicingTemplatePublisherProd_0123456789abcdef",
        },
    )
    monkeypatch.setenv(SETTINGS_VARIABLE, dumps(configuration))
    return Targets.from_environment()


def _policy(template: Template, component: str) -> str:
    role = template.get_resource_id(
        "AWS::IAM::Role", {"Properties": {"RoleName": f"invoicing-production-{component}"}}
    )
    policies = template.find_resources(
        "AWS::IAM::Policy", {"Properties": {"Roles": [{"Ref": role}]}}
    )
    assert policies
    return dumps(policies)


def test_pilot_prepares_consumers_and_separates_access_without_opening_admission(
    pilot_targets: Targets,
) -> None:
    application = create_app(pilot_targets)
    template = _template(application, "ProdStage", "production")
    assert blockers(template) == ("erp-write-closed",)
    template.resource_count_is("AWS::Cognito::UserPoolClient", 2)
    template.resource_count_is("AWS::Lambda::EventSourceMapping", 6)
    _template(application, "ProdStage", "certification").resource_count_is(
        "AWS::Cognito::UserPoolClient", 0
    )
    certification = _template(application, "ProdStage", "certification")
    assert "BrevoReconciliationOverdue" not in dumps(certification.to_json())
    assert "BrevoReconciliationOverdue" in dumps(template.to_json())
    reader = _policy(template, "api")
    assert "dynamodb:PutItem" not in reader and "s3:PutObject" not in reader
    assert "ssm:PutParameter" not in reader and "certificates/" not in reader
    signer = _policy(template, "signer")
    assert '"StringNotEquals": {"aws:RequestTag/IssuerId": "issuer-one"}' in signer
    assert '"Effect": "Deny"' in signer
    custody = _policy(template, "custody")
    assert "certificates/issuer-one/" in custody and "ssm:GetParameter" not in custody
    assert "RECONCILE#PRODUCTION" in _policy(template, "reconciler")
    delivery = _policy(template, "delivery-worker")
    balance = _policy(template, "brevo-reconciler")
    assert (
        "ses:SendEmail" in delivery
        and SEND_PARAMETER in delivery
        and "brevo-api-key" not in delivery
    )
    assert "brevo-api-key" in balance and SEND_PARAMETER not in balance
    assert "ses:SendEmail" not in balance


def test_preflight_rejects_shared_credentials_and_mixed_scopes(pilot_targets: Targets) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    resources = template["Resources"].values()
    delivery = next(
        entry["Properties"]
        for entry in resources
        if entry.get("Properties", {}).get("FunctionName") == "invoicing-production-delivery-worker"
    )
    delivery["Environment"]["Variables"][BREVO_SEND_KEY] = (
        "/invoicing/production/email/brevo-api-key"
    )
    client = next(
        entry["Properties"]
        for entry in resources
        if entry["Type"] == "AWS::Cognito::UserPoolClient"
    )
    client["AllowedOAuthScopes"].append("invoicing/documents.write")
    assert {"erp-audience", "mail-contingency"} <= set(blockers(Template.from_json(template)))


def test_pilot_forbids_targeting_celcer(pilot_targets: Targets) -> None:
    with pytest.raises(ValueError, match="cannot target Celcer"):
        create_app(pilot_targets, context={"invoicing:devSri": "celcer"})


@pytest.mark.parametrize(
    "resource_type, blocker",
    [
        ("AWS::SNS::Subscription", "mail-contingency"),
        ("AWS::ApiGatewayV2::Route", "erp-audience"),
        ("AWS::Lambda::Function", "pilot-issuer"),
    ],
)
def test_preflight_rejects_incomplete_isolation_or_event_bindings(
    pilot_targets: Targets, resource_type: str, blocker: str
) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    resources = template["Resources"]
    selected = next(
        name
        for name, resource in resources.items()
        if resource["Type"] == resource_type
        and (
            resource["Properties"].get("Protocol") == "lambda"
            or resource["Properties"].get("RouteKey") == "POST /webhooks/brevo"
            or resource["Properties"].get("FunctionName") == "invoicing-production-api"
        )
    )
    if resource_type == "AWS::Lambda::Function":
        del resources[selected]["Properties"]["Environment"]["Variables"]["PRODUCTION_PILOT_ISSUER"]
    else:
        del resources[selected]
    assert blocker in blockers(Template.from_json(template))


@pytest.mark.parametrize(
    "component,setting,blocker",
    [
        ("delivery-worker", "EMAIL_CONTROL", "mail-contingency"),
        ("email-events-ingress", "EMAIL_CONTROL", "mail-contingency"),
        ("reconciler", "EMAIL_CONTROL", "mail-contingency"),
        ("reconciler", "BULK_RECOVERY_GROUPS", "pilot-issuer"),
        ("api", "PRODUCTION_PILOT_WORKER_GENERATION", "pilot-issuer"),
        ("template-publisher", "PRODUCTION_PILOT_TABLE_IDENTITY", "pilot-issuer"),
        ("custody", "PRODUCTION_PILOT_WRITER_RUN", "pilot-issuer"),
    ],
)
def test_preflight_rejects_missing_operating_controls(
    pilot_targets: Targets, component: str, setting: str, blocker: str
) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    function = next(
        entry["Properties"]
        for entry in template["Resources"].values()
        if entry.get("Properties", {}).get("FunctionName") == f"invoicing-production-{component}"
    )
    del function["Environment"]["Variables"][setting]
    assert blocker in blockers(Template.from_json(template))


def test_preflight_rejects_a_publisher_without_pending_intents(pilot_targets: Targets) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    mapping = next(
        entry["Properties"]
        for entry in template["Resources"].values()
        if "FilterCriteria" in entry.get("Properties", {})
    )
    filters = mapping["FilterCriteria"]["Filters"]
    mapping["FilterCriteria"]["Filters"] = [
        rule for rule in filters if "INTENT#" not in rule["Pattern"]
    ]
    assert "outbox-publisher" in blockers(Template.from_json(template))


@pytest.mark.arch("§7.4")
def test_only_pilot_writers_can_check_the_control_in_a_transaction(pilot_targets: Targets) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production")
    policies = template.find_resources("AWS::IAM::Policy")
    statements = [entry["Properties"]["PolicyDocument"]["Statement"] for entry in policies.values()]
    writers = [
        rules
        for rules in statements
        if any(
            "dynamodb:" + action in dumps(rules)
            for action in ("PutItem", "UpdateItem", "DeleteItem")
        )
    ]
    checks = [rule for rules in statements for rule in rules if "RESTORE#CONTROL" in dumps(rule)]
    assert len(writers) == len(checks) == 16
    assert all("RESTORE#CONTROL" in dumps(rules) for rules in writers)
    assert all(
        rule["Effect"] == "Allow"
        and rule["Action"] == "dynamodb:ConditionCheckItem"
        and rule["Condition"]
        == {
            "ForAllValues:StringEquals": {"dynamodb:LeadingKeys": ["RESTORE#CONTROL"]},
            "ForAnyValue:StringEquals": {"dynamodb:EnclosingOperation": ["TransactWriteItems"]},
            "Null": {"dynamodb:LeadingKeys": "false"},
        }
        for rule in checks
    )
