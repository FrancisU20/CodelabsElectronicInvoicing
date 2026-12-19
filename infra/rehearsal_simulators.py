from aws_cdk import App

from infra.settings import Targets
from infra.simulator_stack import SimulatorStack


def create_rehearsal_simulators(targets: Targets) -> App:
    app = App()
    SimulatorStack(app, targets.dev, namespace="rehearsal")
    return app


if __name__ == "__main__":
    create_rehearsal_simulators(Targets.from_environment()).synth()
