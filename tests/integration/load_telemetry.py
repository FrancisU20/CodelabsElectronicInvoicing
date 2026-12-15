from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps, loads
from math import ceil
from pathlib import Path

from botocore.exceptions import ClientError

from invoicing.application.admission.admission_records import batch_header_key
from invoicing.application.admission.batch_uploads import _owner
from invoicing.application.admission.manifest_admission import manifest_destination
from invoicing.domain.batch_row import row_document_id
from tests.integration.dev_batch import DevBatch, settings
from tests.integration.load_metrics import LoadMetrics
from tests.integration.load_sampling import OPERATIONS

PUT_PRICE_PER_THOUSAND = 0.005
CLOUDTRAIL_SETTLE = timedelta(minutes=15)


@dataclass(frozen=True)
class LoadTelemetry:
    dev: DevBatch
    batch: str
    seconds: range
    size: int
    now: Callable[[], datetime] = lambda: datetime.now(UTC)

    def _inside(self, stamp: datetime) -> bool:
        return int(stamp.timestamp()) in self.seconds

    @property
    def window(self) -> dict[str, datetime]:
        return {
            "StartTime": datetime.fromtimestamp(self.seconds.start, UTC),
            "EndTime": datetime.fromtimestamp(self.seconds.stop, UTC),
        }

    def _logs(self) -> tuple[int, int, list[int]]:
        pages = (
            self.dev.session.client("logs")
            .get_paginator("filter_log_events")
            .paginate(
                logGroupName="/aws/lambda/invoicing-dev-batch-importer",
                startTime=self.seconds.start * 1000,
                endTime=self.seconds.stop * 1000,
            )
        )
        messages = [
            event["message"]
            for page in pages
            for event in page["events"]
            if self._inside(datetime.fromtimestamp(event["timestamp"] / 1000, UTC))
        ]
        records = [loads(line) for line in messages if line.strip().startswith("{")]
        events = [
            record["message"] if isinstance(record.get("message"), dict) else record
            for record in records
        ]
        events = [
            event
            for event in events
            if event.get("runHash") == sha256(self.dev.run.encode()).hexdigest()[:12]
        ]
        (cut,) = tuple(event["checkpointCut"] for event in events if "checkpointCut" in event)
        starts = sum("Init Duration:" in line or "initDurationMs" in line for line in messages)
        offsets = [event["manifestOffset"] for event in events if "manifestOffset" in event]
        return starts, cut, offsets

    def _trail(self, source: str) -> list[int]:
        signer = self.dev.session.client("lambda").get_function_configuration(
            FunctionName="invoicing-dev-signer"
        )
        role = {
            "sts.amazonaws.com": signer["Role"],
            "ssm.amazonaws.com": signer["Environment"]["Variables"]["CERTIFICATE_ROLE"],
        }[source]
        trail = self.dev.session.client("cloudtrail")
        events = trail.get_paginator("lookup_events").paginate(
            **self.window,
            LookupAttributes=[{"AttributeKey": "EventSource", "AttributeValue": source}],
        )

        def owned(raw: str) -> bool:
            identity = loads(raw)["userIdentity"]
            return bool(
                identity.get("sessionContext", {}).get("sessionIssuer", {}).get("arn") == role
            )

        try:
            calls = Counter(
                int(event["EventTime"].timestamp())
                for page in events
                for event in page["Events"]
                if self._inside(event["EventTime"]) and owned(event["CloudTrailEvent"])
            )
        except ClientError as error:
            if error.response["Error"]["Code"] not in {"AccessDenied", "AccessDeniedException"}:
                raise
            print(f"{source} unavailable")
            return []
        if not calls:
            print(f"{source} no attributable events")
            return []
        return [calls[second] for second in self.seconds]

    def _history(self, name: str, dead: bool) -> None:
        watch = self.dev.session.client("cloudwatch")
        pages = watch.get_paginator("describe_alarm_history").paginate(
            AlarmName=name,
            HistoryItemType="StateUpdate",
            StartDate=self.window["StartTime"],
            EndDate=self.window["EndTime"],
        )
        states = [
            loads(event["HistoryData"])["newState"]["stateValue"]
            for page in pages
            for event in page.get("AlarmHistoryItems", [])
            if self._inside(event["Timestamp"])
        ]
        if dead and "ALARM" in states:
            raise ValueError("DLQ entered ALARM")
        print(sha256(name.encode()).hexdigest()[:12], states)

    def _alarms(self) -> None:
        watch = self.dev.session.client("cloudwatch")
        pages = watch.get_paginator("describe_alarms").paginate(AlarmNamePrefix="invoicing-dev-")
        alarms = [alarm for page in pages for alarm in page["MetricAlarms"]]
        monitored = [
            (
                alarm["AlarmName"],
                "dlq" in dumps(alarm.get("Dimensions", [])).lower()
                or "dlq" in alarm["AlarmName"].lower(),
            )
            for alarm in alarms
        ]
        assert any(dead for _, dead in monitored)
        tuple(map(lambda pair: self._history(*pair), monitored))

        def report(index: int) -> None:
            alarm = alarms[index]
            if alarm.get("MetricName") not in {
                "BucketSizeBytes",
                "ApproximateAgeOfOldestMessage",
                "ApproximateNumberOfMessagesVisible",
            }:
                return
            period = max(alarm["Period"], ceil(len(self.seconds) / 86400) * 60)
            values = watch.get_metric_statistics(
                **self.window,
                Namespace=alarm["Namespace"],
                MetricName=alarm["MetricName"],
                Dimensions=alarm["Dimensions"],
                Period=period,
                Statistics=["Maximum"],
            )
            peaks = [
                point["Maximum"]
                for point in values["Datapoints"]
                if self._inside(point["Timestamp"])
            ]
            print(
                sha256(alarm["AlarmName"].encode()).hexdigest()[:12],
                max(peaks, default=None),
                alarm["Threshold"],
            )

        tuple(map(report, range(len(alarms))))

    def _versions(self, bucket: str, prefix: str) -> list[tuple[str, str]]:
        pages = (
            self.dev.session.client("s3")
            .get_paginator("list_object_versions")
            .paginate(Bucket=bucket, Prefix=prefix)
        )
        return [
            (entry["Key"], entry["VersionId"])
            for page in pages
            for entry in page.get("Versions", [])
            if self._inside(entry["LastModified"])
        ]

    def _storage(self) -> tuple[int, int, bool, list[int]]:
        scope = self.dev.scope
        buckets = settings(self.dev.session, "api")
        journal = buckets["JOURNAL_BUCKET"]
        fiscal = buckets["FISCAL_BUCKET"]
        target = f"{scope.environment}/{scope.issuer_id}/"
        manifest = manifest_destination(scope.target, self.batch)
        ((name, version),) = self._versions(journal, manifest)
        head = self.dev.session.client("s3").head_object(
            Bucket=journal, Key=name, VersionId=version
        )
        retained = (
            head.get("ObjectLockMode") == "GOVERNANCE"
            and head["ObjectLockRetainUntilDate"] > self.window["EndTime"]
        )
        versions = [
            entry
            for channel in ("signed", "authorized", "attempts", "delivered")
            for entry in self._versions(fiscal, f"{channel}/{target}")
        ]
        deliveries = self._versions(fiscal, f"deliveries/{scope.environment}/")
        claims = self._versions(fiscal, f"claim/{scope.environment}/{scope.issuer_ruc}/")
        header = self.dev.store.get_strong(batch_header_key(self.batch))
        assert header
        prefix = f"admissions/{target}{header.attributes['admissionKey']}/"
        admissions = self._versions(journal, prefix)
        assert sorted(entry[0] for entry in admissions) == [
            prefix + "anchor.json",
            prefix + "decision.json",
        ]
        staging = self._versions(buckets["STAGING_BUCKET"], f"staging/{_owner(scope)}/")
        events = self._versions(journal, "email-events/")
        return self._budget(versions, deliveries, claims, (admissions, staging, events, retained))

    def _budget(
        self,
        versions: list[tuple[str, str]],
        deliveries: list[tuple[str, str]],
        claims: list[tuple[str, str]],
        metadata: tuple[list[tuple[str, str]], list[tuple[str, str]], list[tuple[str, str]], bool],
    ) -> tuple[int, int, bool, list[int]]:
        admissions, staging, events, retained = metadata
        positions = {row_document_id(self.batch, position) for position in range(1, self.size + 1)}
        registrations: Counter[int] = Counter()
        accesses: set[str] = set()

        def request(key: str, version: str) -> None:
            stored = self.dev.objects.get(key, version_id=version)
            if not stored:
                raise ValueError("Missing request version")
            record = loads(stored.content)
            if record["documentId"] in positions:
                timestamp = datetime.fromisoformat(record["createdAt"])
                if not self._inside(timestamp):
                    raise ValueError("Incomplete attempt window")
                registrations[int(timestamp.timestamp())] += 1
                accesses.add(record["accessKey"])

        tuple(
            map(
                lambda entry: request(*entry),
                filter(lambda entry: entry[0].endswith(".request.json"), versions),
            )
        )
        if len(accesses) != self.size or len(staging) != 1 or len(admissions) < 2:
            raise ValueError("Incomplete origin evidence")
        return (
            self._origin(positions, accesses, (versions, deliveries, claims, events)),
            self._pins(
                [entry for entry in versions if entry[0].split("/")[3] in positions],
                [entry for entry in deliveries if entry[0].split("/")[2] in positions],
            ),
            retained,
            [registrations[second] for second in self.seconds],
        )

    def _pins(self, versions: list[tuple[str, str]], deliveries: list[tuple[str, str]]) -> int:
        return int(any(key.endswith(".template.json") for key, _ in versions)) + int(
            any(key.endswith("email-template.json") for key, _ in deliveries)
        )

    def _origin(
        self, positions: set[str], accesses: set[str], groups: tuple[list[tuple[str, str]], ...]
    ) -> int:
        versions, deliveries, claims, events = groups
        owners = positions | accesses
        artifacts = sum(key.split("/")[3] in owners for key, _ in versions)
        notices = [key for key, _ in deliveries if key.split("/")[2] in positions]
        attempts = {
            key.split("/")[-1].split(".")[0] for key in notices if key.endswith(".attempt.json")
        }

        def matches(key: str, version: str) -> bool:
            stored = self.dev.objects.get(key, version_id=version)
            return bool(stored and loads(stored.content)["deliveryAttemptId"] in attempts)

        numbers = {
            f"{access[24:27]}/{access[27:30]}/{access[8:10]}/{access[30:39]}" for access in accesses
        }
        adjudicated = sum("/".join(key.split("/")[-4:]) in numbers for key, _ in claims)
        assert adjudicated == self.size
        return (
            4
            + artifacts
            + len(notices)
            + adjudicated
            + sum(matches(key, version) for key, version in events)
        )

    def build(self, samples: Path) -> LoadMetrics:
        if self.now() < self.window["EndTime"] + CLOUDTRAIL_SETTLE:
            raise ValueError("CloudTrail window not settled")
        readings = [loads(line) for line in samples.read_text().splitlines()]
        assert [entry["second"] for entry in readings] == list(self.seconds)
        assert all(entry["run"] == self.dev.run for entry in readings)
        series = {
            operation: [entry["samples"][operation] for entry in readings]
            for operation in OPERATIONS
        }
        starts, cut, offsets = self._logs()
        self._alarms()
        puts, pins, retained, registrations = self._storage()
        return LoadMetrics(
            self.dev.run,
            starts,
            cut,
            self._trail("sts.amazonaws.com"),
            self._trail("ssm.amazonaws.com"),
            series,
            offsets,
            registrations,
            pins,
            puts,
            retained,
            PUT_PRICE_PER_THOUSAND,
        )
