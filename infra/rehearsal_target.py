from dataclasses import dataclass
from datetime import datetime
from re import fullmatch
from uuid import UUID

from infra.deployment_names import storage_name
from infra.rehearsal_foundation import NAMESPACE
from infra.rehearsal_routes import RehearsalRoutes
from infra.settings import Targets
from infra.stage2_functions import CUSTODY, TEMPLATE_PUBLISHER, WORKERS
from infra.storage_kind import StorageKind
from invoicing.adapters.dynamodb.rehearsal_writer import RehearsalWriter
from invoicing.application.restore.rehearsal_binding import RehearsalBinding
from invoicing.ports.services.fiscal_environment import FiscalEnvironment


@dataclass(frozen=True, slots=True)
class RehearsalTarget:
    source: UUID
    writer: RehearsalWriter
    stream: str
    inventory: RehearsalRoutes | None = None

    def switch_binding(self, targets: Targets) -> RehearsalBinding:
        settings = self.variables(targets)
        binding = RehearsalBinding(
            source=f"invoicing-{NAMESPACE}-restore-{self.source.hex}",
            run=self.writer.run_id,
            identity=self.writer.identity,
            generation=self.writer.generation,
            stream=self.stream,
            settings=tuple(settings.items()),
            staging=storage_name(
                NAMESPACE, StorageKind.STAGING, targets.dev_account, targets.write_region
            ),
            workers=frozenset(spec.component for spec in (*WORKERS, CUSTODY, TEMPLATE_PUBLISHER)),
        )

        if self.inventory is not None:
            return self.inventory.bind(binding)
        return binding

    def variables(self, targets: Targets) -> dict[str, str]:
        account = targets.dev_account
        region = targets.write_region
        self._require_destination(account, region)
        return {
            "FISCAL_ENVIRONMENT": FiscalEnvironment.CERTIFICATION,
            "DEPLOYMENT_ENVIRONMENT": "dev",
            "DEPLOYMENT_ACCOUNT": account,
            "STATE_TABLE": self.writer.table,
            "JOURNAL_BUCKET": storage_name(NAMESPACE, StorageKind.JOURNAL, account, region),
            "FISCAL_BUCKET": storage_name(NAMESPACE, StorageKind.FISCAL, account, region),
            "DEFERRED_FEED": "enabled",
            "REHEARSAL_RUN": self.writer.run_id.hex,
            "REHEARSAL_IDENTITY": self.writer.identity,
            "WORKER_GENERATION": str(self.writer.generation),
        }

    def _require_destination(self, account: str, region: str) -> None:
        table = f"invoicing-{NAMESPACE}-restore-{self.source.hex}"
        if self.writer.run_id != self.source:
            table += f"-restore-{self.writer.run_id.hex}"
        if not self.source.int or not self.writer.run_id.int or self.writer.table != table:
            raise ValueError("Unexpected rehearsal table")
        prefix = f"arn:aws:dynamodb:{region}:{account}:table/{table}/stream/"
        label = self.stream.removeprefix(prefix)
        if label == self.stream or not fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}", label
        ):
            raise ValueError("Unexpected rehearsal stream")
        datetime.fromisoformat(label)
