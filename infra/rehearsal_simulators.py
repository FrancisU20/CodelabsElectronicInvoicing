from aws_cdk import App

from infra.settings import Targets
from infra.simulator_names import SimulatorNames
from infra.simulator_stack import SimulatorStack


def create_rehearsal_simulators(targets: Targets, *, names: SimulatorNames | None = None) -> App:
    app = App()
    SimulatorStack(app, targets.dev, namespace=names if names is not None else "rehearsal")
    return app


if __name__ == "__main__":
    create_rehearsal_simulators(Targets.from_environment()).synth()
