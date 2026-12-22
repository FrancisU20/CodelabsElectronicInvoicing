import json
from functools import cache

from jsonschema import Draft202012Validator

from contract.api_version import API_VERSION
from contract.build_contract import build_contract
from contract.channel import Channel
from contract.public_operation import PublicOperation
from contract.public_operations import PUBLIC_OPERATIONS
from contract.serialize_document import serialize_document
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.http_response import HttpResponse

type Node = dict[str, JsonValue]


@cache
def document() -> Node:
    content = serialize_document(build_contract(Channel.PREVIEW, API_VERSION))
    return node(json.loads(content))


def node(value: JsonValue, *path: str) -> Node:
    if path:
        assert isinstance(value, dict)
        return node(value[path[0]], *path[1:])
    assert isinstance(value, dict)
    return value


def operation(name: str) -> Node:
    published: PublicOperation = PUBLIC_OPERATIONS[name]
    return node(document(), "paths", published.path, published.method)


def content(owner: Node) -> Node:
    return node(owner, "content", "application/json")


def examples(owner: Node) -> dict[str, JsonValue]:
    return {
        name: node(example)["value"] for name, example in node(content(owner), "examples").items()
    }


def violations(schema: Node, value: JsonValue, *, closed: bool = False) -> list[str]:
    schemas = node(document(), "components", "schemas")
    embedded: Node = {"components": {"schemas": schemas}, **schema}
    validator = Draft202012Validator(_closed(embedded) if closed else embedded)
    return [problem.message for problem in validator.iter_errors(value)]


def assert_documented(name: str, reply: HttpResponse) -> JsonValue:
    response = node(operation(name), "responses", str(reply.status_code))
    body: JsonValue = json.loads(reply.body)
    assert violations(node(content(response), "schema"), body, closed=True) == []
    declared = node(response.get("headers", {}))
    assert reply.headers.keys() - {"Content-Type", "Cache-Control"} <= declared.keys()
    return body


def _closed(schema: JsonValue) -> Node:
    closed = _close(schema)
    return node(closed)


def _close(schema: JsonValue) -> JsonValue:
    match schema:
        case dict():
            strict: Node = {"additionalProperties": False} if "properties" in schema else {}
            return {**{key: _close(value) for key, value in schema.items()}, **strict}
        case list():
            return list(map(_close, schema))
        case _:
            return schema
