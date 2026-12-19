from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from invoicing.adapters.recovery.stage2_package import PARTIAL_FAILURES, STREAM_START, TABLE
from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX
from invoicing.application.restore.switch_inventory import SwitchInventory
from invoicing.application.restore.switch_package import PUBLISHER, SwitchPackage

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient
    from mypy_boto3_lambda.type_defs import FunctionConfigurationResponseTypeDef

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
        self._require_mapping(stream, publisher, consumers)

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
            if package.binding and name in names:
                self._require_stopped(name, version)
                package.binding.require_worker(name.removeprefix(self.prefix), variables)
            if name in workers:
                if version != LATEST or target != destination:
                    raise ValueError("Unexpected table consumer")
                if variables.get(generation_key) != workers[name]:
                    raise ValueError("Unexpected worker generation")
            elif target.rpartition("/")[-1] in (source, destination) or (name in names and target):
                raise ValueError("Unexpected table consumer")
            return name, function["FunctionArn"]

        return dict(map(configuration, self._revisions(names)))

    def _require_mapping(self, stream: str, publisher: str, consumers: tuple[str, ...]) -> None:
        watched = consumers or (publisher,)
        qualified = tuple(consumer + ":" for consumer in watched)
        matches = [
            (
                entry.get("EventSourceArn"),
                entry.get("FunctionArn"),
                entry.get("State"),
                not consumers
                or (
                    entry.get("FunctionResponseTypes") == [PARTIAL_FAILURES]
                    and entry.get("StartingPosition") == STREAM_START
                ),
            )
            for page in self.functions.get_paginator("list_event_source_mappings").paginate()
            for entry in page["EventSourceMappings"]
            if entry.get("EventSourceArn") == stream
            or entry.get("FunctionArn") in watched
            or entry.get("FunctionArn", "").startswith(qualified)
        ]
        if matches != [(stream, publisher, "Enabled", True)]:
            raise ValueError("Unexpected live stream mapping")
