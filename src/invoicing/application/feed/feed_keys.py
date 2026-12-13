from datetime import timedelta

from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.ports.state.state_key import StateKey

FEED_RETENTION = timedelta(days=30)
SNAPSHOT_PREFIX = "DOC#"
INITIAL_FEED_GENERATION = 0
PAGE_LIMIT = 100


def feed_head(target: AdmissionTarget) -> StateKey:
    return StateKey(f"FEED#{target.environment}#{target.issuer_id}", "HEAD")
