from dataclasses import replace

import pytest

from infra.api_domain import ApiDomain
from infra.app import create_app
from infra.settings import Targets
from infra.stage2_settings import Stage2Settings
from tests.unit.infrastructure.test_production_pilot import pilot_targets
from tests.unit.infrastructure.test_stage2 import _template
from tools.check_pilot_template import blockers

__all__ = ["pilot_targets"]

pytestmark = pytest.mark.arch("§3 §9")
NAME = "api.example.com"


def _certificate(account: str, region: str = "us-east-1") -> str:
    return f"arn:aws:acm:{region}:{account}:certificate/{'0' * 8}-0000-0000-0000-{'0' * 12}"


def _with_domain(targets: Targets, certificate: str) -> Targets:
    domain = ApiDomain.read({"name": NAME, "certificateArn": certificate})
    return replace(targets, stage2=replace(targets.stage2, api_domain=domain))


def test_domain_serves_the_same_api_and_keeps_its_checks(pilot_targets: Targets) -> None:
    targets = _with_domain(pilot_targets, _certificate(pilot_targets.prod_account))
    template = _template(create_app(targets), "ProdStage", "production")
    template.has_resource_properties(
        "AWS::ApiGatewayV2::DomainName",
        {
            "DomainName": NAME,
            "DomainNameConfigurations": [
                {
                    "CertificateArn": _certificate(targets.prod_account),
                    "EndpointType": "REGIONAL",
                    "SecurityPolicy": "TLS_1_2",
                }
            ],
        },
    )
    (api,) = template.find_resources("AWS::ApiGatewayV2::Api")
    (mapping,) = template.find_resources("AWS::ApiGatewayV2::ApiMapping").values()
    assert mapping["Properties"]["ApiId"] == {"Ref": api}
    assert blockers(template) == ("erp-write-closed",)


def test_without_settings_the_template_has_no_domain(pilot_targets: Targets) -> None:
    template = _template(create_app(pilot_targets), "ProdStage", "production")
    template.resource_count_is("AWS::ApiGatewayV2::DomainName", 0)


@pytest.mark.parametrize(
    "certificate", [_certificate("9" * 12), _certificate("222222222222", "us-west-2")]
)
def test_foreign_certificate_is_rejected(pilot_targets: Targets, certificate: str) -> None:
    with pytest.raises(ValueError, match="another account or region"):
        create_app(_with_domain(pilot_targets, certificate))


@pytest.mark.parametrize(
    "value",
    [
        {"name": "https://api.example.com", "certificateArn": _certificate("1" * 12)},
        {"name": NAME, "certificateArn": "arn"},
        {"name": NAME},
        NAME,
    ],
)
def test_invalid_domain_settings_are_rejected(value: object) -> None:
    with pytest.raises(ValueError, match=r"stage2\.apiDomain"):
        ApiDomain.read(value)


def test_domain_requires_production() -> None:
    domain = ApiDomain(NAME, _certificate("1" * 12))
    with pytest.raises(ValueError, match="requires production"):
        Stage2Settings(api_domain=domain)
