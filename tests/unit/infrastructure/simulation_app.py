from aws_cdk import App, Stage
from aws_cdk import aws_lambda as lambda_

from infra.app import create_release_stages
from infra.certification_resources import restrict_certification
from infra.deployment_names import CERTIFICATION_FOUNDATION, DEV_FOUNDATION
from infra.foundation_stack import FoundationStack
from infra.foundation_target import FoundationTarget
from infra.replication_target import ReplicationTarget
from infra.runtime_asset import SOURCE_ASSET
from infra.settings import Targets
from infra.simulator_stack import SimulatorStack
from infra.stage2_stack import Stage2Stack
from infra.stage2_target import Stage2Target
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


def create_simulation_app(targets: Targets, *, context: dict[str, str] | None = None) -> App:
    if (targets.dev_account, targets.prod_account, targets.evidence_account) != (
        "111111111111",
        "222222222222",
        "333333333333",
    ):
        raise ValueError("Simulation requires the synthetic account")
    app = App(context=context)
    dev = Stage(app, "DevStage", env=targets.dev)
    foundation = FoundationStack(dev, FoundationTarget(DEV_FOUNDATION, "dev", targets.dev))
    simulator = SimulatorStack(dev, targets.dev)
    Stage2Stack(
        dev,
        Stage2Target("dev", FiscalEnvironment.CERTIFICATION, foundation, targets.stage2, simulator),
        lambda_.Code.from_asset(str(SOURCE_ASSET)),
    )
    create_release_stages(app, dev, targets, SOURCE_ASSET)
    prod = app.node.find_child("ProdStage")
    assert isinstance(prod, Stage)
    certification = ReplicationTarget(
        "certification",
        targets.evidence_account,
        targets.evidence_region,
        targets.certification_key_arn,
    )
    certification_foundation = FoundationStack(
        prod,
        FoundationTarget(CERTIFICATION_FOUNDATION, "certification", targets.prod, certification),
    )
    certification_stage = Stage2Stack(
        prod,
        Stage2Target(
            "certification",
            FiscalEnvironment.CERTIFICATION,
            certification_foundation,
            targets.stage2,
        ),
        lambda_.Code.from_asset(str(SOURCE_ASSET)),
    )
    restrict_certification(certification_foundation, certification_stage)
    return app
