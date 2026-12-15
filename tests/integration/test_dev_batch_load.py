from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps, loads
from os import environ
from pathlib import Path
from sched import scheduler
from time import perf_counter
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
import pytest

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.batch_envelope import MANIFEST_MAX_ROWS
from invoicing.application.batch_counters import (
    COUNTER,
    ROW_STATE,
    SHARDS,
    counts,
    counts_are_final,
)
from invoicing.application.dispatch.dispatch_settings import RECEIVE_OPERATION
from invoicing.composition.import_halt import restart_run
from invoicing.domain.access_key import AccessKey
from invoicing.domain.batch_row import row_document_id
from invoicing.domain.states.fiscal_status import FiscalStatus
from invoicing.domain.ulid import encode_ulid
from invoicing.ports.state.state_key import StateKey
from invoicing.ports.state.state_range import StateRange
from simulators.dynamo_store import DynamoStore
from simulators.sri.service import RECEPTION
from tests.integration.batch_load import LoadRun, manifest
from tests.integration.batch_traffic import invoice, receipt, reference, submit, throughput
from tests.integration.dev_batch import DevBatch, settings
from tests.integration.load_metrics import LoadMetrics
from tests.integration.load_readiness import (
    PREFIX,
    require_alarms_ok,
    require_drain,
    require_recovery,
)
from tests.integration.load_sampling import sample
from tests.integration.load_telemetry import LoadTelemetry
from tests.integration.test_dev_pilot import _client, _dev_pilot_url

SIZE = MANIFEST_MAX_ROWS
CASHIER_SAMPLES = 20


def _upload(dev: DevBatch, client: httpx.Client, config: LoadRun) -> tuple[str, str]:
    content = manifest(config, SIZE)
    credential = environ["INVOICING_DEV_SECOND_CLIENT_TOKEN"]
    ticket = client.post(
        f"/v1/issuers/{dev.scope.issuer_id}/batch-uploads",
        headers={"Authorization": f"Bearer {credential}"},
    )
    assert ticket.status_code == 200
    upload = ticket.json()
    url = urlsplit(upload["url"])
    bucket = settings(dev.session, "api")["STAGING_BUCKET"]
    if url.scheme != "https" or url.hostname not in {
        f"{bucket}.s3.amazonaws.com",
        f"{bucket}.s3.us-east-1.amazonaws.com",
    }:
        raise ValueError("Unexpected upload destination")
    try:
        uploaded = httpx.put(
            upload["url"],
            headers={"If-None-Match": "*"},
            content=content,
            timeout=120,
            trust_env=False,
        )
    except httpx.HTTPError:
        raise ValueError("Staging failed") from None
    assert uploaded.status_code == 200
    return str(upload["uploadId"]), uploaded.headers["x-amz-version-id"]


def _submit(dev: DevBatch, config: LoadRun) -> None:
    if len(set(config.series)) != 4 or len(config.series) != 4 or config.first != 1:
        raise ValueError("Expected four fresh series starting at one")
    require_alarms_ok(dev.session, PREFIX)
    require_recovery(dev, environ["INVOICING_DEV_BATCH_PREVIOUS_RUN"])
    if restart_run(settings(dev.session, "batch-importer"), dev.scope.environment) != dev.run:
        raise ValueError("Expected the isolated halfway test configuration")
    if environ["INVOICING_DEV_BATCH_CONTROL"] in config.series:
        raise ValueError("Reserve an independent cashier series")
    with _client(_dev_pilot_url()) as client:
        upload, version = _upload(dev, client, config)
        submit(
            dev,
            client,
            "batches",
            {
                "batchExternalId": dev.run,
                "documentType": "01",
                "uploadId": upload,
                "versionId": version,
            },
        )


def _cashier(dev: DevBatch, config: LoadRun, output: Path) -> None:
    batch = reference(dev, dev.run, batch=True)
    control = environ["INVOICING_DEV_BATCH_CONTROL"]
    assert control not in config.series

    def busy() -> None:
        header = dev.store.get_strong(batch_header_key(batch))
        assert header and "closedAt" not in header.attributes
        assert 0 < counts(dev.store, batch).get(FiscalStatus.AUTHORIZED, 0) < SIZE

    with _client(_dev_pilot_url()) as client, output.open("x") as stream:

        def measure(index: int) -> float:
            payload = invoice(dev.run, dev.started, control, config.first + index)
            start = perf_counter()
            submit(dev, client, "invoices", payload)
            return 1000 * (perf_counter() - start)

        timeline = scheduler()
        timings: list[float] = []

        def capture(index: int) -> None:
            busy()
            timings.append(measure(index))

        start = datetime.now(UTC)
        interval = int(environ["INVOICING_DEV_BATCH_CASHIER_INTERVAL"])
        assert interval >= 1
        tuple(
            timeline.enter(index * interval, 1, capture, (index,))
            for index in range(CASHIER_SAMPLES)
        )
        timeline.run()
        stop = datetime.now(UTC)
        busy()
        stream.write(
            dumps(
                {
                    "run": dev.run,
                    "cashierMs": timings,
                    "start": start.isoformat(),
                    "stop": stop.isoformat(),
                }
            )
        )


def _receptions(dev: DevBatch, config: LoadRun, seconds: range) -> Counter[str]:
    function = dev.session.client("lambda").get_function_configuration(
        FunctionName="invoicing-dev-sri-simulator"
    )
    table = function["Environment"]["Variables"]["SIMULATOR_TABLE"]
    simulator = DynamoStore(dev.session.client("dynamodb"), table)
    calls = simulator.records(f"ISSUER#{dev.scope.issuer_ruc}", "CALL#")
    lower = "CALL#" + encode_ulid(datetime.fromtimestamp(seconds.start, UTC), 0)
    upper = "CALL#" + encode_ulid(datetime.fromtimestamp(seconds.stop, UTC), 0)
    return Counter(
        sha256(call.attributes["accessKey"].encode()).hexdigest()
        for call in calls
        if call.attributes["operation"] == RECEPTION
        and lower <= call.sort_key < upper
        and AccessKey.decode(call.attributes["accessKey"]).establishment in config.series
    )


def _row(
    dev: DevBatch, batch: str, position: int, config: LoadRun
) -> tuple[datetime, datetime, str]:
    key = StateKey(batch_header_key(batch).partition_key, f"ITEM#{position:05d}")
    row = dev.store.get_strong(key)
    identifier = row_document_id(batch, position)
    if (
        not row
        or row.attributes.get("documentId") != identifier
        or row.attributes.get("externalId") != f"{dev.run}-{position - 1}"
        or row.attributes.get(ROW_STATE) != FiscalStatus.AUTHORIZED
    ):
        raise ValueError(f"Missing authorized row link at position {position}")
    return receipt(dev, identifier, (config, position))


def _verify_rows(dev: DevBatch, config: LoadRun, seconds: range) -> None:
    batch = reference(dev, dev.run, batch=True)
    header = dev.store.get_strong(batch_header_key(batch))
    assert header and "closedAt" in header.attributes
    assert header.attributes["importedThrough"] == header.attributes["rowCount"] == SIZE
    totals = counts(dev.store, batch)
    assert counts_are_final(totals, SIZE, SIZE) and totals[FiscalStatus.AUTHORIZED] == SIZE
    partition = batch_header_key(batch).partition_key
    page = dev.store.query_strong(StateRange(partition, COUNTER, COUNTER + "~"), limit=500)
    assert page.next_sort_key is None
    shards = {record.key.sort_key.split("#")[1] for record in page.items}
    assert len(shards) == SHARDS
    print(f"observedCounterPartitions={len(shards)}")
    with ThreadPoolExecutor(max_workers=4) as pool:
        receipts = list(
            pool.map(lambda position: _row(dev, batch, position, config), range(1, SIZE + 1))
        )
    calls = _receptions(dev, config, seconds)
    reconcile_calls(calls, [digest for _, _, digest in receipts])
    assert len({digest for _, _, digest in receipts}) == SIZE
    assert all(calls[digest] == 1 and sent <= end for sent, end, digest in receipts)

    def rate(index: int) -> float:
        series = receipts[index :: len(config.series)]
        return throughput(
            min(sent for sent, _, _ in series), max(end for _, end, _ in series), len(series)
        )

    print(
        dumps(
            {
                "counts": totals,
                "receipts": SIZE,
                "seriesPerSecond": list(map(rate, range(len(config.series)))),
            }
        )
    )


def reconcile_calls(calls: Counter[str], expected: list[str]) -> None:
    if calls != Counter(expected):
        raise ValueError("Unexpected simulator receptions")


def require_overlap(metrics: LoadMetrics, seconds: range, start: datetime, stop: datetime) -> None:
    if not seconds.start <= start.timestamp() < stop.timestamp() < seconds.stop:
        raise ValueError("Cashier outside observation window")
    traffic = metrics.soap_seconds[RECEIVE_OPERATION]
    if not any(
        traffic[second - seconds.start][5]
        for second in range(int(start.timestamp()) + 1, int(stop.timestamp()))
    ):
        raise ValueError("No concurrent bulk traffic")


def _verify_metrics(dev: DevBatch, output: Path, source: Path, duration: int) -> range:
    samples = loads(output.read_text())
    with source.open() as stream:
        first = int(loads(stream.readline())["second"])
    seconds = range(first, first + duration)
    metrics = LoadTelemetry(dev, reference(dev, dev.run, batch=True), seconds, SIZE).build(source)
    assert metrics.run == samples["run"] == dev.run
    assert len(samples["cashierMs"]) == CASHIER_SAMPLES
    measured = metrics.measure(SIZE, samples["cashierMs"])
    require_overlap(
        metrics,
        seconds,
        datetime.fromisoformat(samples["start"]),
        datetime.fromisoformat(samples["stop"]),
    )
    print(
        dumps(
            {
                "measurements": measured,
                "cashierStart": samples["start"],
                "cashierStop": samples["stop"],
                "seconds": duration,
                "first": first,
            }
        )
    )
    return seconds


@pytest.mark.integration
@pytest.mark.arch("§3 §7.1 §7.2 §8 §13 §17 P-15")
def test_dev_load_with_concurrent_cashier_and_halfway_restart() -> None:
    dev = DevBatch.open("P15")
    series = tuple(environ["INVOICING_DEV_BATCH_SERIES"].split(","))
    first = int(environ["INVOICING_DEV_BATCH_FIRST"])
    config = LoadRun(
        dev.run,
        series,
        first,
        dev.started.astimezone(ZoneInfo("America/Guayaquil")).strftime("%d/%m/%Y"),
    )
    output = Path(environ["INVOICING_DEV_BATCH_TIMINGS"])
    phase = environ["INVOICING_DEV_BATCH_PHASE"]
    if phase == "submit":
        return _submit(dev, config)
    if phase == "cashier":
        return _cashier(dev, config, output)
    source = Path(environ["INVOICING_DEV_BATCH_SAMPLES"])
    duration = int(environ["INVOICING_DEV_BATCH_DURATION"])
    if phase == "sample":
        return sample(dev, source, duration)
    assert phase == "verify"
    seconds = _verify_metrics(dev, output, source, duration)
    _verify_rows(dev, config, seconds)
    require_drain(dev.session)
