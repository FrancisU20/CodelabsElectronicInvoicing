from datetime import UTC, datetime
from io import BytesIO
from json import loads
from unittest.mock import Mock

import pytest
from botocore.exceptions import ClientError

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.dynamodb.state_expression import StateExpression
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.adapters.sqs.fair_queue import FairQueue
from invoicing.adapters.sqs.sqs_client import SqsClient
from invoicing.adapters.sqs.sqs_message_visibility import SqsMessageVisibility
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.objects.listing_view import ListingView
from invoicing.ports.precondition_failed import PreconditionFailed
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange
from invoicing.ports.write_conflict import WriteConflict


@pytest.mark.arch("§8 §9")
def test_sqs_fair_queue_publishes_only_ids_and_preserves_delay() -> None:
    client = Mock()
    FairQueue(client, "fixture").publish(
        IntentMessage("issuer", "intent", "document"), delay_seconds=5
    )
    call = client.send_message.call_args.kwargs
    assert call["MessageGroupId"] == "issuer" and call["DelaySeconds"] == 5
    assert loads(call["MessageBody"]) == {
        "issuerId": "issuer",
        "intentId": "intent",
        "resourceId": "document",
    }


@pytest.mark.arch("§8")
def test_sqs_message_visibility_uses_the_event_source_queue_url() -> None:
    client = Mock(spec=SqsClient)

    SqsMessageVisibility(client).postpone(
        "arn:aws:sqs:us-east-1:123456789012:fixture", "fixture-receipt", 2
    )

    client.change_message_visibility.assert_called_once_with(
        QueueUrl="https://sqs.us-east-1.amazonaws.com/123456789012/fixture",
        ReceiptHandle="fixture-receipt",
        VisibilityTimeout=2,
    )


@pytest.mark.arch("§4.1 §7.1")
def test_dynamo_forwards_condition_alternatives_as_atomic_update() -> None:
    client = Mock()
    store = DynamoStateStore(client, "fixture")
    state_key = StateKey("DOC#fixture", "HEADER")
    store.transact(
        (
            StatePatch(
                state_key,
                StateChanges(
                    assign={"state": "DONE"}, remove=frozenset({"dueAt"}), increment={"version": 1}
                ),
                (
                    StateCondition(equal={"state": "PUBLISHED", "version": 2}),
                    StateCondition(item_exists=False),
                ),
            ),
        )
    )
    (request,) = client.transact_write_items.call_args.kwargs["TransactItems"]
    patch = request["Update"]
    assert patch["Key"] == {"PK": {"S": "DOC#fixture"}, "SK": {"S": "HEADER"}}
    assert (
        patch["ConditionExpression"] == "(#n0 = :v0 AND #n1 = :v1) OR (attribute_not_exists(#n2))"
    )
    assert patch["UpdateExpression"] == "SET #n3 = :v2 REMOVE #n4 ADD #n5 :v3"


@pytest.mark.arch("§4.1 §7.3")
def test_object_store_writes_conditionally_and_reads_the_same_version() -> None:
    client = Mock()
    client.put_object.return_value = {"VersionId": "fixture-version"}
    client.get_object.return_value = {"VersionId": "fixture-version", "Body": BytesIO(b"fixture")}
    client.get_object_tagging.return_value = {"TagSet": []}
    objects = S3ObjectStore(client, EvidenceBuckets("journal", "fiscal"))

    reference = objects.put_if_absent("signed/fixture", b"fixture")
    stored = objects.get(reference.key, version_id=reference.version_id)

    client.put_object.assert_called_once_with(
        Bucket="fiscal",
        Key=reference.key,
        Body=b"fixture",
        IfNoneMatch="*",
        ChecksumAlgorithm="SHA256",
    )
    client.get_object.assert_called_once_with(
        Bucket="fiscal", Key=reference.key, VersionId="fixture-version"
    )
    assert stored is not None and stored.reference == reference and stored.content == b"fixture"


@pytest.mark.arch("§6.1 §7.1")
def test_dynamo_preserves_disjoint_query_consistency_and_due_cursor() -> None:
    client = Mock()
    shard = "DUE#CERTIFICATION#00"
    row = {"PK": {"S": "DOC#fixture"}, "SK": {"S": "INTENT#fixture"}}
    resume = {**row, "dueShard": {"S": shard}, "dueAt": {"N": "123"}}
    client.query.side_effect = [
        {"Items": []},
        {"Items": [row], "LastEvaluatedKey": resume},
        {"Items": []},
    ]
    store = DynamoStateStore(client, "fixture")
    store.query_strong(StateRange("FEED#fixture", "SEQ#000", "SEQ#999"), limit=1)
    page = store.query_due(shard, 123, None)
    assert page.cursor == DueCursor(123, StateKey("DOC#fixture", "INTENT#fixture"))
    store.query_due(shard, 456, page.cursor)

    feed, first, following = (call.kwargs for call in client.query.call_args_list)
    assert feed["ConsistentRead"] is True and "ExclusiveStartKey" not in feed
    assert first["IndexName"] == "GSI_DUE" and "ConsistentRead" not in first
    assert "ExclusiveStartKey" not in first and following["ExclusiveStartKey"] == resume


@pytest.mark.arch("§6.1 §7.1")
def test_dynamo_get_strong_requests_consistent_read() -> None:
    client = Mock()
    client.get_item.return_value = {}
    assert DynamoStateStore(client, "fixture").get_strong(StateKey("DOC#fixture", "HEADER")) is None
    client.get_item.assert_called_once_with(
        TableName="fixture",
        Key={"PK": {"S": "DOC#fixture"}, "SK": {"S": "HEADER"}},
        ConsistentRead=True,
    )


@pytest.mark.arch("§4.1 §7.1")
@pytest.mark.parametrize(
    ("causes", "expected"),
    [
        (["TransactionConflict"], WriteConflict),
        (["ConditionalCheckFailed", "TransactionConflict"], WriteConflict),
        (["None", "ConditionalCheckFailed"], PreconditionFailed),
        (["ValidationError"], ClientError),
    ],
)
def test_dynamo_translates_transaction_cancellation(
    causes: list[str], expected: type[Exception]
) -> None:
    client = Mock()
    client.exceptions.TransactionCanceledException = ClientError
    client.exceptions.TransactionConflictException = WriteConflict
    original = ClientError(
        {
            "Error": {"Code": "TransactionCanceledException"},
            "CancellationReasons": [{"Code": cause} for cause in causes],
        },
        "TransactWriteItems",
    )
    client.transact_write_items.side_effect = original
    patch = StatePatch(StateKey("DOC#fixture", "HEADER"), StateChanges(assign={"revision": 2}))

    with pytest.raises(expected) as observed:
        DynamoStateStore(client, "fixture").transact((patch,))
    if expected is ClientError:
        assert observed.value is original


@pytest.mark.arch("§7.1")
def test_dynamo_less_than_condition_is_strict() -> None:
    expression = StateExpression()
    assert expression.conditions((StateCondition(less_than={"expiresAt": 42}),)) == "(#n0 < :v0)"


@pytest.mark.arch("§4.1 §7.3")
@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("PreconditionFailed", PreconditionFailed),
        ("ConditionalRequestConflict", WriteConflict),
    ],
)
def test_object_store_translates_conditional_put_errors(
    code: str, expected: type[Exception]
) -> None:
    client = Mock()
    client.put_object.side_effect = ClientError({"Error": {"Code": code}}, "PutObject")
    objects = S3ObjectStore(client, EvidenceBuckets("journal", "fiscal"))

    with pytest.raises(expected):
        objects.put_if_absent("admissions/fixture", b"fixture")


@pytest.mark.arch("§4.1 §7.3")
@pytest.mark.parametrize("code", ["NoSuchKey", "NoSuchVersion", "AccessDenied"])
def test_object_store_distinguishes_missing_objects_from_access_denial(code: str) -> None:
    client = Mock()
    original = ClientError({"Error": {"Code": code}}, "GetObject")
    client.get_object.side_effect = original
    objects = S3ObjectStore(client, EvidenceBuckets("journal", "fiscal"))

    if code == "AccessDenied":
        with pytest.raises(ClientError) as observed:
            objects.get("signed/fixture", version_id="fixture-version")
        assert observed.value is original
    else:
        assert objects.get("signed/fixture", version_id="fixture-version") is None


@pytest.mark.arch("§7.3")
@pytest.mark.parametrize(
    ("prefix", "expected"),
    [
        ("admissions/", "journal"),
        ("email-events/", "journal"),
        ("suppressions/", "journal"),
        ("claim/", "fiscal"),
        ("signed/", "fiscal"),
        ("attempts/", "fiscal"),
        ("authorized/", "fiscal"),
        ("delivered/", "fiscal"),
        ("deliveries/", "fiscal"),
        ("other/", None),
    ],
)
def test_object_store_routes_evidence_by_prefix(prefix: str, expected: str | None) -> None:
    client = Mock()
    client.put_object.return_value = {"VersionId": "fixture-version"}
    objects = S3ObjectStore(client, EvidenceBuckets("journal", "fiscal"))

    if expected is None:
        with pytest.raises(ValueError):
            objects.put_if_absent(f"{prefix}fixture", b"fixture")
        client.put_object.assert_not_called()
    else:
        objects.put_if_absent(f"{prefix}fixture", b"fixture")
        assert client.put_object.call_args.kwargs["Bucket"] == expected


@pytest.mark.arch("§6 §7.1")
def test_dynamo_batch_filter_keeps_last_evaluated_key_on_empty_page() -> None:
    client = Mock()
    last = {"PK": {"S": "BATCH#fixture"}, "SK": {"S": "ITEM#00001"}}
    client.query.return_value = {"Items": [], "LastEvaluatedKey": last}
    store = DynamoStateStore(client, "fixture")
    rows = StateRange("BATCH#fixture", "ITEM#", "ITEM#~", equal=("rowState", "AUTHORIZED"))
    page = store.query_strong(rows, limit=1)
    query = client.query.call_args.kwargs
    assert page.items == () and page.next_sort_key == "ITEM#00001"
    assert query["ConsistentRead"] is True
    assert query["FilterExpression"] == "#field = :match"
    assert query["ExpressionAttributeNames"] == {"#field": "rowState"}
    assert query["ExpressionAttributeValues"][":match"] == {"S": "AUTHORIZED"}


@pytest.mark.arch("§7.4.3")
def test_restore_listing_skips_head_and_matches_the_cursor_etag() -> None:
    client = Mock()
    objects = S3ObjectStore(client, EvidenceBuckets("journal", "fiscal"))
    client.list_objects_v2.return_value = {
        "CommonPrefixes": [{"Prefix": "admissions/test/issuer/"}],
        "NextContinuationToken": "next",
    }
    page = objects.list_prefix("admissions/test/", limit=1, view=ListingView.PREFIXES)
    assert page.prefixes == ("admissions/test/issuer/",)
    assert client.list_objects_v2.call_args.kwargs["Delimiter"] == "/"
    instant = datetime(2026, 1, 1, tzinfo=UTC)
    client.list_objects_v2.return_value = {
        "Contents": [{"Key": "admissions/test/issuer/key/decision.json", "LastModified": instant}]
    }
    detail = objects.list_prefix(page.prefixes[0], limit=1, view=ListingView.MODIFIED)
    assert detail.modified == {"admissions/test/issuer/key/decision.json": instant}
    client.head_object.assert_not_called()
    client.put_object.return_value = {"VersionId": "new"}
    objects.put_if_match("restores/run/cursor.json", b"2", "old-tag")
    assert client.put_object.call_args.kwargs["IfMatch"] == "old-tag"
    assert "IfNoneMatch" not in client.put_object.call_args.kwargs


@pytest.mark.arch("§6.1")
def test_feed_writes_are_counted_only_after_commit() -> None:
    client = Mock()
    client.exceptions.TransactionCanceledException = ClientError
    client.transact_write_items.side_effect = ClientError(
        {"CancellationReasons": [{"Code": "ConditionalCheckFailed"}]}, "TransactWriteItems"
    )
    metrics: list[str] = []
    store = DynamoStateStore(client, "fixture", metric=metrics.append)
    changes = StateChanges(increment={"version": 1})
    head = StatePatch(StateKey("FEED#fixture", "HEAD"), changes)
    with pytest.raises(PreconditionFailed):
        store.transact((head,))
    assert metrics == ["FeedWriteConflict"]
    client.transact_write_items.side_effect = None
    store.transact((StatePatch(StateKey("DOC#fixture", "HEADER"), changes),))
    assert metrics == ["FeedWriteConflict"]
    store.transact((head, StatePatch(StateKey("FEED#fixture", "SEQ#fixture"), changes)))
    assert metrics == ["FeedWriteConflict", "FeedWrite"]
    metrics.clear()
    document = StatePatch(StateKey("DOC#fixture", "HEADER"), changes)
    store.transact((document, head))
    assert metrics == ["FeedWrite"]
    metrics.clear()
    store.transact((document, StatePatch(StateKey("DOC#other", "HEADER"), changes)))
    assert metrics == []


@pytest.mark.arch("§7.1 §8")
def test_recent_due_page_reads_bounded_range_in_reverse_order() -> None:
    client = Mock()
    client.query.return_value = {"Items": []}
    store = DynamoStateStore(client, "fixture")
    store.query_due("DUE#CERTIFICATION#B00", 180000, None, newest_since=60000)
    query = client.query.call_args.kwargs
    assert query["ScanIndexForward"] is False and query["Limit"] == 25
    assert "dueAt BETWEEN :since AND :until" in query["KeyConditionExpression"]
    assert query["ExpressionAttributeValues"][":since"] == {"N": "60000"}
    assert query["ExpressionAttributeValues"][":until"] == {"N": "180000"}
