from dataclasses import dataclass, field

from aws_cdk import aws_dynamodb as dynamodb

from infra.certification_scope import ENVIRONMENT, STAGE
from infra.deployment_names import DEV_CELCER_FOUNDATION, PRODUCTION_FOUNDATION
from infra.foundation_stack import FoundationStack
from infra.foundation_table import DUE_INDEX
from infra.production_pilot import ProductionPilot
from infra.simulator_stack import SimulatorStack
from infra.stage2_settings import Stage2Settings
from invoicing.composition.dev_celcer import DEV_CELCER
from invoicing.composition.production_pilot import PRODUCTION
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class Stage2Target:
    name: str
    fiscal: FiscalEnvironment
    foundation: FoundationStack
    settings: Stage2Settings
    simulator: SimulatorStack | None = None
    table: dynamodb.ITable = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        pilot = self.production_pilot
        if pilot and (
            self.foundation.stack_name != PRODUCTION_FOUNDATION
            or self.fiscal != FiscalEnvironment.PRODUCTION
            or self.simulator is not None
            or pilot.publisher_role.split(":")[4] != self.foundation.account
        ):
            raise ValueError("Expected an isolated production target and publisher")
        if self.celcer != (self.foundation.stack_name == DEV_CELCER_FOUNDATION):
            raise ValueError("Invalid Celcer foundation")
        if (self.celcer or self.pilot) and (
            self.fiscal != FiscalEnvironment.CERTIFICATION or self.simulator is not None
        ):
            raise ValueError("Certification requires Celcer")

        object.__setattr__(self, "table", self._state_table())

    def _state_table(self) -> dynamodb.ITable:
        pilot = self.production_pilot
        base = self.foundation.table
        if not pilot or not pilot.destination:
            return base
        destination = pilot.destination
        expected = self.foundation.format_arn(
            partition="aws", service="dynamodb", resource="table", resource_name=destination.table
        )
        if destination.table_arn != expected or not base.table_stream_arn:
            raise ValueError("Unexpected pilot destination account or region")
        self.foundation.export_value(base.table_name)
        self.foundation.export_value(base.table_arn)
        self.foundation.export_value(base.table_stream_arn)
        return dynamodb.Table.from_table_attributes(
            self.foundation,
            "RestoredPilotTable",
            table_arn=destination.table_arn,
            table_stream_arn=destination.stream,
            global_indexes=[DUE_INDEX],
        )

    @property
    def celcer(self) -> bool:
        return self.name == DEV_CELCER

    def rule_name(self, purpose: str) -> str | None:
        if self.name == ENVIRONMENT:
            return f"{STAGE}-{purpose}"
        return None

    @property
    def pilot(self) -> bool:
        return self.name == ENVIRONMENT and self.settings.certification_pilot

    @property
    def production_pilot(self) -> ProductionPilot | None:
        return self.settings.production_pilot if self.name == PRODUCTION else None

    @property
    def interactive(self) -> bool:
        return self.active or self.pilot

    @property
    def credit_capacity(self) -> int:
        if self.settings.production_pilot and not self.production_pilot:
            return 0
        return self.settings.brevo_credit_capacity

    @property
    def active(self) -> bool:
        return self.celcer or self.simulator is not None or self.production_pilot is not None
