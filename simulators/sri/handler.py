from base64 import b64decode
from os import environ
from time import sleep

import boto3

from simulators.dynamo_store import DynamoStore
from simulators.inputs import record
from simulators.simulator_store import SimulatorStore
from simulators.sri.receipt_objects import ReceiptObjects
from simulators.sri.s3_receipt_objects import S3ReceiptObjects
from simulators.sri.service import control
from simulators.sri.soap import AUTHORIZATION_PATH, RECEPTION_PATH, handle_soap


def handler(event: dict[str, object], _context: object) -> dict[str, object]:
    store = DynamoStore(boto3.client("dynamodb"), environ["SIMULATOR_TABLE"])
    objects = S3ReceiptObjects(boto3.client("s3"), environ["SIMULATOR_RECEIPT_BUCKET"])
    return handle_event(store, objects, event)


def handle_event(
    store: SimulatorStore, objects: ReceiptObjects, event: dict[str, object]
) -> dict[str, object]:
    if "requestContext" not in event:
        return control(store, event)
    context = event.get("requestContext")
    http = context.get("http") if record(context) else None
    path = event.get("rawPath")
    if not record(http) or http.get("method") != "POST":
        return {"statusCode": 405, "body": ""}
    if path not in (RECEPTION_PATH, AUTHORIZATION_PATH) or not isinstance(path, str):
        return {"statusCode": 404, "body": ""}
    body = event.get("body")
    if not isinstance(body, str):
        return {"statusCode": 400, "body": ""}
    try:
        payload = (
            b64decode(body, validate=True)
            if event.get("isBase64Encoded") is True
            else body.encode()
        )
    except ValueError:
        return {"statusCode": 400, "body": ""}
    status, response, delay_ms = handle_soap(store, objects, path, payload)
    if delay_ms:
        sleep(delay_ms / 1_000)
    return {
        "statusCode": status,
        "headers": {"content-type": "text/xml"},
        "body": response.decode(),
    }
