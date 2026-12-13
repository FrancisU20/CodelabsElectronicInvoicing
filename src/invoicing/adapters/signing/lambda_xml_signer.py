import json
from typing import TYPE_CHECKING

from botocore.exceptions import BotoCoreError, ClientError

from invoicing.application.admission.invoice_size_limits import LAMBDA_SYNC_BYTES
from invoicing.application.signing.signing_error import SigningError
from invoicing.application.signing.signing_error_code import SigningErrorCode
from invoicing.domain.hashing.canonical_json import JsonValue, canonical_json_bytes
from invoicing.ports.services.signer_wire import decode_xml, encode_request
from invoicing.ports.services.signing_request import SigningRequest

if TYPE_CHECKING:
    from mypy_boto3_lambda import LambdaClient


class LambdaXmlSigner:
    def __init__(self, client: "LambdaClient", function_arn: str) -> None:
        self._client = client
        self._function_arn = function_arn

    def sign(self, request: SigningRequest) -> bytes:
        try:
            payload = canonical_json_bytes(encode_request(request))
            if len(payload) > LAMBDA_SYNC_BYTES:
                raise SigningError(SigningErrorCode.INVALID_INVOICE)
            reply = self._client.invoke(
                FunctionName=self._function_arn,
                InvocationType="RequestResponse",
                Payload=payload,
            )
            with reply["Payload"] as stream:
                if reply.get("FunctionError") or reply["StatusCode"] != 200:
                    raise SigningError(SigningErrorCode.SIGNER_UNAVAILABLE)
                envelope: JsonValue = json.loads(stream.read())
            match envelope:
                case {"signedXml": str(encoded)}:
                    return decode_xml(encoded)
                case {"code": str(code)} if code in SigningErrorCode:
                    raise SigningError(SigningErrorCode(code))
                case _:
                    raise SigningError(SigningErrorCode.SIGNER_UNAVAILABLE)
        except SigningError:
            raise
        except (BotoCoreError, ClientError, ValueError, KeyError):
            raise SigningError(SigningErrorCode.SIGNER_UNAVAILABLE) from None
