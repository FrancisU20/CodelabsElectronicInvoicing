from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from infra.simulator_names import SimulatorNames
from invoicing.adapters.sri_soap.dev_dispatcher_auth import DevDispatcherAuth
from invoicing.application.restore.rehearsal_binding import REHEARSAL_PREFIX, RehearsalBinding
from invoicing.application.restore.switch_package import PUBLISHER
from invoicing.composition.rehearsal_events import (
    CONSUMER_QUEUES,
    STREAM_SETTING,
    queue_settings,
    queue_url,
)
from invoicing.domain.dispatch.dispatch_lane import DispatchLane

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient
    from mypy_boto3_sqs import SQSClient


@dataclass(frozen=True, slots=True)
class RehearsalRoutes:
    functions: "LambdaClient"
    queues: "SQSClient"

    def bind(self, binding: RehearsalBinding) -> RehearsalBinding:
        names = SimulatorNames(
            UUID(binding.source.removeprefix(REHEARSAL_PREFIX + "restore-")), binding.run
        )
        account = dict(binding.settings)["DEPLOYMENT_ACCOUNT"]
        region = binding.stream.split(":")[3]
        if self.functions.meta.region_name != region or self.queues.meta.region_name != region:
            raise ValueError("Unexpected inventory region")
        sri = self._simulator(names, account, "sri")
        email = self._simulator(names, account, "email")
        soap = self._destination(sri, region)
        urls = {
            variable: self._queue(account, names.run, component)
            for component, variable in CONSUMER_QUEUES.items()
        }
        routes = _routes(urls, soap, email, binding.stream)
        return replace(
            binding, routes=tuple((name, tuple(values.items())) for name, values in routes.items())
        )

    def _simulator(
        self, names: SimulatorNames, account: str, channel: Literal["sri", "email"]
    ) -> str:
        name = names.function(channel)
        expected = f"arn:aws:lambda:{self.functions.meta.region_name}:{account}:function:{name}"
        observed = self.functions.get_function_configuration(FunctionName=expected)
        variables = {"SIMULATOR_TABLE": names.stack}
        if channel == "sri":
            variables["SIMULATOR_RECEIPT_BUCKET"] = names.receipts
        reserved = self.functions.get_function_concurrency(FunctionName=expected).get(
            "ReservedConcurrentExecutions"
        )
        if (
            observed.get("FunctionArn") != expected
            or observed.get("FunctionName") != name
            or observed.get("State") != "Active"
            or observed.get("LastUpdateStatus") != "Successful"
            or observed.get("Version") != "$LATEST"
            or observed.get("Role") != f"arn:aws:iam::{account}:role/{name}"
            or observed.get("Handler") != f"simulators.{channel}.handler.handler"
            or observed.get("Environment") != {"Variables": variables}
            or type(reserved) is not int
            or reserved != 0
        ):
            raise ValueError("Unexpected simulator inventory")
        return expected

    def _destination(self, sri: str, region: str) -> str:
        endpoint = self.functions.get_function_url_config(FunctionName=sri)
        if endpoint.get("FunctionArn") != sri or endpoint.get("AuthType") != "AWS_IAM":
            raise ValueError("Unexpected SOAP function URL binding")
        url = endpoint["FunctionUrl"]
        host = DevDispatcherAuth.require_host(url, region)
        if url != f"https://{host}/":
            raise ValueError("Unexpected SOAP URL")
        return url

    def _queue(self, account: str, run: UUID, component: str) -> str:
        name = f"{REHEARSAL_PREFIX}{run.hex}-{component}"
        region = self.queues.meta.region_name
        expected = queue_url(region, account, f"{REHEARSAL_PREFIX}{run.hex}-", component)
        observed = self.queues.get_queue_url(QueueName=name, QueueOwnerAWSAccountId=account)
        if observed.get("QueueUrl") != expected:
            raise ValueError("Unexpected rehearsal queue URL")
        attributes = self.queues.get_queue_attributes(
            QueueUrl=expected, AttributeNames=["QueueArn"]
        )
        if (
            attributes.get("Attributes", {}).get("QueueArn")
            != f"arn:aws:sqs:{region}:{account}:{name}"
        ):
            raise ValueError("Unexpected rehearsal queue identity")
        return expected


def _routes(urls: dict[str, str], soap: str, email: str, stream: str) -> dict[str, dict[str, str]]:
    routes = {
        name: queue_settings(name, urls) for name in (*CONSUMER_QUEUES, PUBLISHER, "reconciler")
    }
    routes[PUBLISHER][STREAM_SETTING] = stream
    routes["delivery-worker"]["EMAIL_SIMULATOR_ARN"] = email
    routes["authorization-poller"]["SRI_SIMULATOR_URL"] = soap
    return routes | {
        lane.value: {**routes[lane], "DISPATCH_LANE": lane.value, "SRI_SIMULATOR_URL": soap}
        for lane in DispatchLane
    }
