from collections import Counter
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
from botocore.exceptions import ClientError

from invoicing.application.dispatch.dispatch_settings import CERTIFICATION_LIMITS, RECEIVE_OPERATION
from invoicing.application.dispatch.soap_limiter import BULK_CALLS, CALLS
from invoicing.domain.access_key import AccessKey
from invoicing.domain.batch_row import row_document_id
from invoicing.ports.state.state_item import StateItem
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_put import StatePut
from tests.acceptance.test_invoice_admission import SCOPE
from tests.fakes.memory_state_store import MemoryStateStore
from tests.integration.batch_load import LoadRun
from tests.integration.batch_traffic import validate_series
from tests.integration.dev_batch import DevBatch
from tests.integration.load_sampling import OPERATIONS, _snapshot
from tests.integration.load_telemetry import LoadTelemetry
from tests.integration.test_dev_batch_load import reconcile_calls, require_overlap

pytestmark = pytest.mark.arch("§7.2 §8 §13 §17 P-15")
BATCH = "0" * 26
RUN = "synthetic"
SECONDS = range(2, 5)


def _instant(second: int) -> datetime:
    return datetime.fromtimestamp(second, UTC)


def _key(position: int) -> AccessKey:
    return AccessKey(
        _instant(2).date(),
        "01",
        SCOPE.issuer_ruc,
        "1",
        f"{position:03d}",
        "001",
        "000000001",
        "00000000",
        "1",
    )


def _sources() -> tuple[Mock, dict[str, Mock]]:
    dev = Mock(spec=DevBatch, scope=SCOPE, run=RUN, session=Mock(), objects=Mock(), store=Mock())
    service = dev.session.client.return_value
    variables = {
        "DEPLOYMENT_ENVIRONMENT": "dev",
        "FISCAL_ENVIRONMENT": "CERTIFICATION",
        "JOURNAL_BUCKET": "journal",
        "FISCAL_BUCKET": "fiscal",
        "STAGING_BUCKET": "stage",
        "CERTIFICATE_ROLE": "certificate",
    }
    service.get_function_configuration.return_value = {
        "Role": "fixture",
        "Environment": {"Variables": variables},
    }
    dev.store.get_strong.return_value.attributes = {"admissionKey": "owner"}
    service.head_object.return_value = {
        "ObjectLockMode": "GOVERNANCE",
        "ObjectLockRetainUntilDate": _instant(99),
    }
    pages = {
        name: Mock()
        for name in (
            "describe_alarms",
            "describe_alarm_history",
            "lookup_events",
            "list_object_versions",
            "filter_log_events",
        )
    }
    service.get_paginator.side_effect = pages.__getitem__
    pages["describe_alarms"].paginate.return_value = [{"MetricAlarms": [{"AlarmName": "dev-dlq"}]}]
    pages["describe_alarm_history"].paginate.return_value = [{"AlarmHistoryItems": []}]

    def identity(role: str) -> str:
        return dumps({"userIdentity": {"sessionContext": {"sessionIssuer": {"arn": role}}}})

    pages["lookup_events"].paginate.return_value = [
        {
            "Events": [
                {"EventTime": _instant(second), "CloudTrailEvent": identity(role)}
                for role, seconds in (("fixture", (1, 2, 2, 4, 5)), ("certificate", (2, 3, 3)))
                for second in seconds
            ]
        }
    ]
    pages["filter_log_events"].paginate.return_value = [
        {
            "events": [
                {
                    "timestamp": second * 1000,
                    "message": dumps({"runHash": sha256(RUN.encode()).hexdigest()[:12], **entry}),
                }
                for second, entry in (
                    (1, {"checkpointCut": 0}),
                    (2, {"manifestOffset": 0, "initDurationMs": 25}),
                    (3, {"checkpointCut": 1}),
                    (4, {"manifestOffset": 5000}),
                )
            ]
        }
    ]
    _storage(dev, pages["list_object_versions"])
    return dev, pages


def _storage(dev: Mock, paginator: Mock) -> None:
    def versions(*, Bucket: str, Prefix: str) -> list[dict[str, list[dict[str, object]]]]:
        group = Prefix.split("/")[0]
        keys = {
            "admissions": [Prefix + "anchor.json", Prefix + "decision.json"],
            "manifests": [Prefix],
            "staging": [Prefix + "upload"],
            "claim": [Prefix + f"{pos:03d}/001/01/000000001" for pos in (1, 2)],
            "attempts": [
                Prefix + _key(pos).encode() + "/trial." + suffix + ".json"
                for pos in (1, 2)
                for suffix in ("request", "result")
            ],
            "authorized": [Prefix + _key(pos).encode() + "/authorized.xml" for pos in (1, 2)],
            "signed": [Prefix + _key(pos).encode() + "/signed.xml" for pos in (1, 2)],
            "delivered": [Prefix + row_document_id(BATCH, pos) + "/base.pdf" for pos in (1, 2)],
        }
        return [
            {
                "Versions": [
                    {"Key": key, "LastModified": _instant(3), "VersionId": "fixture"}
                    for key in keys.get(group, [])
                ]
            }
        ]

    paginator.paginate.side_effect = versions

    def read(key: str, *, version_id: str) -> Mock:
        access = key.split("/")[3]
        pos = int(AccessKey.decode(access).establishment)
        return Mock(
            content=dumps(
                {
                    "accessKey": access,
                    "documentId": row_document_id(BATCH, pos),
                    "createdAt": _instant(2 + pos).isoformat(),
                }
            ).encode()
        )

    dev.objects.get.side_effect = read


def _capture(path: Path) -> None:
    path.write_text(
        "\n".join(
            dumps(
                {
                    "run": RUN,
                    "second": second,
                    "samples": {op: [1, 1, 1, 1, 1, 1] for op in OPERATIONS},
                }
            )
            for second in SECONDS
        )
    )


def test_load_telemetry_builds_metrics_from_window_sources(tmp_path: Path) -> None:
    path = tmp_path / "readings"
    dev, pages = _sources()
    source = LoadTelemetry(dev, BATCH, SECONDS, 2)
    _capture(path)
    metrics = source.build(path)
    assert metrics.sts_seconds == [2, 0, 1]
    assert metrics.ssm_seconds == [1, 2, 0]
    assert metrics.registered_bulk == [0, 1, 1] and metrics.origin_puts == 16
    assert metrics.importer_offsets == [0, 5000]
    bounded = replace(metrics, sts_seconds=[600, 0, 0], ssm_seconds=[40, 0, 0])
    timings = [100.0] * 20
    assert bounded.measure(2, timings)["stsPeak"] == 600
    with pytest.raises(AssertionError):
        replace(bounded, sts_seconds=[601, 0, 0]).measure(2, timings)
    with pytest.raises(AssertionError):
        replace(bounded, ssm_seconds=[41, 0, 0]).measure(2, timings)
    with pytest.raises(AssertionError):
        replace(metrics, soap_seconds={op: [[0, 0, 0, 0, 0, 1]] * 3 for op in OPERATIONS}).measure(
            2, timings
        )
    pages["lookup_events"].paginate.return_value = iter_denied()
    assert source.build(path).sts_seconds == []
    with pytest.raises(AssertionError, match="Signer sources"):
        source.build(path).measure(2, timings)
    pages["describe_alarm_history"].paginate.return_value = [
        {
            "AlarmHistoryItems": [
                {
                    "Timestamp": _instant(3),
                    "HistoryData": dumps({"newState": {"stateValue": "ALARM"}}),
                }
            ]
        }
    ]
    with pytest.raises(ValueError, match="DLQ"):
        source.build(path)
    pages["filter_log_events"].paginate.return_value = []
    with pytest.raises(ValueError):
        source.build(path)
    path.write_text(path.read_text().splitlines()[0])
    with pytest.raises(AssertionError):
        source.build(path)


def test_load_telemetry_waits_for_cloudtrail_settlement(tmp_path: Path) -> None:
    path = tmp_path / "readings"
    _capture(path)
    dev, _ = _sources()
    end = _instant(SECONDS.stop)
    early = LoadTelemetry(dev, BATCH, SECONDS, 2, now=lambda: end + timedelta(minutes=14))
    with pytest.raises(ValueError, match="CloudTrail window not settled"):
        early.build(path)
    settled = replace(early, now=lambda: end + timedelta(minutes=15))
    assert settled.build(path).sts_seconds == [2, 0, 1]


def test_limiter_sample_sums_every_environment_shard() -> None:
    dev, _ = _sources()
    dev.store = MemoryStateStore()
    partition = f"SOAP_LIMIT#{SCOPE.environment}#{RECEIVE_OPERATION}"
    dev.store.transact(
        tuple(
            StatePut(
                StateItem(StateKey(partition, f"SHARD#{shard}#2"), {CALLS: calls, BULK_CALLS: bulk})
            )
            for shard, calls, bulk in ((0, 3, 1), (1, 4, 2))
        )
    )
    sample = _snapshot(dev, RECEIVE_OPERATION, 2, replace(CERTIFICATION_LIMITS, shards=2))
    assert (sample[3], sample[5]) == (7, 3)


def iter_denied() -> Mock:
    denied = MagicMock()
    denied.__iter__.side_effect = ClientError({"Error": {"Code": "AccessDenied"}}, "LookupEvents")
    return denied


def test_load_rejects_stalled_cashier_window_wrong_series_or_extra_reception(
    tmp_path: Path,
) -> None:
    dev, _ = _sources()
    path = tmp_path / "readings"
    _capture(path)
    metrics = LoadTelemetry(dev, BATCH, SECONDS, 2).build(path)
    require_overlap(metrics, SECONDS, _instant(2), _instant(4))
    with pytest.raises(ValueError, match="bulk"):
        require_overlap(
            replace(metrics, soap_seconds={op: [[0] * 6] * 3 for op in OPERATIONS}),
            SECONDS,
            _instant(2),
            _instant(4),
        )
    config = LoadRun(RUN, ("001", "002"), 1, "01/01/1970")
    validate_series(dev, _key(1).encode(), config, 1)
    with pytest.raises(ValueError, match="series"):
        validate_series(dev, _key(2).encode(), config, 1)
    with pytest.raises(ValueError, match="receptions"):
        reconcile_calls(Counter(["expected", "extra"]), ["expected"])
