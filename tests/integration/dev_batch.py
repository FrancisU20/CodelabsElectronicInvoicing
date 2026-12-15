from dataclasses import dataclass
from datetime import UTC, datetime
from os import environ
from re import fullmatch

import pytest
from boto3 import Session

from invoicing.adapters.dynamodb.dynamo_state_store import DynamoStateStore
from invoicing.adapters.s3.evidence_buckets import EvidenceBuckets
from invoicing.adapters.s3.s3_object_store import S3ObjectStore
from invoicing.application.admission.admission_scope import AdmissionScope
from invoicing.application.admission.admission_target import AdmissionTarget
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from tests.integration.aws_acceptance import dev_session
from tests.integration.test_dev_pilot import SECOND_ISSUER, _require_dev_simulators


def settings(session: Session, component: str) -> dict[str, str]:
    configuration = session.client("lambda").get_function_configuration(
        FunctionName=f"invoicing-dev-{component}"
    )
    variables = configuration["Environment"]["Variables"]
    if (
        variables["DEPLOYMENT_ENVIRONMENT"] != "dev"
        or variables["FISCAL_ENVIRONMENT"] != FiscalEnvironment.CERTIFICATION
    ):
        raise ValueError("Expected dev certification")
    return variables


@dataclass(frozen=True)
class DevBatch:
    session: Session
    store: DynamoStateStore
    objects: S3ObjectStore
    scope: AdmissionScope
    run: str
    started: datetime

    @classmethod
    def open(cls, scenario: str) -> "DevBatch":
        if environ.get("INVOICING_DEV_BATCH_SCENARIO") != scenario:
            pytest.skip("Select a specific dev batch scenario")
        run = environ["INVOICING_DEV_BATCH_RUN"]
        started = datetime.fromisoformat(environ["INVOICING_DEV_BATCH_START"])
        if (
            not fullmatch("[a-f0-9]{16}", run)
            or not started.utcoffset() == UTC.utcoffset(None)
            or started > datetime.now(UTC)
        ):
            raise ValueError("Expected a synthetic run and a UTC start")
        session = dev_session()
        _require_dev_simulators(session)
        if (
            settings(session, "issue-bulk")["SRI_SIMULATOR_URL"]
            != settings(session, "issue-interactive")["SRI_SIMULATOR_URL"]
        ):
            raise ValueError("Bulk must use the dev simulator")
        variables = settings(session, "api")
        buckets = EvidenceBuckets(
            variables["JOURNAL_BUCKET"], variables["FISCAL_BUCKET"], variables["STAGING_BUCKET"]
        )
        store = DynamoStateStore(session.client("dynamodb"), variables["STATE_TABLE"])
        target = AdmissionTarget(SECOND_ISSUER, FiscalEnvironment.CERTIFICATION)
        profile = load_issuer_profile(store, target)
        if (
            profile is None
            or type(generation := profile.attributes.get("activationGeneration")) is not int
        ):
            raise ValueError("Expected a synthetic issuer profile")
        scope = AdmissionScope(
            SECOND_ISSUER,
            environ["INVOICING_DEV_BATCH_CLIENT"],
            target.environment,
            generation,
            read_invoice_issuer(profile).ruc,
        )
        return cls(
            session, store, S3ObjectStore(session.client("s3"), buckets), scope, run, started
        )
