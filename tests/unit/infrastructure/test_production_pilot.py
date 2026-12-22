from json import dumps, loads
from os import environ
from pathlib import Path
from re import findall

import pytest
from aws_cdk.assertions import Template

from infra.app import create_app
from infra.settings import SETTINGS_VARIABLE, Targets
from invoicing.adapters.recovery.stage2_package import read_package
from invoicing.composition.production_pilot import BREVO_PARAMETER, BREVO_SEND_KEY, PILOT_READER
from invoicing.domain.document_family import DocumentFamily
from tests.unit.infrastructure.test_stage2 import _template
from tools.check_pilot_template import WORKER_PREFIX, blockers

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
    assert not any(
        "certification" in child.node.id
        for child in application.node.find_child("ProdStage").node.children
    )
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
    assert BREVO_PARAMETER == "/invoicing/production/email/brevo-api-key"
    assert "ses:SendEmail" in delivery and BREVO_PARAMETER in delivery
    assert BREVO_PARAMETER in balance
    assert "brevo-send-key" not in dumps(template.to_json())
    assert BREVO_PARAMETER not in _policy(template, "email-events-ingress")
    assert "ses:SendEmail" not in balance
    assert (
        "BREVO_REPORT#PRODUCTION#issuer-one" in delivery
        and "BREVO_REPORT#PRODUCTION#issuer-one" in balance
    )
    assert "deliveries/PRODUCTION/*/*/*.result.json" in balance and "suppressions/*" in balance
    assert "signed/*" not in balance and "kms:EncryptionContext:deliveryRequest" not in balance
    assert "s3:PutObjectTagging" not in balance and "EMAIL_SUSPENSION#*" not in balance
    assert "REPUTATION#PRODUCTION#issuer-one" in balance


def test_preflight_rejects_split_credentials_and_mixed_scopes(pilot_targets: Targets) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    resources = template["Resources"].values()
    delivery = next(
        entry["Properties"]
        for entry in resources
        if entry.get("Properties", {}).get("FunctionName") == "invoicing-production-delivery-worker"
    )
    delivery["Environment"]["Variables"][BREVO_SEND_KEY] = (
        "/invoicing/production/email/brevo-send-key"
    )
    client = next(
        entry["Properties"]
        for entry in resources
        if entry["Type"] == "AWS::Cognito::UserPoolClient"
    )
    client["AllowedOAuthScopes"].append("invoicing/documents.write")
    assert {"erp-audience", "mail-contingency"} <= set(blockers(Template.from_json(template)))


@pytest.mark.parametrize("fault", ["additional-reader", "missing-service", "wildcard"])
def test_preflight_rejects_unsafe_brevo_access(pilot_targets: Targets, fault: str) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production")
    policies = template.find_resources("AWS::IAM::Policy")
    reader = next(name for name, policy in policies.items() if BREVO_PARAMETER in dumps(policy))
    modified = template.to_json()
    policy = modified["Resources"][reader]["Properties"]
    if fault == "additional-reader":
        role = template.get_resource_id(
            "AWS::IAM::Role", {"Properties": {"RoleName": WORKER_PREFIX + "email-events-ingress"}}
        )
        policy["Roles"].append({"Ref": role})
    elif fault == "wildcard":
        ingress = next(name for name, entry in policies.items() if "brevo-webhook" in dumps(entry))
        statements = modified["Resources"][ingress]["Properties"]["PolicyDocument"]["Statement"]
        statements.extend(
            [
                {"Effect": "Allow", "Action": "ssm:GetParameter", "Resource": "*"},
                {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "*"},
            ]
        )
    else:
        grant = next(
            rule
            for rule in policy["PolicyDocument"]["Statement"]
            if rule["Action"] == "kms:Decrypt" and BREVO_PARAMETER in dumps(rule)
        )
        del grant["Condition"]["StringEquals"]["kms:ViaService"]
    assert "mail-contingency" in blockers(Template.from_json(modified))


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
        ("signer", PILOT_READER, "certificate-reader"),
        ("signer", "CERTIFICATE_ROLE", "certificate-reader"),
        ("delivery-worker", "EMAIL_CONTROL", "mail-contingency"),
        ("delivery-worker", BREVO_SEND_KEY, "mail-contingency"),
        ("brevo-reconciler", "BREVO_API_KEY", "mail-contingency"),
        ("brevo-reconciler", "MAIL_DATA_KEY", "mail-contingency"),
        ("brevo-reconciler", "RECIPIENT_HMAC_KEY", "mail-contingency"),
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


SOURCE_TABLE = "invoicing-production"
RESTORED_TABLE = SOURCE_TABLE + "-restore-" + "a" * 32
STREAM_SUFFIX = "/stream/2026-12-20T10:00:00.000"


def _restored_template(monkeypatch: pytest.MonkeyPatch, arn: str) -> Template:
    configuration = loads(environ[SETTINGS_VARIABLE])
    configuration["stage2"]["productionPilot"]["restoredStreamArn"] = arn + STREAM_SUFFIX
    monkeypatch.setenv(SETTINGS_VARIABLE, dumps(configuration))
    return _template(create_app(Targets.from_environment()), "ProdStage", "production")


def _table_arn(targets: Targets) -> str:
    return f"arn:aws:dynamodb:{targets.write_region}:{targets.prod_account}:table/{RESTORED_TABLE}"


@pytest.mark.arch("§7.4 §17 P-12")
def test_pilot_routes_every_table_consumer_and_permission_to_the_restored_stream(
    pilot_targets: Targets, monkeypatch: pytest.MonkeyPatch
) -> None:
    arn = _table_arn(pilot_targets)
    stream = arn + STREAM_SUFFIX
    template = _restored_template(monkeypatch, arn)
    assert blockers(template) == ("erp-write-closed",)
    package = read_package(dumps(template.to_json()).encode(), WORKER_PREFIX)
    assert package.destination and package.destination.stream == stream
    assert len(package.workers) == 18
    assert arn + "/index/GSI_DUE" in _policy(template, "reconciler")
    assert stream in _policy(template, "outbox-publisher")
    assert all(arn in _policy(template, name) for name in ("signer", "template-publisher"))


@pytest.mark.parametrize("fault", ["variables", "index", "permission"])
@pytest.mark.arch("§7.4 §17 P-12")
def test_pilot_preflight_rejects_a_mixed_table_route(
    pilot_targets: Targets, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    arn = _table_arn(pilot_targets)
    if fault == "variables":
        template = _template(create_app(pilot_targets), "ProdStage", "production")
        workers = template.find_resources("AWS::Lambda::Function").values()
        variables = (worker["Properties"]["Environment"]["Variables"] for worker in workers)
        reference = next(
            settings["STATE_TABLE"] for settings in variables if "STATE_TABLE" in settings
        )
        encoded = dumps(template.to_json()).replace(dumps(reference), dumps(RESTORED_TABLE))
    else:
        template = _restored_template(monkeypatch, arn)
        resource = arn + "/index/GSI_DUE" if fault == "index" else arn
        original = resource.replace(RESTORED_TABLE, SOURCE_TABLE)
        encoded = dumps(template.to_json()).replace(dumps(resource), dumps(original), 1)
    assert "pilot-route" in blockers(Template.from_json(loads(encoded)))
    with pytest.raises(ValueError, match="pilot"):
        read_package(encoded.encode(), WORKER_PREFIX)


@pytest.mark.parametrize("fault", ["account", "region", "run"])
def test_pilot_rejects_a_foreign_restored_stream(
    pilot_targets: Targets, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    account = pilot_targets.dev_account if fault == "account" else pilot_targets.prod_account
    region = "us-west-2" if fault == "region" else pilot_targets.write_region
    table = RESTORED_TABLE[:-1] + "b" if fault == "run" else RESTORED_TABLE
    with pytest.raises(ValueError, match="pilot"):
        _restored_template(monkeypatch, f"arn:aws:dynamodb:{region}:{account}:table/{table}")


@pytest.mark.parametrize("redirect_name", [False, True])
def test_pilot_rejects_reader_redirected_to_another_stack_role(
    pilot_targets: Targets, redirect_name: bool
) -> None:
    document = _template(create_app(pilot_targets), "ProdStage", "production").to_json()
    signer = next(
        entry["Properties"]
        for entry in document["Resources"].values()
        if entry.get("Properties", {}).get("FunctionName") == WORKER_PREFIX + "signer"
    )
    variables = signer["Environment"]["Variables"]
    variables["CERTIFICATE_ROLE"] = signer["Role"]
    if redirect_name:
        variables[PILOT_READER] = {"Ref": signer["Role"]["Fn::GetAtt"][0]}
    assert "certificate-reader" in blockers(Template.from_json(document))


@pytest.mark.parametrize("restored", [False, True])
def test_invoice_pilot_limits_writes_on_source_and_restored_table(
    pilot_targets: Targets,
    monkeypatch: pytest.MonkeyPatch,
    restored: bool,
) -> None:
    configuration = loads(environ[SETTINGS_VARIABLE])
    configuration["stage2"]["productionPilot"].update(
        issuer="codelabs", tenant="codelabs", invoiceSeries="001-001"
    )
    monkeypatch.setenv(SETTINGS_VARIABLE, dumps(configuration))
    template = (
        _restored_template(monkeypatch, _table_arn(pilot_targets))
        if restored
        else _template(create_app(Targets.from_environment()), "ProdStage", "production")
    )
    assert blockers(template) == ()
    policy = _policy(template, "api")
    assert "admissions/PRODUCTION/codelabs/*" in policy
    assert set(findall(r"SERIES#PRODUCTION#[?]+#[0-9#*]+", policy)) == {
        f"SERIES#PRODUCTION#?????????????#001#001#{kind}" for kind in DocumentFamily
    }
    writes = {
        entry["Properties"]["RouteKey"]
        for entry in template.find_resources("AWS::ApiGatewayV2::Route").values()
        if entry["Properties"].get("AuthorizationScopes") == ["invoicing/documents.write"]
    }
    assert writes == {
        "POST /v1/issuers/{issuerId}/invoices",
        "POST /v1/issuers/{issuerId}/credit-notes",
        "POST /v1/issuers/{issuerId}/debit-notes",
        "POST /v1/issuers/{issuerId}/purchase-settlements",
        "POST /v1/issuers/{issuerId}/waybills",
        "POST /v1/issuers/{issuerId}/withholding-certificates",
        "POST /v1/issuers/{issuerId}/batches",
        "POST /v1/documents/{documentId}/corrections",
        "POST /v1/documents/{documentId}/deliveries",
        "POST /v1/documents/{documentId}/cancellation-requests",
    }
    assert not any(
        forbidden in policy
        for forbidden in ("claim/", "staging", "dynamodb:DeleteItem", "manifests/")
    )
    broadened = dumps(template.to_json()).replace(
        "admissions/PRODUCTION/codelabs/*", "admissions/*"
    )
    assert "pilot-route" in blockers(Template.from_json(loads(broadened)))
    batch = dumps(template.to_json()).replace(
        "SERIES#PRODUCTION#?????????????#001#001#01", "CLIENT#*"
    )
    missing_profile = dumps(template.to_json()).replace("CLIENT#*", "DOC#*")
    with pytest.raises(ValueError, match="invoice read partitions"):
        read_package(missing_profile.encode(), WORKER_PREFIX)
    missing_key = dumps(template.to_json()).replace("kms:GenerateDataKey", "kms:DescribeKey")
    with pytest.raises(ValueError, match="Incomplete pilot"):
        read_package(missing_key.encode(), WORKER_PREFIX)
    with pytest.raises(ValueError, match="invoice partitions"):
        read_package(batch.encode(), WORKER_PREFIX)
    package = template.to_json()
    api = next(
        entry["Properties"]
        for entry in package["Resources"].values()
        if entry.get("Properties", {}).get("FunctionName") == "invoicing-production-api"
    )
    api["Environment"]["Variables"]["PRODUCTION_PILOT_INVOICE_CLIENT"] = {"Ref": "OtherClient"}
    assert {"pilot-route", "erp-audience"} <= set(blockers(Template.from_json(package)))


@pytest.mark.parametrize("series", ["001-002", None])
def test_invoice_pilot_rejects_an_unapproved_series(
    pilot_targets: Targets, monkeypatch: pytest.MonkeyPatch, series: str | None
) -> None:
    configuration = loads(environ[SETTINGS_VARIABLE])
    configuration["stage2"]["productionPilot"].update(
        issuer="codelabs", tenant="codelabs", invoiceSeries=series
    )
    monkeypatch.setenv(SETTINGS_VARIABLE, dumps(configuration))
    with pytest.raises(ValueError):
        Targets.from_environment()


def test_production_mail_is_limited_to_its_sender_in_the_verified_domain(
    pilot_targets: Targets,
) -> None:
    pilot = pilot_targets.stage2.production_pilot
    assert pilot is not None
    template = _template(create_app(pilot_targets), "ProdStage", "production")
    (grant,) = (
        statement
        for policy in template.find_resources("AWS::IAM::Policy").values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if statement.get("Condition") == {"StringEquals": {"ses:FromAddress": pilot.sender}}
    )
    resources = dumps(grant["Resource"])
    assert f':identity/{pilot.sender.rpartition("@")[2]}"' in resources
    assert f"identity/{pilot.sender}" not in resources


def test_authorization_worker_reads_the_issuer_profile_without_changing_it(
    pilot_targets: Targets,
) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production")
    actions = {
        statement["Action"]
        for policy in loads(_policy(template, "authorization-poller")).values()
        for statement in policy["Properties"]["PolicyDocument"]["Statement"]
        if '"ISSUER#*"' in dumps(statement)
    }
    assert actions == {"dynamodb:GetItem"}
