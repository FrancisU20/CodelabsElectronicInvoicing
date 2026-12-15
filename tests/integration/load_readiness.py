from typing import TYPE_CHECKING

from boto3 import Session

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.application.batch_counters import counts, counts_are_final
from tests.integration.batch_traffic import reference
from tests.integration.dev_batch import DevBatch

if TYPE_CHECKING:
    from mypy_boto3_sqs.literals import QueueAttributeNameType

WORKERS = (
    "batch-importer",
    "issue-interactive",
    "issue-bulk",
    "authorization-poller",
    "delivery-worker",
)
QUEUES = (*WORKERS, *(f"{worker}-dlq" for worker in WORKERS), "outbox-dlq", "reconciler-dlq")
DEPTHS: tuple["QueueAttributeNameType", ...] = (
    "ApproximateNumberOfMessages",
    "ApproximateNumberOfMessagesNotVisible",
    "ApproximateNumberOfMessagesDelayed",
)
PREFIX = "invoicing-dev-"


def require_drain(session: Session) -> None:
    queues = session.client("sqs")

    def empty(name: str) -> bool:
        url = queues.get_queue_url(QueueName=PREFIX + name)["QueueUrl"]
        depths = queues.get_queue_attributes(QueueUrl=url, AttributeNames=list(DEPTHS))[
            "Attributes"
        ]
        return all(depths.get(field) == "0" for field in DEPTHS)

    if not all(map(empty, QUEUES)):
        raise ValueError("Load queues are not drained")


def _require_routes(session: Session) -> None:
    functions = session.client("lambda")

    def ready(worker: str) -> bool:
        name = PREFIX + worker
        page = functions.list_event_source_mappings(FunctionName=name)
        return "NextMarker" not in page and any(
            mapping.get("State") == "Enabled" and mapping["EventSourceArn"].endswith(":" + name)
            for mapping in page["EventSourceMappings"]
        )

    if not all(map(ready, WORKERS)):
        raise ValueError("Disabled load route")
    events = session.client("events")
    target = functions.get_function_configuration(FunctionName=PREFIX + "reconciler")["FunctionArn"]
    rules = events.list_rule_names_by_target(TargetArn=target)
    names = tuple(name for name in rules["RuleNames"] if "ReconcileDue" in name)
    if (
        "NextToken" in rules
        or len(names) != 1
        or events.describe_rule(Name=names[0])["State"] != "ENABLED"
    ):
        raise ValueError("Inactive reconciliation schedule")


def require_recovery(dev: DevBatch, previous: str) -> None:
    if not previous or previous == dev.run:
        raise ValueError("Distinct previous run required")
    batch = reference(dev, previous, batch=True)
    header = dev.store.get_strong(batch_header_key(batch))
    if not header or "closedAt" not in header.attributes:
        raise ValueError("Previous batch still open")
    size = MANIFEST_MAX_ROWS
    if (
        header.attributes["rowCount"] != size
        or header.attributes["importedThrough"] != size
        or not counts_are_final(counts(dev.store, batch), size, size)
    ):
        raise ValueError("Incomplete recovery")
    require_drain(dev.session)
    _require_routes(dev.session)
    dev.session.client("cloudtrail").lookup_events(MaxResults=1)


def require_alarms_ok(session: Session, prefix: str) -> None:
    if not prefix.strip():
        raise ValueError("Missing alarm prefix")
    pages = (
        session.client("cloudwatch")
        .get_paginator("describe_alarms")
        .paginate(AlarmNamePrefix=prefix, AlarmTypes=["MetricAlarm", "CompositeAlarm"])
    )
    states = tuple(
        alarm.get("StateValue")
        for page in pages
        for alarm in (*page.get("MetricAlarms", []), *page.get("CompositeAlarms", []))
    )
    if not states or any(state != "OK" for state in states):
        raise ValueError("Expected quiet deployment alarms")
