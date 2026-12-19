from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from invoicing.adapters.recovery.stage2_package import TABLE
from invoicing.application.restore.switch_package import PUBLISHER, SwitchPackage

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient


@dataclass(frozen=True, slots=True)
class Stage2Topology:
    functions: "LambdaClient"
    stack_functions: Callable[[], tuple[str, ...]]
    prefix: str

    def verify(self, package: SwitchPackage, table: str, stream: str) -> None:
        stack_functions = self.stack_functions()
        expected = package.workers | package.stateless
        if (
            not self.prefix
            or not table
            or not stream
            or Counter(stack_functions) != Counter(self.prefix + name for name in expected)
        ):
            raise ValueError("Unexpected stack inventory")
        names = tuple(
            entry["FunctionName"]
            for page in self.functions.get_paginator("list_functions").paginate()
            for entry in page["Functions"]
        )
        if len(set(names)) != len(names) or not set(stack_functions).issubset(names):
            raise ValueError("Missing Lambda configuration")
        publisher = self._require_functions(package, names, table)
        self._require_mapping(stream, publisher)

    def _require_functions(self, package: SwitchPackage, names: tuple[str, ...], table: str) -> str:
        expected = {self.prefix + name for name in package.workers | package.stateless}

        def configuration(name: str) -> tuple[str, str]:
            function = self.functions.get_function_configuration(FunctionName=name)
            environment = function.get("Environment", {})
            if "Error" in environment or function.get("FunctionName") != name:
                raise ValueError("Unreadable Lambda configuration")
            if name in expected and (
                function.get("State") != "Active"
                or function.get("LastUpdateStatus") != "Successful"
            ):
                raise ValueError("Unstable Lambda configuration")
            target = environment.get("Variables", {}).get(TABLE)
            component = name.removeprefix(self.prefix)
            bound = name.startswith(self.prefix) and component in package.workers
            if (bound and target != table) or (not bound and target == table):
                raise ValueError("Unexpected table consumer")
            if name.startswith(self.prefix) and component in package.stateless and target:
                raise ValueError("Unexpected stateful function")
            return name, function["FunctionArn"]

        functions = dict(map(configuration, names))
        return functions[self.prefix + PUBLISHER]

    def _require_mapping(self, stream: str, publisher: str) -> None:
        matches = [
            (entry.get("EventSourceArn"), entry.get("FunctionArn"), entry.get("State"))
            for page in self.functions.get_paginator("list_event_source_mappings").paginate()
            for entry in page["EventSourceMappings"]
            if entry.get("EventSourceArn") == stream
            or entry.get("FunctionArn") == publisher
            or entry.get("FunctionArn", "").startswith(publisher + ":")
        ]
        if matches != [(stream, publisher, "Enabled")]:
            raise ValueError("Unexpected live stream mapping")
