from dataclasses import replace

from invoicing.application.admission.correction_identity import CORRECTION_OWNER
from invoicing.application.admission.correction_reservation import new_grant
from invoicing.application.admission.prepare_correction import CORRECTABLE_STATES
from invoicing.application.document_effects import ABSENT
from invoicing.application.document_progress import DocumentProgress
from invoicing.application.restore.erp_entry import ErpEntry
from invoicing.application.restore.erp_series import ErpSeries
from invoicing.application.restore.restore_orchestrator import RestoreOrchestrator
from invoicing.application.restore.restore_run import RestoreRun
from invoicing.application.restore.restore_step import RestoreStep
from invoicing.application.restore.series_evidence import SeriesEvidence
from invoicing.application.restore.series_inventory import RECONCILED_RUN as RECONCILED_RUN
from invoicing.application.restore.series_inventory import bind_ledgers
from invoicing.application.restore.verified_dispatch import VerifiedDispatch
from invoicing.application.series.bulk_turns import wake_waiting_row
from invoicing.application.series.grant_reason import GrantReason
from invoicing.application.series.grant_state import GrantState
from invoicing.application.series.numbering_mode import MODE, NumberingMode
from invoicing.application.series.release_series_turn import IN_FLIGHT_FIELDS
from invoicing.application.series.series_counter import SeriesCounter
from invoicing.application.series.series_document import UNASSIGNED, SeriesDocument
from invoicing.application.series.series_number import indexed_document
from invoicing.application.series.series_updates import HOLD_FIELDS, update_document
from invoicing.domain.access_key import AccessKey
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_check import StateCheck
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_put import StatePut
from invoicing.ports.state.state_store import StateOperation, StateStore
from invoicing.ports.state.state_value import StateScalar, StateValue


class RestoreSeries:
    def __init__(self, store: StateStore, evidence: SeriesEvidence) -> None:
        self._store = store
        self._evidence = evidence

    def apply(self, restore: RestoreOrchestrator, ledgers: tuple[ErpSeries, ...]) -> int:
        if not ledgers or len({ledger.series for ledger in ledgers}) != len(ledgers):
            raise ValueError("Missing or repeated ERP series")
        bind_ledgers(restore.evidence, ledgers)

        def apply_ledgers() -> int:
            destination = RestoreSeries(restore.replay_store(self._store), self._evidence)
            return sum(destination.reconcile(restore.run, ledger) for ledger in ledgers)

        return restore.execute(RestoreStep.SERIES, apply_ledgers)

    def reconcile(self, run: RestoreRun, ledger: ErpSeries) -> int:
        series = ledger.series
        if series.environment != run.environment:
            raise ValueError("Mismatched restore environment")
        stored = self._store.get_strong(series.counter)
        if not stored:
            raise ValueError("Missing restored series")
        counter = SeriesCounter.read(stored)
        if not counter.frozen or RECONCILED_RUN in stored.attributes:
            freeze = StateChanges(assign={"frozen": True}, remove=frozenset({RECONCILED_RUN}))
            self._store.transact((StatePatch(counter.key, freeze, (_condition(counter),)),))
            counter = replace(counter, frozen=True)
        if counter.open_gap is not None:
            raise ValueError("Unresolved gap")
        self._evidence.require_cut(series, ledger.cut.sequential)
        history = tuple(self._history(ledger, entry) for entry in ledger.entries)
        if not history and NumberingMode.read(stored) is NumberingMode.AUTOMATIC:
            if (
                stored.attributes.get("initializedFrom") != ledger.cut.to_record()
                or counter.version
            ):
                raise ValueError("Missing automatic series history")
            update = StateChanges(assign={"turnVersion": _version(counter, history)})
        else:
            update = _cursor(counter, ledger, history)
        tuple(map(self._repair, ledger.entries, history))
        update.assign[RECONCILED_RUN] = run.run_id.hex
        condition = _condition(counter)
        following = ledger.cut.sequential + 1
        wake = (
            wake_waiting_row(self._store, series, following, run.point)
            if following > counter.next_number
            else ()
        )
        self._store.transact((StatePatch(counter.key, update, (condition,)), *wake))
        return 1

    def recover_predecessor(self, entry: ErpEntry, prior: DocumentProgress) -> None:
        if (
            prior != replace(entry.progress, revision=prior.revision)
            or not 1 <= prior.revision <= entry.sent_revision
        ):
            raise ValueError("Incorrect reference predecessor")
        header = prior.current_header(self._store)
        document = SeriesDocument.read(header, prior) if header else None
        if (
            not header
            or not document
            or header.attributes.get("accessKey", entry.access_key) != entry.access_key
        ):
            raise ValueError("Missing prior fiscal identity")
        verified = self._verified_history(document, entry, header)[prior.revision - 1]
        document = replace(document, sequential=verified.attempt.document.sequential)
        fields: dict[str, StateValue] = {"accessKey": entry.access_key, **verified.fields}
        patch = update_document(document, StateChanges(assign=fields))
        self._store.transact((patch,))

    def _history(self, ledger: ErpSeries, entry: ErpEntry) -> tuple[VerifiedDispatch, ...]:
        header = entry.progress.current_header(self._store)
        document = SeriesDocument.read(header, entry.progress) if header else None
        if not header or not document or document.series != ledger.series:
            raise ValueError("ERP document does not match restored series")
        if header.attributes.get("accessKey", entry.access_key) != entry.access_key:
            raise ValueError("Conflicting restored access key")
        if entry.pending and not (
            header.attributes.get(CORRECTION_OWNER)
            and header.attributes.get(CORRECTION_OWNER) == header.attributes.get("admissionKey")
        ):
            raise ValueError("Missing correction reference")
        history = self._verified_history(document, entry, header)
        if any(
            dispatch.fields["fiscalStatus"] not in CORRECTABLE_STATES
            for dispatch in history[: entry.progress.revision - 1]
        ):
            raise ValueError("Correction lacks prior rejection")
        return history

    def _verified_history(
        self, document: SeriesDocument, entry: ErpEntry, header: StateItem
    ) -> tuple[VerifiedDispatch, ...]:
        series = document.series
        stored = self._store.get_strong(series.counter)
        if document.automatic != (NumberingMode.read(stored) is NumberingMode.AUTOMATIC):
            raise ValueError("Incompatible restored numbering mode")
        if document.sequential != UNASSIGNED:
            if indexed_document(self._store, series, document.sequential) != document.progress:
                raise ValueError("Incorrect restored series index")
            return self._evidence.verify(document, entry, header)
        sequential = int(AccessKey.decode(entry.access_key).sequential)
        assigned = replace(document, sequential=sequential)
        history = self._evidence.verify(assigned, entry, header)
        owner = StateItem(series.number(sequential), {"documentId": document.progress.identifier})
        guard = StateCondition(equal={MODE: NumberingMode.AUTOMATIC})
        self._store.transact(
            (
                StateCheck(series.counter, (guard,)),
                StatePut(owner, (ABSENT,)),
                update_document(document, StateChanges(assign={"sequential": sequential})),
            )
        )
        return history

    def _repair(self, entry: ErpEntry, history: tuple[VerifiedDispatch, ...]) -> None:
        latest = history[-1]
        document = replace(latest.attempt.document, progress=entry.progress)
        fields: dict[str, StateValue] = {"accessKey": entry.access_key, **latest.fields}
        remove = HOLD_FIELDS | {"grantedSigningRevision", "errorCode"}
        if entry.pending:
            remove = remove | {"currentAttemptId"}
        else:
            fields["currentAttemptId"] = latest.attempt.permit.attempt_id
            remove = remove | {CORRECTION_OWNER}
        patch = update_document(document, StateChanges(assign=fields, remove=remove))
        signed = tuple(self._signed(dispatch.signed) for dispatch in history)
        grants = tuple(
            self._grant(document, revision, history)
            for revision in range(2, entry.progress.revision + 1)
        )
        self._store.transact((patch, *(write for write in signed + grants if write)))

    def _signed(self, revision: StateItem) -> StateOperation | None:
        current = self._store.get_strong(revision.key)
        if current is None:
            return StatePut(revision, (ABSENT,))
        if current != revision:
            raise ValueError("Incompatible signed revision")
        return None

    def _grant(
        self, document: SeriesDocument, revision: int, history: tuple[VerifiedDispatch, ...]
    ) -> StateOperation | None:
        key = document.series.grant(document.sequential, revision)
        progress = replace(document.progress, revision=revision)
        grant = new_grant(key, progress)
        expected = grant.state_item.attributes
        if revision <= len(history):
            expected.update(state=GrantState.DONE, result=history[revision - 1].receipt.outcome)
        current = self._store.get_strong(key)
        if not current:
            return grant
        if current == grant.state_item:
            return None
        state = current.attributes.get("state")
        expected_owner: dict[str, StateScalar] = {
            "documentId": progress.identifier,
            "revision": revision,
            "reason": GrantReason.CORRECTION,
        }
        if (
            not isinstance(state, str)
            or state not in (GrantState.PENDING, GrantState.HELD)
            or not expected_owner.items() <= current.attributes.items()
        ):
            raise ValueError("Conflicting restored grant")
        return StatePut(
            grant.state_item, (StateCondition(equal={**expected_owner, "state": state}),)
        )


def _cursor(
    counter: SeriesCounter, ledger: ErpSeries, history: tuple[tuple[VerifiedDispatch, ...], ...]
) -> StateChanges:
    documents = tuple(group[0].attempt.document for group in history)
    numbers = {doc.sequential for doc in documents}
    last = max(numbers, default=0)
    if (
        last != ledger.cut.sequential
        or last < counter.next_number - 1
        or len(numbers) != len(documents)
    ):
        raise ValueError("ERP cut does not match fiscal history")
    if sum(number >= counter.next_number for number in numbers) != last - counter.next_number + 1:
        raise ValueError("Missing fiscal sequence")
    latest = max((doc.issue_date for doc in documents), default=None)
    if latest != ledger.cut.issue_date or (
        counter.last_date and (not latest or latest < counter.last_date)
    ):
        raise ValueError("ERP date mismatch")
    return StateChanges(
        assign={
            "nextToDispatch": last + 1,
            "lastDispatchedDate": latest.isoformat() if latest else None,
            "turnVersion": _version(counter, history),
        },
        remove=IN_FLIGHT_FIELDS,
    )


def _version(counter: SeriesCounter, history: tuple[tuple[VerifiedDispatch, ...], ...]) -> int:
    attempts = tuple(dispatch.attempt for group in history for dispatch in group)
    if counter.in_flight and not any(
        trial.permit.attempt_id == counter.attempt_id
        and trial.document.progress.identifier == counter.document_id
        and trial.turn_version == counter.version
        for trial in attempts
    ):
        raise ValueError("Unresolved series turn")
    if len({trial.turn_version for trial in attempts}) != len(attempts):
        raise ValueError("Incompatible turn versions")
    return max((counter.version, *(trial.turn_version + 1 for trial in attempts)))


def _condition(counter: SeriesCounter) -> StateCondition:
    expected: dict[str, StateScalar] = {
        "frozen": counter.frozen,
        "turnVersion": counter.version,
        "nextToDispatch": counter.next_number,
    }
    if counter.attempt_id:
        expected["inFlightAttemptId"] = counter.attempt_id
    return StateCondition(
        equal=expected,
        absent=frozenset() if counter.attempt_id else frozenset({"inFlightAttemptId"}),
    )
