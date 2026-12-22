from pathlib import Path

import pytest
from aws_cdk.assertions import Match, Template

from infra.app import create_app
from infra.settings import Targets
from invoicing.composition.dev_celcer import DEV_CELCER
from tests.unit.infrastructure.test_production_pilot import pilot_targets
from tests.unit.infrastructure.test_stage2 import _template

__all__ = ["pilot_targets"]

pytestmark = pytest.mark.arch("§11 §13")


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch) -> Template:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    app = create_app(Targets.from_environment(), context={"invoicing:devSri": "celcer"})
    return _template(app, "DevStage", DEV_CELCER)


def test_production_costs_reach_the_notifier(pilot_targets: Targets) -> None:
    _check_costs(_template(create_app(pilot_targets), "ProdStage", "production"), "production")


def test_development_costs_reach_the_notifier(development: Template) -> None:
    _check_costs(development, DEV_CELCER)
    development.has_resource_properties(
        "AWS::Lambda::Function",
        {
            "FunctionName": f"invoicing-{DEV_CELCER}-alarm-notifier",
            "Environment": {
                "Variables": Match.object_like(
                    {
                        "ALARM_ENVIRONMENT": "Desarrollo",
                        "ALARM_GATEWAY": Match.string_like_regexp("^https://example"),
                    }
                )
            },
        },
    )


def _check_costs(template: Template, deployment: str) -> None:
    name = f"invoicing-{deployment}-costs"
    topic = template.get_resource_id("AWS::SNS::Topic", {"Properties": {"TopicName": name}})
    notifier = template.get_resource_id(
        "AWS::Lambda::Function",
        {"Properties": {"FunctionName": f"invoicing-{deployment}-alarm-notifier"}},
    )
    (budget,) = (
        entry["Properties"] for entry in template.find_resources("AWS::Budgets::Budget").values()
    )
    assert budget["Budget"]["BudgetLimit"] == {"Amount": 10, "Unit": "USD"}
    assert [
        (alert["Notification"]["NotificationType"], alert["Notification"]["Threshold"])
        for alert in budget["NotificationsWithSubscribers"]
    ] == [("ACTUAL", 80), ("ACTUAL", 100), ("FORECASTED", 100)]
    assert all(
        alert["Subscribers"] == [{"Address": {"Ref": topic}, "SubscriptionType": "SNS"}]
        for alert in budget["NotificationsWithSubscribers"]
    )
    template.has_resource_properties(
        "AWS::SNS::Subscription",
        {
            "Protocol": "lambda",
            "TopicArn": {"Ref": topic},
            "Endpoint": {"Fn::GetAtt": [notifier, "Arn"]},
        },
    )
