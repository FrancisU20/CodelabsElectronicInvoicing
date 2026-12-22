from contract.contract_error import ContractError
from invoicing.domain.hashing.canonical_json import JsonValue

ROUTE_TYPE = "AWS::ApiGatewayV2::Route"


def verify_deployment(document: dict[str, JsonValue], template: dict[str, JsonValue]) -> None:
    missing = _published_routes(document) - _deployed_routes(template)
    if missing:
        names = ", ".join(sorted(route for route, _ in missing))
        raise ContractError(f"The deployment does not serve: {names}")


def _published_routes(document: dict[str, JsonValue]) -> set[tuple[str, tuple[str, ...]]]:
    paths = document["paths"]
    if not isinstance(paths, dict):
        raise ContractError("Invalid contract paths")
    return {
        (f"{method.upper()} {path}", _scopes(operation))
        for path, methods in paths.items()
        if isinstance(methods, dict)
        for method, operation in methods.items()
    }


def _scopes(operation: JsonValue) -> tuple[str, ...]:
    match operation:
        case {"security": [{"oauth": list(scopes)}]}:
            return tuple(map(str, scopes))
        case _:
            raise ContractError("Every operation requires a scope")


def _deployed_routes(template: dict[str, JsonValue]) -> set[tuple[str, tuple[str, ...]]]:
    resources = template["Resources"]
    if not isinstance(resources, dict):
        raise ContractError("Invalid deployment template")
    return set(filter(None, map(_deployed_route, resources.values())))


def _deployed_route(resource: JsonValue) -> tuple[str, tuple[str, ...]] | None:
    match resource:
        case {
            "Type": str(kind),
            "Properties": {"RouteKey": str(route), "AuthorizationScopes": list(scopes)},
        } if kind == ROUTE_TYPE:
            return route, tuple(map(str, scopes))
        case _:
            return None
