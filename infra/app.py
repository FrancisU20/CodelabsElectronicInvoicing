from aws_cdk import App, Stage

from infra.ci_oidc_stack import CiOidcStack
from infra.deployment_names import CERTIFICATION_FOUNDATION, DEV_FOUNDATION, PRODUCTION_FOUNDATION
from infra.evidence_stack import EvidenceStack
from infra.foundation_stack import FoundationStack
from infra.foundation_target import FoundationTarget
from infra.replication_target import ReplicationTarget
from infra.settings import Targets
from infra.simulator_stack import SimulatorStack


def create_app(targets: Targets) -> App:
    app = App()
    dev = Stage(app, "DevStage", env=targets.dev)
    prod = Stage(app, "ProdStage", env=targets.prod)
    evidence = Stage(app, "EvidenceStage", env=targets.evidence)
    FoundationStack(dev, FoundationTarget(DEV_FOUNDATION, "dev", targets.dev))
    SimulatorStack(dev, targets.dev)
    CiOidcStack(dev, targets.dev, production=False)
    _create_prod(prod, targets)
    EvidenceStack(evidence, targets.evidence, targets.prod_account)
    return app


def _create_prod(stage: Stage, targets: Targets) -> None:
    certification = ReplicationTarget(
        "certification",
        targets.evidence_account,
        targets.evidence_region,
        targets.certification_key_arn,
    )
    production = ReplicationTarget(
        "production", targets.evidence_account, targets.evidence_region, targets.production_key_arn
    )
    FoundationStack(
        stage,
        FoundationTarget(CERTIFICATION_FOUNDATION, "certification", targets.prod, certification),
    )
    FoundationStack(
        stage, FoundationTarget(PRODUCTION_FOUNDATION, "production", targets.prod, production)
    )
    CiOidcStack(stage, targets.prod, production=True)


if __name__ == "__main__":
    create_app(Targets.from_environment()).synth()
