from contract.channel import Channel
from contract.contract_error import ContractError
from contract.describe_errors import describe_errors
from contract.exposure import Exposure
from contract.public_operation import PublicOperation
from contract.public_operations import PUBLIC_OPERATIONS
from contract.read_texts import read_texts
from contract.route_exposure import ROUTE_EXPOSURE
from contract.select_schemas import select_schemas
from infra.pilot_api import API_ROUTES
from invoicing.domain.hashing.canonical_json import JsonValue

OPENAPI_VERSION = "3.1.1"
AVAILABILITY = "x-codelabs-availability"
CHANNEL_EXPOSURE = {
    Channel.PREVIEW: (Exposure.RELEASED, Exposure.PREVIEW),
    Channel.PRODUCTION: (Exposure.RELEASED,),
}


def published_operations(channel: Channel) -> dict[str, PublicOperation]:
    return {
        name: operation
        for name, operation in PUBLIC_OPERATIONS.items()
        if ROUTE_EXPOSURE[operation.route] in CHANNEL_EXPOSURE[channel]
    }


def build_contract(channel: Channel, version: str) -> dict[str, JsonValue]:
    operations = published_operations(channel)
    if not operations:
        raise ContractError(f"No operation is published in {channel}")
    document = read_texts("document")
    info = document["info"]
    if not isinstance(info, dict):
        raise ContractError("Invalid contract information")
    paths: dict[str, JsonValue] = {
        operation.path: {operation.method: _operation(name, operation)}
        for name, operation in operations.items()
    }
    return {
        **document,
        "openapi": OPENAPI_VERSION,
        "info": {**info, "version": version},
        "paths": paths,
        "components": {
            "securitySchemes": {"oauth": _oauth(operations)},
            "schemas": select_schemas(paths, read_texts("schemas")),
        },
    }


def _operation(name: str, operation: PublicOperation) -> JsonValue:
    texts = read_texts(f"operations/{name}")
    success = texts["responses"]
    if not isinstance(success, dict):
        raise ContractError(f"Invalid responses: {name}")
    return {
        **texts,
        "operationId": name,
        AVAILABILITY: ROUTE_EXPOSURE[operation.route],
        "security": [{"oauth": [API_ROUTES[operation.route]]}],
        "responses": {**success, **describe_errors(operation.errors)},
    }


def _oauth(operations: dict[str, PublicOperation]) -> JsonValue:
    descriptions = read_texts("scopes")
    scopes = sorted({API_ROUTES[operation.route] for operation in operations.values()})
    return {
        "type": "oauth2",
        "description": "Credenciales de cliente OAuth 2.0.",
        "flows": {
            "clientCredentials": {
                "tokenUrl": "https://auth.example.com/oauth2/token",
                "scopes": {scope: descriptions[scope] for scope in scopes},
            }
        },
    }
