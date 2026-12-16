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
from invoicing.application.security.client_access import ClientAccess
from invoicing.application.signing.issuer_profile import load_issuer_profile, read_invoice_issuer
from invoicing.composition.system_clock import SystemClock
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.state_store import StateStore
from simulators.sri.access_key import SYNTHETIC_RUC_PREFIX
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
        preflight(session, store, scope)
        return cls(
            session, store, S3ObjectStore(session.client("s3"), buckets), scope, run, started
        )


def simulate_batch_role(session: Session, component: str, run: str) -> None:
    config = session.client("lambda").get_function_configuration(
        FunctionName=f"invoicing-dev-{component}"
    )
    table = config["Environment"]["Variables"]["STATE_TABLE"]
    resource = session.client("dynamodb").describe_table(TableName=table)["Table"]["TableArn"]
    leading: dict[str, object] = {
        "ContextKeyName": "dynamodb:LeadingKeys",
        "ContextKeyType": "stringList",
        "ContextKeyValues": [f"BATCH#{run}"],
    }
    enclosing: dict[str, object] = {
        "ContextKeyName": "dynamodb:EnclosingOperation",
        "ContextKeyType": "string",
        "ContextKeyValues": ["TransactWriteItems"],
    }
    iam = session.client("iam")

    def check(context: list[dict[str, object]], expected: str) -> None:
        evaluation = iam.simulate_principal_policy(
            PolicySourceArn=config["Role"],
            ActionNames=["dynamodb:PutItem"],
            ResourceArns=[resource],
            ContextEntries=context,
        )
        (decision,) = evaluation["EvaluationResults"]
        if decision["EvalDecision"] != expected:
            raise ValueError(f"Unexpected batch policy for {component}, expected {expected}")

    check([leading, enclosing], "allowed")
    check([leading], "implicitDeny")


def preflight(session: Session, store: StateStore, scope: AdmissionScope) -> None:
    if (
        scope.issuer_id != SECOND_ISSUER
        or scope.environment != FiscalEnvironment.CERTIFICATION
        or not scope.issuer_ruc.startswith(SYNTHETIC_RUC_PREFIX)
    ):
        raise ValueError("Expected synthetic certification issuer")
    access = ClientAccess(store, SystemClock())
    access.profile(scope.client_id, fresh=True)
    if not access.permits(scope.client_id, scope.target, fresh=True):
        raise ValueError("Unbound batch client")
    _require_dev_simulators(session)
    reference = settings(session, "issue-interactive")["SRI_SIMULATOR_URL"]
    if not reference or any(
        settings(session, worker)["SRI_SIMULATOR_URL"] != reference
        for worker in ("issue-bulk", "authorization-poller")
    ):
        raise ValueError("Expected the same simulator for all dispatchers")
