from aws_cdk import App, Stage
from aws_cdk import aws_lambda as lambda_

from infra.app import create_release_stages
from infra.deployment_names import DEV_FOUNDATION
from infra.foundation_stack import FoundationStack
from infra.foundation_target import FoundationTarget
from infra.runtime_asset import SOURCE_ASSET
from infra.settings import Targets
from infra.simulator_stack import SimulatorStack
from infra.stage2_stack import Stage2Stack
from infra.stage2_target import Stage2Target
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


def create_simulation_app(targets: Targets, *, context: dict[str, str] | None = None) -> App:
    if targets.dev_account != "111111111111":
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
    return app
