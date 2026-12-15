from datetime import datetime, timedelta

from invoicing.application.batch_counters import TERMINAL_STATES

FINAL_AT = "finalAt"
INITIAL_RETENTION = timedelta(days=97)
FINAL_RETENTION = timedelta(days=90)
RENEWAL = timedelta(days=30)
SCAN_AGE = INITIAL_RETENTION - timedelta(days=1)


def terminal_fields(status: str, now: datetime) -> dict[str, str]:
    return {FINAL_AT: now.isoformat()} if status in TERMINAL_STATES else {}
