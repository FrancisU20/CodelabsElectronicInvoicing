from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from invoicing.adapters.recovery.stage2_package import (
    PARTIAL_FAILURES,
    STREAM_START,
    TABLE,
    pilot_stream_matches,
)
from invoicing.application.restore.rehearsal_binding import (
    REHEARSAL_PREFIX,
    RehearsalBinding,
)
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import (
    INVOICE_SETTINGS,
    PILOT_ISSUER,
    PILOT_KEYS,
    PILOT_STREAM,
    PUBLISHER,
    SwitchPackage,
    invoice_binding_matches,
    pilot_worker_binding,
)
from invoicing.ports.state.bulk_recovery_groups import BULK_RECOVERY_GROUPS, BulkRecoveryGroups

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient
    from mypy_boto3_lambda.type_defs import (
        EventSourceMappingConfigurationTypeDef,
        FunctionConfigurationResponseTypeDef,
    )

LATEST = "$LATEST"


@dataclass(frozen=True, slots=True)
class Stage2Topology:
    functions: "LambdaClient"
    stack_functions: Callable[[], tuple[str, ...]]
    prefix: str

    def verify(
        self, package: SwitchPackage, source: str, inventory: SwitchInventory, generation_key: str
    ) -> None:
        package.require_source(source, generation_key)
        if (self.prefix == REHEARSAL_PREFIX) != (package.binding is not None):
            raise ValueError("Unexpected rehearsal prefix")
        table = inventory.require_target(inventory.ingress_generation)
        stream = package.require_routes(inventory)
        stack_functions = self.stack_functions()
        expected = package.workers | package.stateless
        if (
            not self.prefix
            or not generation_key.strip()
            or generation_key == TABLE
            or not source
            or source == table
            or Counter(stack_functions) != Counter(self.prefix + name for name in expected)
        ):
            raise ValueError("Unexpected stack inventory")
        functions = self._require_functions(source, inventory, generation_key, package)
        publisher = functions[self.prefix + PUBLISHER]
        consumers = tuple(functions[name] for name in stack_functions) if package.binding else ()
        self._require_mapping(stream, publisher, consumers, package)

    def _revisions(self, names: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
        revisions = tuple(
            (entry["FunctionName"], entry["Version"])
            for page in self.functions.get_paginator("list_functions").paginate(
                FunctionVersion="ALL"
            )
            for entry in page["Functions"]
        )
        current = {name for name, version in revisions if version == LATEST}
        if (
            len(set(revisions)) != len(revisions)
            or not set(names).issubset(current)
            or any(name not in current for name, _ in revisions)
        ):
            raise ValueError("Missing Lambda configuration")
        return revisions

    def _configuration(self, name: str, version: str) -> "FunctionConfigurationResponseTypeDef":
        function = self.functions.get_function_configuration(FunctionName=name, Qualifier=version)
        if (
            "Error" in function.get("Environment", {})
            or function.get("FunctionName") != name
            or function.get("Version") != version
            or not function.get("FunctionArn")
        ):
            raise ValueError("Unreadable Lambda configuration")
        identifier = function["FunctionArn"]
        if version == LATEST and identifier.endswith(f":function:{name}:{LATEST}"):
            return {**function, "FunctionArn": identifier.removesuffix(f":{LATEST}")}
        return function

    def _require_stopped(self, name: str, version: str) -> None:
        if version != LATEST:
            raise ValueError("Unexpected rehearsal function version")
        limit = self.functions.get_function_concurrency(FunctionName=name)
        reserved = limit.get("ReservedConcurrentExecutions")
        if type(reserved) is not int or reserved != 0:
            raise ValueError("Expected a stopped rehearsal worker")

    def _require_functions(
        self,
        source: str,
        inventory: SwitchInventory,
        generation_key: str,
        package: SwitchPackage,
    ) -> dict[str, str]:
        names = tuple(self.prefix + name for name in package.workers | package.stateless)
        workers = {self.prefix + name: str(epoch) for name, _, epoch in inventory.routes}
        destination = inventory.routes[0][1]

        def configuration(revision: tuple[str, str]) -> tuple[str, str]:
            name, version = revision
            function = self._configuration(name, version)
            if name in names and (
                function.get("State") != "Active"
                or (version == LATEST and function.get("LastUpdateStatus") != "Successful")
            ):
                raise ValueError("Unstable Lambda configuration")
            variables = function.get("Environment", {}).get("Variables", {})
            target = variables.get(TABLE, "")
            if package.binding:
                self._require_rehearsal_function(package.binding, function, name in names)
            if name in workers and (package.pilot_issuer or PILOT_KEYS.intersection(variables)):
                _require_pilot_route(function, package, name == self.prefix + PUBLISHER, inventory)
            if name in workers:
                if version != LATEST or target != destination:
                    raise ValueError("Unexpected table consumer")
                if variables.get(generation_key) != workers[name]:
                    scope = "pilot " if package.pilot_issuer else ""
                    raise ValueError(f"Unexpected {scope}worker generation")
            elif target.rpartition("/")[-1] in (source, destination) or (name in names and target):
                raise ValueError("Unexpected table consumer")
            return name, function["FunctionArn"]

        return dict(map(configuration, self._revisions(names)))

    def _require_rehearsal_function(
        self,
        binding: RehearsalBinding,
        function: "FunctionConfigurationResponseTypeDef",
        owned: bool,
    ) -> None:
        variables = function.get("Environment", {}).get("Variables", {})
        failure = function.get("DeadLetterConfig", {}).get("TargetArn", "")
        if failure and (owned or failure.startswith(binding.queue_prefix)):
            raise ValueError("Unexpected rehearsal failure destination")
        if not owned:
            binding.require_external(variables)
            return
        name = function["FunctionName"]
        self._require_stopped(name, function["Version"])
        binding.require_worker(name.removeprefix(self.prefix), variables)

    def _require_mapping(
        self, stream: str, publisher: str, consumers: tuple[str, ...], package: SwitchPackage
    ) -> None:
        queue_prefix = package.binding.queue_prefix if package.binding else ""
        watched = consumers or (publisher,)
        qualified = tuple(consumer + ":" for consumer in watched)
        destination = package.destination
        prefixes = (
            (
                destination.table_arn + "/stream/",
                destination.table_arn.removesuffix(destination.table)
                + destination.source
                + "/stream/",
            )
            if destination
            else ()
        )
        matches = [
            (
                entry.get("EventSourceArn"),
                entry.get("FunctionArn"),
                entry.get("State"),
                _mapping_matches(entry, package),
            )
            for page in self.functions.get_paginator("list_event_source_mappings").paginate()
            for entry in page["EventSourceMappings"]
            if entry.get("EventSourceArn") == stream
            or entry.get("EventSourceArn", "").startswith(prefixes)
            or (
                queue_prefix
                and (
                    entry.get("EventSourceArn", "").startswith(queue_prefix)
                    or _failure_destination(entry).startswith(queue_prefix)
                )
            )
            or entry.get("FunctionArn") in watched
            or entry.get("FunctionArn", "").startswith(qualified)
        ]
        if matches != [(stream, publisher, "Enabled", True)]:
            raise ValueError("Unexpected live stream mapping")


def _mapping_matches(
    entry: "EventSourceMappingConfigurationTypeDef", package: SwitchPackage
) -> bool:
    if package.pilot_issuer:
        return pilot_stream_matches(entry)
    return not package.binding or (
        entry.get("FunctionResponseTypes") == [PARTIAL_FAILURES]
        and entry.get("StartingPosition") == STREAM_START
        and not _failure_destination(entry)
    )


def _require_pilot_route(
    function: "FunctionConfigurationResponseTypeDef",
    package: SwitchPackage,
    publisher: bool,
    inventory: SwitchInventory,
) -> None:
    if not package.destination:
        raise ValueError("Missing pilot destination")
    region, account = package.destination.stream.split(":")[3:5]
    name = function["FunctionName"]
    variables = function.get("Environment", {}).get("Variables", {})
    issuer = package.pilot_issuer
    if (
        not issuer
        or variables.get(PILOT_ISSUER) != issuer
        or (
            bool(INVOICE_SETTINGS.intersection(variables))
            != (package.invoice_writer and name == "invoicing-production-api")
        )
        or (
            INVOICE_SETTINGS.intersection(variables)
            and not invoice_binding_matches(variables, name)
        )
        or pilot_worker_binding(variables) != package.pilot
        or variables.get("DEPLOYMENT_ACCOUNT") != account
        or function.get("Role") != f"arn:aws:iam::{account}:role/{name}"
        or function.get("FunctionArn") != f"arn:aws:lambda:{region}:{account}:function:{name}"
        or not BulkRecoveryGroups.matches_pilot(issuer, variables.get(BULK_RECOVERY_GROUPS))
        or (publisher and variables.get(PILOT_STREAM) != inventory.streams[0][0])
    ):
        raise ValueError("Unexpected pilot recovery route")


def _failure_destination(entry: "EventSourceMappingConfigurationTypeDef") -> str:
    return entry.get("DestinationConfig", {}).get("OnFailure", {}).get("Destination", "")
