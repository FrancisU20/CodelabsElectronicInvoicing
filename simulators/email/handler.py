from os import environ

import boto3

from simulators.dynamo_store import DynamoStore
from simulators.email.return_events import ReturnEvents
from simulators.email.service import handle_email


def handler(event: dict[str, object], _context: object) -> dict[str, object]:
    store = DynamoStore(boto3.client("dynamodb"), environ["SIMULATOR_TABLE"])
    return handle_email(store, event, ReturnEvents())
