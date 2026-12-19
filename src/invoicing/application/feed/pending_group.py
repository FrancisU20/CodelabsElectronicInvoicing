from dataclasses import dataclass

from invoicing.application.feed.pending_feed import GROUP
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_delete import StateDelete
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_value import StateValue


@dataclass(frozen=True, slots=True)
class PendingGroup:
    key: StateKey
    events: tuple[dict[str, StateValue], ...]
    predecessors: tuple[str, ...]

    @classmethod
    def read(cls, record: StateItem) -> "PendingGroup":
        fields = record.attributes
        raw = fields.get("events")
        prior = fields.get("predecessors")
        if not isinstance(raw, list) or not isinstance(prior, list):
            raise ValueError("Missing pending feed records")
        events = tuple(entry for entry in raw if isinstance(entry, dict))
        links = tuple(
            link
            for link in prior
            if isinstance(link, str) and link.startswith(GROUP) and link < record.key.sort_key
        )
        if (
            len(events) != len(raw)
            or not 1 <= len(events) <= 2
            or len(links) != len(prior)
            or len(links) > len(events)
            or fields.get("groupId") != record.key.sort_key
        ):
            raise ValueError("Invalid pending feed records")
        return cls(record.key, events, links)

    def consume(self) -> StateDelete:
        return StateDelete(self.key, (StateCondition(equal={"groupId": self.key.sort_key}),))
