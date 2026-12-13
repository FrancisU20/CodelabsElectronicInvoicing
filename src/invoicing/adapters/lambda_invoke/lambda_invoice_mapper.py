from json import loads
from typing import TYPE_CHECKING

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.admission.admission_error import UNAVAILABLE, AdmissionError
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.invoice_size_limits import LAMBDA_SYNC_BYTES
from invoicing.domain.hashing.canonical_json import canonical_json_bytes
from invoicing.ports.services.invoice_mapping_wire import (
    invoice_mapping_body,
    invoice_mapping_message,
)

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient


class LambdaInvoiceMapper:
    def __init__(
        self, client: "LambdaClient", function_arn: str, client_id: str, issuer_id: str
    ) -> None:
        self._client = client
        self._function_arn = function_arn
        self._client_id = client_id
        self._issuer_id = issuer_id

    def prepare(self, scope: AdmissionScope, body: str) -> str:
        if scope.client_id != self._client_id or scope.issuer_id != self._issuer_id:
            return body
        payload = canonical_json_bytes(invoice_mapping_message(body))
        if len(payload) > LAMBDA_SYNC_BYTES:
            raise AdmissionError(UNAVAILABLE)
        try:
            reply = self._client.invoke(
                FunctionName=self._function_arn,
                InvocationType="RequestResponse",
                Payload=payload,
            )
            with reply["Payload"] as stream:
                if reply.get("FunctionError") or reply["StatusCode"] != 200:
                    raise AdmissionError(UNAVAILABLE)
                content = stream.read(LAMBDA_SYNC_BYTES + 1)
                if len(content) > LAMBDA_SYNC_BYTES:
                    raise AdmissionError(UNAVAILABLE)
                return invoice_mapping_body(loads(content))
        except (BotoCoreError, ClientError, KeyError, ValueError, RecursionError):
            raise AdmissionError(UNAVAILABLE) from None
