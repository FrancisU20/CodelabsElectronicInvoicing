from collections.abc import Callable
from json import loads
from typing import TYPE_CHECKING

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.delivery.ride_artifact import ride_key
from invoicing.application.delivery.ride_request import RECOVERY_SELECTION_MISSING, RideRequest
from invoicing.application.delivery.ride_selection_missing import RideSelectionMissing
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.objects.object_ref import ObjectRef

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient


class LambdaRideGenerator:
    def __init__(
        self,
        client: "LambdaClient",
        function_arn: str,
        has_time: Callable[[], bool] | None = None,
    ) -> None:
        self._client = client
        self._function_arn = function_arn
        self._has_time = has_time

    def generate(self, request: RideRequest) -> ObjectRef:
        if self._has_time is not None and not self._has_time():
            raise TimeoutError("Insufficient delivery time for RIDE invocation")
        try:
            reference = self._invoke(request)
        except (BotoCoreError, ClientError, KeyError, ValueError, RecursionError):
            raise ValueError("RIDE generation unavailable") from None
        expected = ride_key(request.progress, authorized=request.authorized)
        if reference.key != expected or reference.version_id in {"", "null"}:
            raise ValueError("Invalid RIDE generation result")
        return reference

    def _invoke(self, request: RideRequest) -> ObjectRef:
        reply = self._client.invoke(
            FunctionName=self._function_arn,
            InvocationType="RequestResponse",
            Payload=canonical_json_bytes(request.encode()),
        )
        with reply["Payload"] as stream:
            if reply.get("FunctionError") or reply["StatusCode"] != 200:
                raise ValueError("RIDE generation failed")
            match loads(stream.read()):
                case {"status": status} if (
                    request.recover_only and status == RECOVERY_SELECTION_MISSING
                ):
                    raise RideSelectionMissing(
                        "RIDE has no archived artifact or template selection"
                    )
                case {"key": str(key), "versionId": str(version)}:
                    return ObjectRef(key, version)
                case _:
                    raise ValueError("Missing RIDE artifact reference")
