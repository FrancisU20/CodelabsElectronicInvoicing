import json
from collections.abc import Mapping
from urllib.parse import quote

from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.series.gap_resolution_request import GapResolutionRequest
from invoicing.application.series.resolve_series_gap import ResolveSeriesGap
from invoicing.application.series.series_error import SeriesError
from invoicing.application.series.series_error_code import SeriesErrorCode
from invoicing.application.series.series_identity import SeriesIdentity
from invoicing.domain.hashing.canonical_json import JsonValue
from invoicing.handlers.http_json import json_object, json_response
from invoicing.handlers.http_request import HttpRequest
from invoicing.handlers.http_response import HttpResponse
from invoicing.ports.write_conflict import WriteConflict

RESOLUTION_RESPONSES: Mapping[SeriesErrorCode, int] = {
    SeriesErrorCode.RESOLUTION_NOT_ENABLED: 422,
    SeriesErrorCode.BUSINESS_KEY_CONFLICT: 409,
    SeriesErrorCode.GAP_NOT_OPEN: 409,
}


class GapResolutionHandler:
    def __init__(self, resolve: ResolveSeriesGap) -> None:
        self._resolve = resolve

    def handle(self, scope: AdmissionScope, request: HttpRequest) -> HttpResponse:
        prefix = f"/v1/issuers/{quote(scope.issuer_id, safe='')}/series/"
        path = request.path
        if (
            request.method != "POST"
            or not path.startswith(prefix)
            or not path.endswith("/gap-resolutions")
        ):
            return json_response(404, {"code": "NOT_FOUND"})
        series_id = path.removeprefix(prefix).removesuffix("/gap-resolutions")
        try:
            establishment, point, document_type = series_id.split("-")
            series = SeriesIdentity(
                scope.environment, scope.issuer_ruc, establishment, point, document_type
            )
            payload: JsonValue = json.loads(request.body, object_pairs_hook=json_object)
            command = GapResolutionRequest.from_payload(payload)
        except (ValueError, RecursionError):
            return json_response(400, {"code": "INVALID_REQUEST"})
        try:
            replay = self._resolve.execute(scope, series, command)
        except SeriesError as error:
            return json_response(RESOLUTION_RESPONSES[error.code], {"code": error.code})
        except WriteConflict:
            return json_response(503, {"code": "GAP_RESOLUTION_RETRY"}, {"Retry-After": "1"})
        return json_response(
            202,
            {"gapResolutionId": command.identifier},
            {"Idempotent-Replay": "true"} if replay else {},
        )
