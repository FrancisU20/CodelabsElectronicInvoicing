from collections.abc import Mapping
from os import environ

from boto3.session import Session
from botocore.config import Config

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.composition.metrics import Metrics
from invoicing.composition.no_faults import NoFaults
from invoicing.composition.system_clock import SystemClock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment

SIDE_EFFECT_CONFIG = Config(retries={"total_max_attempts": 1})
S3_CONFIG = Config(signature_version="s3v4")


class Runtime:
    def __init__(self, settings: Mapping[str, str] = environ) -> None:
        self.settings = settings
        self.session = Session(region_name=settings["AWS_REGION"])
        self.environment = FiscalEnvironment(settings["FISCAL_ENVIRONMENT"])
        self.dev = settings["DEPLOYMENT_ENVIRONMENT"] == "dev"
        self.clock = SystemClock()
        self.observer = Metrics(settings["DEPLOYMENT_ENVIRONMENT"])
        self.store = DynamoStateStore(
            self.session.client("dynamodb"),
            settings["STATE_TABLE"],
            metric=self.observer.increment,
            deferred_feed=self.dev and settings.get("DEFERRED_FEED") == "enabled",
        )
        self.faults = NoFaults()

    def objects(self, factory: type[S3ObjectStore] = S3ObjectStore) -> S3ObjectStore:
        return factory(
            self.session.client("s3", config=S3_CONFIG),
            EvidenceBuckets(
                self.settings["JOURNAL_BUCKET"],
                self.settings["FISCAL_BUCKET"],
                self.settings.get("STAGING_BUCKET"),
            ),
        )

    def secret(self, name: str) -> bytes:
        parameter = self.session.client("ssm").get_parameter(
            Name=self.settings[name], WithDecryption=True
        )["Parameter"]
        if parameter.get("Type") != "SecureString" or not parameter.get("Value"):
            raise ValueError("Expected a configured SecureString")
        return parameter["Value"].encode()
