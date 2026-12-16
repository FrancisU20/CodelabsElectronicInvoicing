from pathlib import Path
from tempfile import TemporaryDirectory

from aws_cdk import App, Stage
from aws_cdk import aws_lambda as lambda_

from infra.certification_resources import restrict_certification
from infra.ci_oidc_stack import CiOidcStack
from infra.deployment_names import CERTIFICATION_FOUNDATION, DEV_FOUNDATION, PRODUCTION_FOUNDATION
from infra.evidence_stack import EvidenceStack
from infra.foundation_stack import FoundationStack
from infra.foundation_target import FoundationTarget
from infra.replication_target import ReplicationTarget
from infra.runtime_asset import SOURCE_ASSET, package_runtime
from infra.settings import Targets
from infra.simulator_stack import SimulatorStack
from infra.stage2_stack import Stage2Stack
from infra.stage2_target import Stage2Target
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


def create_app(
    targets: Targets, asset: Path = SOURCE_ASSET, *, context: dict[str, str] | None = None
) -> App:
    app = App(context=context)
    dev = Stage(app, "DevStage", env=targets.dev)
    prod = Stage(app, "ProdStage", env=targets.prod)
    evidence = Stage(app, "EvidenceStage", env=targets.evidence)
    foundation = FoundationStack(dev, FoundationTarget(DEV_FOUNDATION, "dev", targets.dev))
    simulator = SimulatorStack(dev, targets.dev)
    Stage2Stack(
        dev,
        Stage2Target("dev", FiscalEnvironment.CERTIFICATION, foundation, targets.stage2, simulator),
        lambda_.Code.from_asset(str(asset)),
    )
    CiOidcStack(dev, targets.dev, production=False)
    _create_prod(prod, targets, asset)
    EvidenceStack(evidence, targets.evidence, targets.prod_account)
    return app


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
    CiOidcStack(stage, targets.prod, production=True)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="invoicing-arm64-") as directory:
        create_app(Targets.from_environment(), package_runtime(Path(directory))).synth()
