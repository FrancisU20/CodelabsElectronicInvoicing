from pathlib import Path
from tempfile import TemporaryDirectory

from aws_cdk import App, CliCredentialsStackSynthesizer, Stack, Stage
from aws_cdk import aws_lambda as lambda_

from infra.certification_resources import restrict_certification, restrict_production
from infra.ci_oidc_stack import CiOidcStack
from infra.deployment_names import (
    CERTIFICATION_FOUNDATION,
    DEV_CELCER_FOUNDATION,
    PRODUCTION_FOUNDATION,
)
from infra.evidence_stack import EvidenceStack
from infra.foundation_stack import FoundationStack
from infra.foundation_target import FoundationTarget
from infra.m2m_events import create_management_trail
from infra.management_trail import ManagementTrail
from infra.replication_target import ReplicationTarget
from infra.runtime_asset import SOURCE_ASSET, package_runtime
from infra.settings import Targets
from infra.stage2_settings import Stage2Settings
from infra.stage2_stack import Stage2Stack
from infra.stage2_target import Stage2Target
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


def create_app(
    targets: Targets, asset: Path = SOURCE_ASSET, *, context: dict[str, str] | None = None
) -> App:
    app = App(context=context)
    dev = Stage(app, "DevStage", env=targets.dev)
    destination = app.node.try_get_context("invoicing:devSri")
    if (
        destination not in (None, "celcer")
        or app.node.try_get_context("invoicing:loadRestartRun") is not None
    ):
        raise ValueError("Invalid dev SRI destination or fault injection")
    if destination == "celcer":
        if targets.stage2.production_pilot:
            raise ValueError("Production preparation cannot target Celcer")
        _create_celcer(dev, targets, asset)
        return app
    if targets.stage2.management_trail is ManagementTrail.CREATE:
        _create_audit(dev, targets)
    create_release_stages(app, dev, targets, asset)
    return app


def _create_audit(dev: Stage, targets: Targets) -> None:
    audit = Stack(
        dev,
        "invoicing-dev-stage2",
        stack_name="invoicing-dev-stage2",
        env=targets.dev,
        synthesizer=CliCredentialsStackSynthesizer(),
        termination_protection=True,
    )
    create_management_trail(audit)


def _create_celcer(dev: Stage, targets: Targets, asset: Path) -> None:
    isolated = FoundationStack(
        dev, FoundationTarget(DEV_CELCER_FOUNDATION, DEV_CELCER, targets.dev)
    )
    delivery = targets.stage2.dev_celcer_delivery
    settings = Stage2Settings(
        dev_celcer_delivery=delivery,
        dev_template_publisher_role_arn=targets.stage2.dev_template_publisher_role_arn
        if delivery
        else None,
        dev_codelabs_invoice_issuer=delivery.single_issuer() if delivery else None,
        alarm_email=targets.stage2.alarm_email,
        management_trail=ManagementTrail.EXISTING,
        token_alarm_threshold=targets.stage2.token_alarm_threshold,
        dev_bulk_recovery_groups=targets.stage2.dev_bulk_recovery_groups,
    )
    Stage2Stack(
        dev,
        Stage2Target(DEV_CELCER, FiscalEnvironment.CERTIFICATION, isolated, settings),
        lambda_.Code.from_asset(str(asset)),
    )


def create_release_stages(app: App, dev: Stage, targets: Targets, asset: Path) -> None:
    prod = Stage(app, "ProdStage", env=targets.prod)
    evidence = Stage(app, "EvidenceStage", env=targets.evidence)
    CiOidcStack(dev, targets.dev, production=False)
    _create_prod(prod, targets, asset)
    EvidenceStack(evidence, targets.evidence, targets.prod_account)


def _create_prod(stage: Stage, targets: Targets, asset: Path) -> None:
    certification = ReplicationTarget(
        "certification",
        targets.evidence_account,
        targets.evidence_region,
        targets.certification_key_arn,
    )
    production = ReplicationTarget(
        "production", targets.evidence_account, targets.evidence_region, targets.production_key_arn
    )
    certification_foundation = FoundationStack(
        stage,
        FoundationTarget(CERTIFICATION_FOUNDATION, "certification", targets.prod, certification),
    )
    production_foundation = FoundationStack(
        stage, FoundationTarget(PRODUCTION_FOUNDATION, "production", targets.prod, production)
    )
    certification_stage = Stage2Stack(
        stage,
        Stage2Target(
            "certification",
            FiscalEnvironment.CERTIFICATION,
            certification_foundation,
            targets.stage2,
        ),
        lambda_.Code.from_asset(str(asset)),
    )
    Stage2Stack(
        stage,
        Stage2Target(
            "production", FiscalEnvironment.PRODUCTION, production_foundation, targets.stage2
        ),
        lambda_.Code.from_asset(str(asset)),
    )
    restrict_certification(certification_foundation, certification_stage)
    restrict_production(production_foundation)
    CiOidcStack(stage, targets.prod, production=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="invoicing-arm64-") as directory:
        create_app(Targets.from_environment(), package_runtime(Path(directory))).synth()
