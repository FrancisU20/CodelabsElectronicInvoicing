from collections.abc import Mapping
from dataclasses import dataclass
from re import fullmatch

from invoicing.application.restore.pilot_binding import PILOT_GENERATION as PILOT_GENERATION
from invoicing.application.restore.pilot_binding import PILOT_WRITER_KEYS, PilotBinding
from invoicing.application.restore.pilot_destination import PilotDestination
from invoicing.application.restore.rehearsal_binding import (
    REHEARSAL_PREFIX,
    WORKER_GENERATION,
    RehearsalBinding,
)
from invoicing.application.restore.switch_inventory import SWEEPER, SwitchInventory
from invoicing.domain.document_family import DocumentFamily
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

PRODUCTION = "production"
PUBLISHER = "outbox-publisher"
PILOT_ISSUER = "PRODUCTION_PILOT_ISSUER"
PILOT_STREAM = "PRODUCTION_PILOT_STREAM"
INVOICE_SERIES = "PRODUCTION_PILOT_INVOICE_SERIES"
INVOICE_CLIENT = "PRODUCTION_PILOT_INVOICE_CLIENT"
INVOICE_SETTINGS = frozenset({INVOICE_SERIES, INVOICE_CLIENT})
APPROVED_SERIES = "001-001"
APPROVED_ISSUER = "codelabs"
APPROVED_FAMILIES = (DocumentFamily.INVOICE, DocumentFamily.CREDIT_NOTE)
PILOT_KEYS = frozenset({PILOT_ISSUER, PILOT_STREAM, *PILOT_WRITER_KEYS, *INVOICE_SETTINGS})
REHEARSAL_KEYS = frozenset(
    {WORKER_GENERATION, "REHEARSAL_RUN", "REHEARSAL_IDENTITY", "REHEARSAL_STREAM"}
)


def invoice_binding_matches(settings: Mapping[str, object], function_name: str) -> bool:
    client = settings.get(INVOICE_CLIENT)
    return (
        function_name == "invoicing-production-api"
        and settings.get(PILOT_ISSUER) == APPROVED_ISSUER
        and settings.get(INVOICE_SERIES) == APPROVED_SERIES
        and isinstance(client, str)
        and bool(fullmatch("[a-z0-9]{1,128}", client))
    )


def pilot_worker_binding(settings: Mapping[str, object]) -> PilotBinding | None:
    if (
        settings.get("FISCAL_ENVIRONMENT") != FiscalEnvironment.PRODUCTION
        or settings.get("DEPLOYMENT_ENVIRONMENT") != PRODUCTION
        or REHEARSAL_KEYS.intersection(settings)
    ):
        return None
    return PilotBinding.read(settings)


@dataclass(frozen=True, slots=True)
class SwitchPackage:
    digest: str
    workers: frozenset[str]
    stateless: frozenset[str]
    binding: RehearsalBinding | None = None
    pilot_issuer: str | None = None
    pilot: PilotBinding | None = None
    destination: PilotDestination | None = None
    invoice_writer: bool = False

    @property
    def identity(self) -> str | None:
        writer = self.binding or self.pilot
        return writer.identity if writer else None

    def require_source(self, source: str, generation_key: str) -> None:
        if self.pilot_issuer and generation_key != PILOT_GENERATION:
            raise ValueError("Unexpected pilot generation key")
        if self.destination and self.destination.source != source:
            raise ValueError("Unexpected pilot source table")
        if self.binding is None:
            if source.startswith(REHEARSAL_PREFIX):
                raise ValueError("Missing rehearsal binding")
            return
        if self.binding.source != source or generation_key != WORKER_GENERATION:
            raise ValueError("Unexpected rehearsal source or generation key")

    def __post_init__(self) -> None:
        if self.invoice_writer and self.pilot_issuer != APPROVED_ISSUER:
            raise ValueError("Unexpected pilot invoice issuer")
        if self.pilot_issuer is None and (self.pilot or self.destination):
            raise ValueError("Missing pilot issuer")
        if self.pilot_issuer is not None and (
            self.binding
            or not fullmatch("[A-Za-z0-9_-]{1,80}", self.pilot_issuer)
            or self.pilot is None
        ):
            raise ValueError("Invalid pilot package")
        if (
            not fullmatch("[0-9a-f]{64}", self.digest)
            or not {SWEEPER, PUBLISHER, "api"}.issubset(self.workers)
            or self.workers.intersection(self.stateless)
        ):
            raise ValueError("Incomplete recovery package")

    def require_routes(self, inventory: SwitchInventory) -> str:
        if {name for name, _, _ in inventory.routes} != self.workers:
            raise ValueError("Incomplete worker inventory")
        if len(inventory.streams) != 1:
            raise ValueError("Expected a single recovery stream")
        ((stream, consumer),) = inventory.streams
        if consumer[0] != PUBLISHER:
            raise ValueError("Invalid recovery stream consumer")
        if self.pilot is not None and any(
            epoch != self.pilot.generation for _, _, epoch in inventory.routes
        ):
            raise ValueError("Unexpected pilot worker generation")
        if self.pilot and (
            not self.destination
            or stream != self.destination.stream
            or any(table != self.destination.table for _, table, _ in inventory.routes)
        ):
            raise ValueError("Unexpected pilot destination")
        if self.binding and (
            stream != self.binding.stream
            or self.binding.workers != self.workers
            or any(
                (table, epoch) != (self.binding.table, self.binding.generation)
                for _, table, epoch in inventory.routes
            )
        ):
            raise ValueError("Unexpected rehearsal routes")
        return stream
