from hashlib import sha256

from invoicing.application.restore.erp_series import ErpSeries
from invoicing.application.restore.restore_evidence import RestoreEvidence
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes

RECONCILED_RUN = "reconciledRun"
INVENTORY = "validate/series"
TABLE_TARGET = "table/target"


def unbound_replay(evidence: RestoreEvidence) -> bool:
    target = evidence.read(TABLE_TARGET)
    if not target:
        raise ValueError("Missing recovery target")
    return target == canonical_json_bytes({"unbound": True})


def series_digest(series: frozenset[SeriesIdentity]) -> str:
    keys: list[JsonValue] = [entry.partition for entry in series]
    return sha256(canonical_json_bytes(sorted(keys, key=str))).hexdigest()


def bind_ledgers(evidence: RestoreEvidence, ledgers: tuple[ErpSeries, ...]) -> None:
    expected = series_digest(frozenset(ledger.series for ledger in ledgers))
    if not unbound_replay(evidence) and evidence.read(INVENTORY) != canonical_json_bytes(
        {"digest": expected}
    ):
        raise ValueError("Incomplete ERP series coverage")
    entries: list[JsonValue] = [
        [
            ledger.series.partition,
            ledger.cut.sequential,
            ledger.cut.issue_date.isoformat() if ledger.cut.issue_date else None,
            ledger.cut.evidence,
            [
                [
                    entry.progress.target.issuer_id,
                    entry.progress.target.environment,
                    entry.progress.identifier,
                    entry.progress.revision,
                    entry.access_key,
                    entry.sent_revision,
                ]
                for entry in ledger.entries
            ],
        ]
        for ledger in sorted(ledgers, key=lambda ledger: ledger.series.partition)
    ]
    evidence.bind("series/ledger", {"digest": sha256(canonical_json_bytes(entries)).hexdigest()})
