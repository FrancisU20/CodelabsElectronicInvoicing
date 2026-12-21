from pathlib import Path

import pytest
from aws_cdk import App, Stack
from aws_cdk.assertions import Template

from infra.app import create_app
from infra.deployment_names import DEV_CELCER_FOUNDATION
from infra.settings import SETTINGS_VARIABLE, Targets
from tests.unit.infrastructure.simulation_app import create_simulation_app


@pytest.fixture(scope="module")
def infrastructure() -> App:
    return create_simulation_app(
        Targets(
            dev_account="111111111111",
            prod_account="222222222222",
            evidence_account="333333333333",
            write_region="us-east-1",
            evidence_region="us-west-2",
            certification_key_arn=(
                "arn:aws:kms:us-west-2:333333333333:key/11111111-1111-1111-1111-111111111111"
            ),
            production_key_arn=(
                "arn:aws:kms:us-west-2:333333333333:key/22222222-2222-2222-2222-222222222222"
            ),
        )
    )


@pytest.fixture
def dev_foundation(infrastructure: App) -> Template:
    return Template.from_stack(_stack(infrastructure, "DevStage", "invoicing-dev-foundation"))


@pytest.fixture
def celcer_foundation(monkeypatch: pytest.MonkeyPatch) -> Template:
    monkeypatch.setenv(SETTINGS_VARIABLE, Path("infra/targets.example.json").read_text())
    app = create_app(Targets.from_environment(), context={"invoicing:devSri": "celcer"})
    return Template.from_stack(_stack(app, "DevStage", DEV_CELCER_FOUNDATION))


@pytest.fixture
def prod_foundation(infrastructure: App) -> Template:
    return Template.from_stack(
        _stack(infrastructure, "ProdStage", "invoicing-production-foundation")
    )


@pytest.fixture
def certification_foundation(infrastructure: App) -> Template:
    return Template.from_stack(
        _stack(infrastructure, "ProdStage", "invoicing-certification-foundation")
    )


@pytest.fixture
def prod_oidc(infrastructure: App) -> Template:
    return Template.from_stack(_stack(infrastructure, "ProdStage", "invoicing-prod-oidc"))


@pytest.fixture
def dev_oidc(infrastructure: App) -> Template:
    return Template.from_stack(_stack(infrastructure, "DevStage", "invoicing-dev-oidc"))


@pytest.fixture
def evidence(infrastructure: App) -> Template:
    return Template.from_stack(_stack(infrastructure, "EvidenceStage", "invoicing-evidence"))


def _stack(app: App, stage_id: str, stack_id: str) -> Stack:

    child = app.node.find_child(stage_id).node.find_child(stack_id)
    assert isinstance(child, Stack)
    return child
