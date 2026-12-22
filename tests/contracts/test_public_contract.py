import re
from itertools import chain
from pathlib import Path

import pytest

import contract.build_contract as builder
from contract.api_version import API_VERSION
from contract.build_contract import build_contract
from contract.channel import Channel
from contract.contract_error import ContractError
from contract.exposure import Exposure
from contract.find_private_data import find_private_data
from contract.public_operations import PUBLIC_OPERATIONS
from contract.route_exposure import ROUTE_EXPOSURE
from contract.serialize_document import serialize_document
from infra.pilot_api import API_ROUTES, BREVO_ROUTE
from invoicing.application.feed.feed_keys import FEED_RETENTION
from invoicing.application.security.url_expiry import SIGNED_URL_SECONDS
from invoicing.application.series import series_turns
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.handlers.custody_handler import ROUTES as CUSTODY_ROUTES
from invoicing.handlers.m2m_route import DOCUMENT_ROUTES, ISSUER_ROUTES, M2mRoute
from tests.contracts.public_contract import (
    content,
    document,
    examples,
    node,
    operation,
    violations,
)

OPERATIONS = tuple(PUBLIC_OPERATIONS)

PREVIEW_ROUTES = {
    **ROUTE_EXPOSURE,
    **dict.fromkeys((entry.route for entry in PUBLIC_OPERATIONS.values()), Exposure.PREVIEW),
}


def test_export_twice_returns_the_same_bytes() -> None:
    first, second = (
        serialize_document(build_contract(Channel.PREVIEW, API_VERSION)) for _ in range(2)
    )
    assert first == second
    assert find_private_data(first) == []


def test_every_api_route_is_classified() -> None:
    custody = {route for route, _ in CUSTODY_ROUTES.values()}
    assert ROUTE_EXPOSURE.keys() == API_ROUTES.keys() | custody | {BREVO_ROUTE}
    handled = {
        *(f"{method} /v1/issuers/{{issuerId}}/{action}" for method, action in ISSUER_ROUTES),
        *(
            f"{method} /v1/documents/{{documentId}}/{action}".rstrip("/")
            for method, action in DOCUMENT_ROUTES
        ),
    }
    assert handled <= ROUTE_EXPOSURE.keys()


def test_only_published_routes_reach_the_document() -> None:
    published = {
        f"{method.upper()} {path}"
        for path, item in node(document(), "paths").items()
        for method in node(item)
    }
    visible = {
        route for route, exposure in ROUTE_EXPOSURE.items() if exposure is not Exposure.INTERNAL
    }
    assert published == visible == {entry.route for entry in PUBLIC_OPERATIONS.values()}
    assert "webhooks" not in document()


@pytest.mark.parametrize("name", OPERATIONS)
def test_operation_uses_the_scope_and_parameters_of_the_code(name: str) -> None:
    published, described = PUBLIC_OPERATIONS[name], operation(name)
    route = M2mRoute.match(
        published.method.upper(), re.sub(r"\{\w+\}", "identifier", published.path)
    )
    assert route is not None and described["security"] == [{"oauth": [route.scope]}]
    parameters = described["parameters"]
    assert isinstance(parameters, list)
    declared = {str(node(entry)["name"]) for entry in parameters if node(entry)["in"] == "path"}
    assert declared == set(re.findall(r"\{(\w+)\}", published.path))


@pytest.mark.parametrize("name", OPERATIONS)
def test_examples_match_their_schema(name: str) -> None:
    described = operation(name)
    request = described.get("requestBody")
    owners = [
        *map(node, node(described, "responses").values()),
        *([node(request)] if request else []),
    ]
    problems = chain.from_iterable(
        violations(node(content(owner), "schema"), example, closed=True)
        for owner in owners
        for example in examples(owner).values()
    )
    assert list(problems) == []


@pytest.mark.parametrize("name", OPERATIONS)
def test_scenarios_point_to_existing_examples(name: str) -> None:
    described = operation(name)
    scenarios = described["x-codelabs-scenarios"]
    assert isinstance(scenarios, list) and scenarios
    assert all(
        node(scenario)["example"]
        in examples(node(described, "responses", str(node(scenario)["status"])))
        for scenario in scenarios
    )


def test_descriptions_state_the_limits_of_the_code() -> None:
    assert f"{FEED_RETENTION.days} días" in str(operation("listChanges")["description"])
    schemas = node(document(), "components", "schemas")
    assert SIGNED_URL_SECONDS == 300
    assert "cinco minutos" in str(node(schemas, "DownloadUrl", "properties", "url")["description"])


@pytest.mark.parametrize("name", ["FiscalStatus", "ConflictCode"])
def test_every_enum_value_is_described(name: str) -> None:
    schema = node(document(), "components", "schemas", name)
    assert schema["enum"] == re.findall(r"^- `(\w+)`", str(schema["description"]), re.MULTILINE)


def test_conflict_codes_are_the_ones_a_document_receives() -> None:
    source = Path(series_turns.__file__).read_text("utf-8")
    assigned = set(re.findall(r"_conflict\(document, SeriesErrorCode\.(\w+)", source))
    schema = node(document(), "components", "schemas", "ConflictCode")
    assert schema["enum"] == [code for code in SeriesErrorCode if code.name in assigned]


def test_production_publishes_the_public_operations() -> None:
    published = node(build_contract(Channel.PRODUCTION, API_VERSION), "paths")
    assert published.keys() == {entry.path for entry in PUBLIC_OPERATIONS.values()}


def test_production_rejects_a_contract_without_released_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(builder, "ROUTE_EXPOSURE", PREVIEW_ROUTES)
    with pytest.raises(ContractError, match="No operation is published"):
        build_contract(Channel.PRODUCTION, API_VERSION)


def test_production_publishes_only_released_operations(monkeypatch: pytest.MonkeyPatch) -> None:
    route = PUBLIC_OPERATIONS["getDocument"].route
    monkeypatch.setattr(builder, "ROUTE_EXPOSURE", {**PREVIEW_ROUTES, route: Exposure.RELEASED})
    published = build_contract(Channel.PRODUCTION, "1.0.0")
    assert list(node(published, "paths")) == ["/v1/documents/{documentId}"]


@pytest.mark.parametrize(
    "value",
    [
        "1" * 12,
        "arn:aws:s3:::bucket",
        "1" * 49,
        "1790000000001",
        "person@company.ec",
    ],
)
def test_private_data_is_detected(value: str) -> None:
    assert find_private_data(f'{{"example":"{value}"}}'.encode())


def test_partial_release_hides_the_schemas_of_other_operations(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    released = {PUBLIC_OPERATIONS["getDocument"].route: Exposure.RELEASED}
    monkeypatch.setattr(builder, "ROUTE_EXPOSURE", {**PREVIEW_ROUTES, **released})
    partial = node(build_contract(Channel.PRODUCTION, API_VERSION))
    schemas = node(partial, "components", "schemas")
    assert schemas.keys() >= {"Document", "FiscalStatus", "Error"}
    assert not schemas.keys() & {"InvoiceRequest", "InvoiceLine", "Snapshot", "DownloadUrl"}
