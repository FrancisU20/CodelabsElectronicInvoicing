from io import BytesIO
from json import loads
from unittest.mock import Mock

import pytest

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.adapters.sqs.fair_queue import FairQueue
from invoicing.ports.messaging.intent_message import IntentMessage
from invoicing.ports.state.due_cursor import DueCursor
from invoicing.ports.state.state_changes import StateChanges
from invoicing.ports.state.state_condition import StateCondition
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_patch import StatePatch
from invoicing.ports.state.state_range import StateRange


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
