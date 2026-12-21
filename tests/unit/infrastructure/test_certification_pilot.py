from dataclasses import replace
from pathlib import Path

import pytest
from aws_cdk.assertions import Template

from infra.app import create_app
from infra.pilot_api import API_ROUTES, CERTIFICATION_ROUTES
from infra.settings import Targets
from infra.stage2_settings import MANAGED_CERTIFICATION_CLIENT, Stage2Settings
from invoicing.handlers.m2m_route import READ, WRITE
from tests.unit.infrastructure.simulation_app import create_simulation_app
from tests.unit.infrastructure.test_stage2 import _template


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize(
    "audience", ["devAudiences", "productionAudiences", "certificationAudiences"]
)
def test_certification_marker_rejects_foreign_or_mixed_clients(audience: str) -> None:
    clients = [MANAGED_CERTIFICATION_CLIENT]
    if audience == "certificationAudiences":
        clients.append("another-client")
    with pytest.raises(ValueError, match="certification"):
        Stage2Settings.read({audience: clients})


@pytest.mark.arch("§1.1")
@pytest.mark.parametrize(
    "clients", [["custom-client"], ["certification-disabled", "custom-client"]]
)
def test_certification_rejects_unmanaged_audiences(clients: list[str]) -> None:
    with pytest.raises(ValueError, match="certification"):
        Stage2Settings.read({"certificationAudiences": clients})


@pytest.mark.arch("§1.1")
def test_certification_pilot_isolates_interactive_issuance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVOICING_CDK_TARGETS", Path("infra/targets.example.json").read_text())
    targets = Targets.from_environment()
    settings = replace(targets.stage2, certification_audiences=(MANAGED_CERTIFICATION_CLIENT,))
    with pytest.raises(ValueError, match="dev-celcer"):
        create_app(replace(targets, stage2=settings))
    production = create_app(targets).node.find_child("ProdStage")
    assert {child.node.id for child in production.node.children} == {
        "invoicing-production-foundation",
        "invoicing-production-stage2",
        "invoicing-prod-oidc",
    }
    pilot = create_simulation_app(replace(targets, stage2=settings))
    baseline = create_simulation_app(targets)
    _template(baseline, "ProdStage", "certification").resource_count_is(
        "AWS::ApiGatewayV2::Route", 0
    )
    disabled = _template(baseline, "ProdStage", "certification")
    disabled.resource_count_is("AWS::ApiGatewayV2::Api", 1)
    assert not any(
        disabled.find_resources(f"AWS::ApiGatewayV2::{resource}")
        for resource in ("Authorizer", "Integration", "Stage")
    )
    other_stages = (("DevStage", "dev"), ("ProdStage", "production"))
    assert all(
        _template(pilot, stage, name).to_json() == _template(baseline, stage, name).to_json()
        for stage, name in other_stages
    )
    template = _template(pilot, "ProdStage", "certification")
    assert all(
        template.get_resource_id(kind) == disabled.get_resource_id(kind)
        for kind in ("AWS::ApiGatewayV2::Api", "AWS::Cognito::UserPool")
    )
    _check_access(template)
    _check_workers(template)


def _check_access(template: Template) -> None:
    template.resource_count_is("AWS::CloudTrail::Trail", 0)
    template.resource_count_is("AWS::Cognito::UserPoolDomain", 1)
    client = template.get_resource_id("AWS::Cognito::UserPoolClient")
    template.has_resource_properties(
        "AWS::ApiGatewayV2::Authorizer", {"JwtConfiguration": {"Audience": [{"Ref": client}]}}
    )
    routes = template.find_resources("AWS::ApiGatewayV2::Route")
    assert API_ROUTES.keys() >= CERTIFICATION_ROUTES
    assert all(
        route["Properties"]["AuthorizationScopes"]
        == [READ if route["Properties"]["RouteKey"].startswith("GET ") else WRITE]
        for route in routes.values()
    )
    assert all(route["Properties"]["AuthorizationType"] == "JWT" for route in routes.values())
    assert {route["Properties"]["RouteKey"] for route in routes.values()} == {
        "GET /v1/documents/{documentId}",
        "POST /v1/documents/{documentId}/corrections",
        *(
            f"POST /v1/issuers/{{issuerId}}/{family}"
            for family in (
                "invoices",
                "credit-notes",
                "debit-notes",
                "purchase-settlements",
                "waybills",
                "withholding-certificates",
            )
        ),
    }


def _check_workers(template: Template) -> None:
    functions = template.find_resources("AWS::Lambda::Function")
    mappings = template.find_resources("AWS::Lambda::EventSourceMapping")
    assert {
        functions[mapping["Properties"]["FunctionName"]["Ref"]]["Properties"]["FunctionName"]
        for mapping in mappings.values()
        if mapping["Properties"]["Enabled"]
    } == {
        f"invoicing-certification-{worker}"
        for worker in (
            "issue-interactive",
            "authorization-poller",
            "outbox-publisher",
            "delivery-worker",
        )
    }
    rules = template.find_resources("AWS::Events::Rule")
    assert [
        name for name, rule in rules.items() if rule["Properties"].get("State") != "DISABLED"
    ] == [
        template.get_resource_id(
            "AWS::Events::Rule", {"Properties": {"ScheduleExpression": "rate(1 minute)"}}
        )
    ]
