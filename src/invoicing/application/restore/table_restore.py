from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.feed.feed_head import FeedHead
from invoicing.application.feed.feed_keys import feed_head
from invoicing.application.feed.pending_feed import PARTITION, pending_target
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.series_inventory import INVENTORY, RECONCILED_RUN, series_digest
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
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
    excluded: frozenset[SeriesIdentity] = frozenset()

    @property
    def destination(self) -> str:
        return self.run.table_name(self.source)

    def restore(self) -> int:
        self.tables.restore(self.source, self.destination, self.run.point)
        return 1

    @contextmanager
    def validation(self) -> Iterator[None]:
        passed = False
        try:
            yield
            passed = True
        finally:
            if not passed:
                self.tables.revoke()

    def validate(self) -> int:
        with self.validation():
            return sum(map(self._rotate, self._validated_feeds()))

    def recheck(self, count: int) -> None:
        with self.validation():
            keys = self._validated_feeds()
            if len(keys) != count:
                raise ValueError("Changed feed inventory")
            destination = self.tables.state(self.destination)
            origin = self.tables.state(self.source)

            def rotated(key: StateKey) -> bool:
                current = destination.get_strong(key)
                return (
                    current is not None
                    and current.attributes.get(ROTATION) == self.run.run_id.hex
                    and FeedHead.read(current).generation
                    > FeedHead.read(origin.get_strong(key)).generation
                )

            if not all(map(rotated, keys)):
                raise ValueError("Missing restored feed rotation")

    def _validated_feeds(self) -> set[StateKey]:
        self.tables.validate(self.source, self.destination, self.run.point)
        keys = self._feeds(self.source) | self._feeds(self.destination)
        if not keys:
            raise ValueError("Missing feed inventory")
        return keys

    def check_series(
        self, evidence: RestoreEvidence, completed: int | None, *, initial: bool = False
    ) -> None:
        with self.validation():
            universe = self._series(self.destination)
            if universe != self._series(self.source) or not self.excluded <= universe:
                raise ValueError("Mismatched recovery series")
            included = universe - self.excluded
            fields = {
                INVENTORY: series_digest(included),
                "validate/excluded": series_digest(self.excluded),
            }
            if initial:
                evidence.bind(INVENTORY, {"digest": fields[INVENTORY]})
                evidence.bind("validate/excluded", {"digest": fields["validate/excluded"]})
            elif any(
                evidence.read(key) != canonical_json_bytes({"digest": digest})
                for key, digest in fields.items()
            ):
                raise ValueError("Changed recovery series")
            if completed is not None and (
                completed != len(included) or (included and not evidence.read("series/ledger"))
            ):
                raise ValueError("Incomplete series reconciliation")
            required = universe if completed is not None else self.excluded
            if not all(self._frozen(series) for series in required):
                raise ValueError("Unverified series freeze")

    def _series(self, table: str) -> frozenset[SeriesIdentity]:
        series = frozenset(
            SeriesIdentity.read(key.partition_key)
            for key, _ in self.tables.inventory(table)
            if key.partition_key.startswith("SERIES#") and key.sort_key == "COUNTER"
        )
        if any(entry.environment != self.run.environment for entry in series):
            raise ValueError("Foreign series environment")
        return series

    def _frozen(self, series: SeriesIdentity) -> bool:
        current = self.tables.state(self.destination).get_strong(series.counter)
        if current is None or current.attributes.get("frozen") is not True:
            return False
        if series not in self.excluded:
            return current.attributes.get(RECONCILED_RUN) == self.run.run_id.hex
        source = self.tables.state(self.source).get_strong(series.counter)
        return source is not None and source.attributes.get("frozen") is True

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
