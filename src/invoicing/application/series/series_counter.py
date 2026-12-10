from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from invoicing.domain.states.series_turn_state import SeriesTurnState
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey


@dataclass(frozen=True, slots=True)
class SeriesCounter:
    key: StateKey
    next_number: int
    version: int
    last_date: date | None
    frozen: bool
    in_flight: int | None
    attempt_id: str | None
    document_id: str | None
    open_gap: int | None
    gap_document: str | None

    @property
    def status(self) -> SeriesTurnState:
        if self.in_flight is not None:
            return SeriesTurnState.HELD
        if self.open_gap is not None:
            return SeriesTurnState.GAP_OPEN
        return SeriesTurnState.IDLE

    @classmethod
    def read(cls, item: StateItem) -> SeriesCounter:
        fields = item.attributes
        next_number = fields.get("nextToDispatch")
        version = fields.get("turnVersion")
        last_date = fields.get("lastDispatchedDate")
        frozen = fields.get("frozen")
        in_flight = fields.get("inFlightSeq")
        attempt = fields.get("inFlightAttemptId")
        document = fields.get("inFlightDocumentId")
        gap = fields.get("openGap")
        gap_document = fields.get("gapDocumentId")
        if not (
            type(next_number) is int
            and type(version) is int
            and isinstance(frozen, bool)
            and (last_date is None or isinstance(last_date, str))
            and (in_flight is None or type(in_flight) is int)
            and (attempt is None or isinstance(attempt, str))
            and (document is None or isinstance(document, str))
            and (gap is None or type(gap) is int)
            and (gap_document is None or isinstance(gap_document, str))
            and ((in_flight is None) == (attempt is None) == (document is None))
            and ((gap is None) == (gap_document is None))
            and (in_flight is None or in_flight == next_number)
            and (gap is None or gap == next_number)
            and not (in_flight is not None and gap is not None)
        ):
            raise ValueError("Invalid series counter")
        return cls(
            item.key,
            next_number,
            version,
            date.fromisoformat(last_date) if last_date else None,
            frozen,
            in_flight,
            attempt,
            document,
            gap,
            gap_document,
        )

    def idle_condition(self) -> StateCondition:
        return StateCondition(
            equal={
                "turnVersion": self.version,
                "nextToDispatch": self.next_number,
                "frozen": False,
            },
            absent=frozenset({"inFlightSeq"}),
        )

    def gap_condition(self) -> StateCondition:
        return StateCondition(
            equal={
                "openGap": self.open_gap,
                "turnVersion": self.version,
                "nextToDispatch": self.next_number,
                "frozen": False,
            },
            absent=frozenset({"inFlightSeq"}),
        )

    def held_condition(self) -> StateCondition:
        return StateCondition(
            equal={
                "inFlightSeq": self.in_flight,
                "inFlightAttemptId": self.attempt_id,
                "turnVersion": self.version,
                "frozen": False,
            }
        )
