from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_service import AdmissionService
from invoicing.application.batches.batch_counters import ROW_STATE, counts, terminal_count
from invoicing.application.batches.batch_page_request import BatchPageRequest
from invoicing.application.security.signed_cursor import SignedCursor
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.state.state_store import StateStore

ITEM_PREFIX = "ITEM#"
ROW_FIELDS = ("externalId", "documentId", "errorCode", "existingDocumentId")


class BatchQueries:
    def __init__(self, admission: AdmissionService, store: StateStore, cursor_key: bytes) -> None:
        self._admission = admission
        self._store = store
        self._cursor = SignedCursor(cursor_key)

    def read(
        self, scope: AdmissionScope, batch_id: str, page: BatchPageRequest | None
    ) -> dict[str, JsonValue]:
        header = self._admission.confirmed_header(scope, batch_id, batch=True)
        if page is not None:
            return self._items(scope, batch_id, page)
        total = header.attributes.get("rowCount")
        imported = header.attributes.get("importedThrough")
        if type(total) is not int or type(imported) is not int:
            raise AdmissionError(UNAVAILABLE)
        try:
            totals = counts(self._store, batch_id)
        except ValueError:
            raise AdmissionError(UNAVAILABLE) from None
        terminal = terminal_count(totals)
        return {
            "id": batch_id,
            "rowCount": total,
            "importedThrough": imported,
            "counts": {state: count for state, count in totals.items()},
            "countsAreFinal": "closedAt" in header.attributes and imported == total == terminal,
        }

    def _items(
        self, scope: AdmissionScope, batch_id: str, page: BatchPageRequest
    ) -> dict[str, JsonValue]:
        context: list[JsonValue] = [
            scope.environment,
            scope.issuer_id,
            scope.client_id,
            batch_id,
            page.state,
        ]
        after = self._after(page.cursor, context)
        partition = batch_header_key(batch_id).partition_key
        equal = (ROW_STATE, page.state) if page.state is not None else None
        bounds = StateRange(partition, ITEM_PREFIX, ITEM_PREFIX + "~", equal=equal)
        rows = self._store.query_strong(bounds, limit=page.limit, after=after)
        last = rows.next_sort_key
        return {
            "items": [_public_row(row) for row in rows.items],
            "cursor": self._cursor.encode([*context, last]) if last else None,
        }

    def _after(self, cursor: str | None, context: list[JsonValue]) -> str | None:
        if cursor is None:
            return None
        match self._cursor.decode(cursor):
            case [*binding, str(last)] if binding == context and last.startswith(ITEM_PREFIX):
                return last
        raise ValueError("Invalid batch cursor")


def _public_row(row: StateItem) -> dict[str, JsonValue]:
    state = row.attributes.get(ROW_STATE)
    position = row.key.sort_key.removeprefix(ITEM_PREFIX)
    if not isinstance(state, str) or not position.isdecimal():
        raise AdmissionError(UNAVAILABLE)
    return {
        "position": int(position),
        "state": state,
        **{
            field: value
            for field in ROW_FIELDS
            if isinstance(value := row.attributes.get(field), str)
        },
    }
