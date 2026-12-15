from datetime import datetime, timedelta

from invoicing.application.due_index import (
    DUE_PARTITION,
    DUE_TIME,
    due_shard,
    epoch_ms,
)
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_value import StateValue

CHECK_INTERVAL = timedelta(minutes=5)
RENEW_INTERVAL = timedelta(days=80)
RENEW_AT = "renewAt"


def schedule_batch(
    environment: FiscalEnvironment, batch_id: str, at: datetime
) -> dict[str, StateValue]:
    return {
        DUE_PARTITION: due_shard(environment, batch_id),
        DUE_TIME: epoch_ms(at + CHECK_INTERVAL),
        RENEW_AT: epoch_ms(at + RENEW_INTERVAL),
    }
