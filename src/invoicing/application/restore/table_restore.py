from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.feed_head import FeedHead
from invoicing.application.feed.feed_keys import feed_head
from invoicing.application.feed.pending_feed import PARTITION, pending_target
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_value import StateValue
from invoicing.ports.state.table_recovery import TableRecovery

BUSINESS_KEYS = ("EXT#", "BATCHREF#", "CORRREF#", "DELIVREF#", "CANCELREF#")
GENERATION = "feedGeneration"
ROTATION = "feedRestoreRun"


@dataclass(frozen=True)
class TableRestore:
    tables: TableRecovery
    source: str
    run: RestoreRun

    @property
    def destination(self) -> str:
        return f"{self.source}-restore-{self.run.run_id.hex}"

    def restore(self) -> int:
        self.tables.restore(self.source, self.destination, self.run.point)
        return 1

    def validate(self) -> int:
        self.tables.validate(self.source, self.destination, self.run.point)
        keys = self._feeds(self.source) | self._feeds(self.destination)
        if not keys:
            raise ValueError("Missing feed inventory")
        return sum(map(self._rotate, keys))

    def _feeds(self, table: str) -> set[StateKey]:
        def select(key: StateKey, expires: bool) -> StateKey | None:
            partition, sort = key.partition_key, key.sort_key
            if expires and (sort == "HEADER" or sort.startswith(BUSINESS_KEYS)):
                raise ValueError("Forbidden recovery TTL")
            if partition.startswith(PARTITION):
                if expires:
                    raise ValueError("Forbidden recovery TTL")
                target = pending_target(key, self.run.environment)
                if target and table == self.destination:
                    raise ValueError("Pending feed requires isolated projection")
                return feed_head(target) if target else None
            if sort == "HEAD" and partition.startswith(f"FEED#{self.run.environment}#"):
                return key
            if sort == f"PROFILE#{self.run.environment}" and partition.startswith("ISSUER#"):
                return feed_head(
                    AdmissionTarget(partition.removeprefix("ISSUER#"), self.run.environment)
                )
            return None

        return {
            feed
            for key, expires in self.tables.inventory(table)
            if (feed := select(key, expires)) is not None
        }

    def _rotate(self, key: StateKey) -> int:
        destination = self.tables.state(self.destination)
        current = destination.get_strong(key)
        restored = FeedHead.read(current)
        frozen = FeedHead.read(self.tables.state(self.source).get_strong(key))
        fields: dict[str, StateValue] = current.attributes.copy() if current else {"lastSeq": 0}
        if fields.get(ROTATION) == self.run.run_id.hex:
            if restored.generation <= frozen.generation:
                raise ValueError("Stale restored generation")
            return 1
        condition = _unchanged(current, restored)
        fields[GENERATION] = max(restored.generation, frozen.generation) + 1
        fields[ROTATION] = self.run.run_id.hex
        destination.transact((StatePut(StateItem(key, fields), (condition,)),))
        if destination.get_strong(key) != StateItem(key, fields):
            raise ValueError("Feed generation not persisted")
        return 1


def _unchanged(current: StateItem | None, restored: FeedHead) -> StateCondition:
    if not current:
        return StateCondition(item_exists=False)
    if GENERATION in current.attributes:
        return StateCondition(equal={"lastSeq": restored.last, GENERATION: restored.generation})
    return StateCondition(equal={"lastSeq": restored.last}, absent=frozenset({GENERATION}))
