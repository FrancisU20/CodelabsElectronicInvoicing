from dataclasses import replace
from json import dumps

import pytest
from aws_cdk import Stack
from aws_cdk.assertions import Match, Template

from infra.alarm_mail import SENDER, SENDER_DOMAIN
from infra.alarm_portal import AlarmPortal
from infra.alarm_texts import ALARM_TEXTS
from infra.app import create_app
from infra.deployment_names import PRODUCTION_FOUNDATION
from infra.settings import Targets
from infra.stage2_alarms import BACKUP_MAIL
from invoicing.application.notices.alarm_origin import AlarmOrigin
from invoicing.application.notices.console_links import ConsoleLinks
from invoicing.application.notices.read_alarm import read_alarm
from invoicing.application.notices.render_alarm import render_alarm
from tests.unit.infrastructure.test_production_pilot import pilot_targets
from tests.unit.infrastructure.test_stage2 import _template

__all__ = ["pilot_targets"]

pytestmark = pytest.mark.arch("§7.1 §10.4 §11")
COMBINED = {
    "InvoiceRejected": {"RETURNED", "NOT_AUTHORIZED"},
    "InvoiceStuck": {
        "AdmissionPendingOverdue",
        "CommittedAdmissionOverdue",
        "ExpiredIntent",
        "ReconcileOverdue",
        "ReconcileRecordFailure",
    },
    "DecisionRequired": {"CONFLICT", "GAP_DECISION_REQUIRED", "SourcePayloadUnavailable"},
    "SigningUnavailable": {"SigningBlocked", "CertificateNotActive"},
    "FailedWork": {"ApproximateNumberOfMessagesVisible"},
    "MailUndelivered": {"UNCERTAIN", "DEFERRED_QUOTA", "IssuerEmailSuspended", "Errors"},
}
SINGLE = {
    "ApiFailures": ("5xx", 1, 1, "notBreaching"),
    "ReconcilerStoppedOrMailPaused": ("EmailControlClosed", 1, 6, "breaching"),
    "SesBounceCritical": ("Reputation.BounceRate", 0.08, 1, "notBreaching"),
    "SesComplaintCritical": ("Reputation.ComplaintRate", 0.004, 1, "notBreaching"),
    "CertificateExpiring": ("CertificateExpiring", 1, 1, "notBreaching"),
    "CustodyMonitorOverdue": ("CustodyMonitorSucceeded", 1, 3, "breaching"),
}


@pytest.fixture
def production(pilot_targets: Targets) -> Template:
    return _template(create_app(pilot_targets), "ProdStage", "production")


def test_production_alarms_notify_operations(production: Template, pilot_targets: Targets) -> None:
    recipient = pilot_targets.stage2.alarm_email
    topic = production.get_resource_id(
        "AWS::SNS::Topic", {"Properties": {"TopicName": "invoicing-production-alarms"}}
    )
    alarms = {
        key[:-8]: entry["Properties"]
        for key, entry in production.find_resources("AWS::CloudWatch::Alarm").items()
    }
    assert alarms.keys() == COMBINED.keys() | SINGLE.keys() | {BACKUP_MAIL}
    notifier = production.get_resource_id(
        "AWS::Lambda::Function",
        {"Properties": {"FunctionName": "invoicing-production-alarm-notifier"}},
    )
    assert all(
        alarm["AlarmActions"] == [{"Fn::GetAtt": [notifier, "Arn"]}] for alarm in alarms.values()
    )
    invoke = {
        "Properties": {
            "Principal": "lambda.alarms.cloudwatch.amazonaws.com",
            "FunctionName": {"Fn::GetAtt": [notifier, "Arn"]},
        }
    }
    assert len(production.find_resources("AWS::Lambda::Permission", invoke)) == len(alarms)
    production.has_resource_properties(
        "AWS::Lambda::EventInvokeConfig",
        {
            "FunctionName": {"Ref": notifier},
            "DestinationConfig": {"OnFailure": {"Destination": {"Ref": topic}}},
        },
    )
    production.has_resource_properties(
        "AWS::IAM::Policy",
        {
            "PolicyDocument": {
                "Statement": Match.array_with(
                    [
                        Match.object_like({"Action": "sns:Publish", "Resource": {"Ref": topic}}),
                        Match.object_like({"Action": ["kms:Decrypt", "kms:GenerateDataKey*"]}),
                        Match.object_like(
                            {
                                "Action": "ses:SendEmail",
                                "Resource": {
                                    "Fn::Join": [
                                        "",
                                        Match.array_with(
                                            [
                                                Match.string_like_regexp(
                                                    f":identity/{SENDER_DOMAIN}$"
                                                )
                                            ]
                                        ),
                                    ]
                                },
                                "Condition": {
                                    "StringEquals": {"ses:FromAddress": SENDER},
                                    "ForAllValues:StringEquals": {"ses:Recipients": [recipient]},
                                    "Null": {"ses:Recipients": "false"},
                                },
                            }
                        ),
                    ]
                )
            }
        },
    )
    assert {
        name: (
            alarms[name]["MetricName"],
            alarms[name]["Threshold"],
            alarms[name]["EvaluationPeriods"],
            alarms[name]["TreatMissingData"],
        )
        for name in SINGLE
    } == SINGLE
    assert alarms["CustodyMonitorOverdue"]["ComparisonOperator"] == "LessThanThreshold"
    assert alarms["ReconcilerStoppedOrMailPaused"]["Statistic"] == "Minimum"


def test_notifier_links_to_the_logs_of_its_account(pilot_targets: Targets) -> None:
    portal = AlarmPortal.read({"address": "https://example.awsapps.com/start", "role": "Operator"})
    targets = replace(pilot_targets, stage2=replace(pilot_targets.stage2, alarm_portal=portal))
    template = _template(create_app(targets), "ProdStage", "production")
    functions = {
        entry["Properties"]["FunctionName"]: entry["Properties"]
        for entry in template.find_resources("AWS::Lambda::Function").values()
        if "FunctionName" in entry["Properties"]
    }
    variables = functions["invoicing-production-alarm-notifier"]["Environment"]["Variables"]
    assert variables["ALARM_GATEWAY"] == (
        "https://example.awsapps.com/start/#/console"
        f"?account_id={targets.prod_account}&role_name=Operator&destination="
    )
    groups = {
        name.removeprefix("/aws/lambda/") for name in variables["ALARM_LOG_GROUPS"].split(",")
    }
    assert functions.keys() - groups == {
        "invoicing-production-alarm-notifier",
        "invoicing-production-template-publisher",
    }
    assert groups <= functions.keys()


@pytest.mark.parametrize(
    "value",
    [{"address": "https://example.com/start", "role": "Operator"}, {"role": "Operator"}, "portal"],
)
def test_untrusted_portal_is_rejected(value: object) -> None:
    with pytest.raises(ValueError):
        AlarmPortal.read(value)


@pytest.mark.parametrize("name", ALARM_TEXTS)
def test_alarm_text_becomes_a_complete_notice(name: str) -> None:
    text = ALARM_TEXTS[name]
    alarm = {
        "alarmName": name,
        "state": {"timestamp": "2026-12-22T02:30:00.000+0000"},
        "configuration": {"description": text.description},
    }
    origin = AlarmOrigin("Facturación", "Producción")
    links = ConsoleLinks("alarm-link", "logs-link")
    mail = render_alarm(read_alarm({"alarmData": alarm}), origin, links, "${title}|${action}")
    assert mail.subject == f"Facturación: {text.title}"
    assert mail.text.splitlines() == [
        text.title,
        "Facturación, Producción",
        "",
        f"Qué pasó: {text.happened}",
        "Cuándo: 21/12/2026, 21:30, hora de Ecuador",
        f"Qué hacer: {text.action}",
        f"Urgencia: {text.urgency}",
        "",
        "Revisar en AWS: alarm-link",
        f"Alarma: {name}",
    ]


@pytest.mark.parametrize("name", COMBINED)
def test_combined_alarm_fires_on_any_of_its_signals(production: Template, name: str) -> None:
    (alarm,) = (
        entry["Properties"]
        for key, entry in production.find_resources("AWS::CloudWatch::Alarm").items()
        if key[:-8] == name
    )
    sources = {
        entry["Id"]: entry["MetricStat"]["Metric"]["MetricName"]
        for entry in alarm["Metrics"]
        if "MetricStat" in entry
    }
    (total,) = (entry["Expression"] for entry in alarm["Metrics"] if "Expression" in entry)
    assert set(sources.values()) == COMBINED[name]
    assert set(total.split(" + ")) == {f"FILL({signal}, 0)" for signal in sources}
    assert alarm["Threshold"] == alarm["EvaluationPeriods"] == 1


def test_backup_mail_alarm_watches_credit_failures_and_silence(production: Template) -> None:
    alarm = production.to_json()["Resources"]
    (properties,) = (
        entry["Properties"] for name, entry in alarm.items() if name[:-8] == BACKUP_MAIL
    )
    sources = {
        entry["Id"]: (entry["MetricStat"]["Metric"]["MetricName"], entry["MetricStat"]["Stat"])
        for entry in properties["Metrics"]
        if "MetricStat" in entry
    }
    assert sources == {
        "credit": ("BrevoCreditPercent", "Minimum"),
        "failed": ("BrevoReportFailed", "Sum"),
        "current": ("BrevoEventsCurrent", "Sum"),
    }
    (risk,) = (entry["Expression"] for entry in properties["Metrics"] if "Expression" in entry)
    assert "FILL(credit, 0) < 20" in risk and "FILL(current, 0) < 1" in risk
    assert properties["TreatMissingData"] == "breaching"


def test_failed_work_covers_every_dead_letter_queue(production: Template) -> None:
    queues = {
        entry["Properties"]["QueueName"]
        for entry in production.find_resources("AWS::SQS::Queue").values()
        if entry["Properties"]["QueueName"].endswith("-dlq")
    }
    alarms = dumps(production.find_resources("AWS::CloudWatch::Alarm"))
    assert len(queues) == 7
    assert all(f'"{name}"' in alarms for name in queues)


def test_foundation_keeps_the_staging_export_used_by_the_installed_stack(
    pilot_targets: Targets,
) -> None:
    stage = create_app(pilot_targets).node.find_child("ProdStage")
    foundation = stage.node.find_child(PRODUCTION_FOUNDATION)
    assert isinstance(foundation, Stack)
    exports = Template.from_stack(foundation).to_json()["Outputs"]
    assert any(name.startswith("ExportsOutputRefStaging") for name in exports)
