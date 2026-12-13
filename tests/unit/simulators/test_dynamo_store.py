import boto3
import pytest
from botocore.stub import Stubber

from simulators import dynamo_store
from simulators.dynamo_store import DynamoStore
from simulators.simulator_record import SimulatorRecord


@pytest.mark.arch("§5.1")
def test_conditional_write_preserves_existing_receipt_and_sets_ttl(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(dynamo_store, "time", lambda: 1_000)
    client = boto3.client(
        "dynamodb",
        region_name="us-east-1",
        aws_access_key_id="synthetic-key",
        aws_secret_access_key="synthetic-secret",
    )
    entry = SimulatorRecord("ISSUER#0000000000001", "RECEIPT#synthetic", {})
    expected = {
        "TableName": "invoicing-dev-simulators",
        "Item": {
            "pk": {"S": entry.partition},
            "sk": {"S": entry.sort_key},
            "expiresAt": {"N": "605800"},
            "attributes": {"M": {}},
        },
        "ConditionExpression": "attribute_not_exists(pk) OR expiresAt <= :now",
        "ExpressionAttributeValues": {":now": {"N": "1000"}},
    }
    with Stubber(client) as stub:
        stub.add_client_error(
            "put_item", "ConditionalCheckFailedException", expected_params=expected
        )
        assert DynamoStore(client, "invoicing-dev-simulators").write(entry, unique=True) is False
