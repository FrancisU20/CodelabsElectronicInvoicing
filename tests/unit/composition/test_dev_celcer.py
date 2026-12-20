from hashlib import sha256
from json import dumps
from unittest.mock import Mock, patch

import pytest

from invoicing.composition import reconcile
from invoicing.composition.dev_celcer import BULK_RECOVERY_GROUPS, DEV_CELCER, PREFIX, TABLE
from invoicing.composition.reconcile_group import FANOUT_SETTING, ReconcileGroup
from invoicing.composition.runtime import Runtime
from invoicing.composition.soap import _destination
from invoicing.ports.services.fiscal_environment import FiscalEnvironment
from invoicing.ports.state.bulk_recovery_groups import GROUP_COUNT

pytestmark = pytest.mark.arch("§1.1 §9")


def _settings(component: str = "issue-interactive") -> dict[str, str]:
    account = "1" * 12
    region = "us-east-1"
    signer = f"arn:aws:lambda:{region}:{account}:function:{PREFIX}signer"
    return {
        **(
            {"SIGNER_ARN": signer}
            if component in {"issue-interactive", "issue-bulk", "custody"}
            else {}
        ),
        "DEPLOYMENT_ENVIRONMENT": DEV_CELCER,
        "FISCAL_ENVIRONMENT": FiscalEnvironment.CERTIFICATION,
        "AWS_REGION": region,
        "DEPLOYMENT_ACCOUNT": account,
        "AWS_LAMBDA_FUNCTION_NAME": PREFIX + component,
        "STATE_TABLE": TABLE,
        "JOURNAL_BUCKET": f"{PREFIX}journal-{account}-{region}",
        "FISCAL_BUCKET": f"{PREFIX}fiscal-{account}-{region}",
    }


@pytest.mark.parametrize("component", ["issue-interactive", "issue-bulk", "authorization-poller"])
def test_dev_receipt_and_authorization_use_only_celcer(component: str) -> None:
    with patch("invoicing.composition.runtime.Session") as session:
        runtime = Runtime(_settings(component))
        assert _destination(runtime) == ("https://celcer.sri.gob.ec", None)
    session.return_value.get_credentials.assert_not_called()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("DEPLOYMENT_ENVIRONMENT", "production"),
        ("FISCAL_ENVIRONMENT", "PRODUCTION"),
        ("AWS_LAMBDA_FUNCTION_NAME", "invoicing-dev-issue-interactive"),
        ("STATE_TABLE", "invoicing-dev"),
        ("FISCAL_BUCKET", "old"),
        ("BULK_QUEUE", "historical"),
        ("SIGNER_ARN", "foreign"),
        ("SRI_SIMULATOR_URL", "unexpected"),
    ],
)
def test_celcer_rejects_crossed_resources_before_io(name: str, value: str) -> None:
    with (
        patch("invoicing.composition.runtime.Session") as session,
        pytest.raises(ValueError, match="Celcer"),
    ):
        Runtime(_settings() | {name: value})
    session.assert_not_called()


@pytest.mark.parametrize("deployment", ["certification", "production"])
def test_historical_resources_cannot_be_redirected_to_external_sri(deployment: str) -> None:
    settings = _settings() | {
        "DEPLOYMENT_ENVIRONMENT": deployment,
        "AWS_LAMBDA_FUNCTION_NAME": "invoicing-dev-issue-interactive",
        "STATE_TABLE": "invoicing-dev",
        "FISCAL_ENVIRONMENT": deployment.upper(),
    }
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
        with pytest.raises(ValueError, match="Invalid fiscal dispatcher"):
            _destination(runtime)


@pytest.mark.parametrize("stream", [True, False])
def test_celcer_rejects_old_events_before_processing(stream: bool) -> None:
    component = "outbox-publisher" if stream else "issue-bulk"
    settings = _settings(component)
    account = settings["DEPLOYMENT_ACCOUNT"]
    source = f"arn:aws:sqs:us-east-1:{account}:{PREFIX}{component}"
    if stream:
        source = (
            f"arn:aws:dynamodb:us-east-1:{account}:table/{TABLE}/stream/2026-12-19T00:00:00.000"
        )
        settings["CELCER_STREAM"] = source
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    runtime.require_sources([{"eventSourceARN": source}], stream=stream)
    with pytest.raises(ValueError, match="event source"):
        runtime.require_sources(
            [{"eventSourceARN": source.replace(TABLE, "invoicing-dev")}], stream=stream
        )


@pytest.mark.parametrize("deployment", ["certification", "production"])
def test_dispatcher_preserves_its_fiscal_destination_after_restore(deployment: str) -> None:
    name = f"invoicing-{deployment}"
    settings = _settings() | {
        "DEPLOYMENT_ENVIRONMENT": deployment,
        "AWS_LAMBDA_FUNCTION_NAME": f"{name}-issue-interactive",
        "STATE_TABLE": f"{name}-restore-{'a' * 32}",
        "FISCAL_ENVIRONMENT": deployment.upper(),
    }
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(settings)
    host = "celcer" if deployment == "certification" else "cel"
    assert _destination(runtime) == (f"https://{host}.sri.gob.ec", None)


@pytest.mark.parametrize("component", ["signer", "custody"])
def test_credentials_are_bound_to_the_celcer_deployment(component: str) -> None:
    settings = _settings(component)
    account = settings["DEPLOYMENT_ACCOUNT"]
    settings["CERTIFICATE_BUCKET"] = f"{PREFIX}certs-{account}-us-east-1"
    if component == "signer":
        settings["CERTIFICATE_ROLE"] = f"arn:aws:iam::{account}:role/{PREFIX}certificate-reader"
    if component == "custody":
        settings["CERTIFICATE_KEY"] = (
            f"arn:aws:kms:us-east-1:{account}:key/12345678-1234-1234-1234-123456789012"
        )
    with patch("invoicing.composition.runtime.Session"):
        Runtime(settings)
        with pytest.raises(ValueError, match="Celcer"):
            Runtime(settings | {"CERTIFICATE_BUCKET": f"invoicing-dev-certs-{account}-us-east-1"})


@pytest.mark.arch("§11")
def test_scheduled_celcer_skips_mail_sampling_and_keeps_reconciliation() -> None:
    runtime = Mock(settings={**_settings("reconciler"), "RECONCILE_FANOUT": "4"})
    with (
        patch.object(reconcile, "_runtime", return_value=(runtime, Mock())),
        patch.object(reconcile, "email_control") as control,
        patch.object(reconcile, "_schedule") as schedule,
    ):
        reconcile.handler({"scheduled": True}, None)

    control.assert_not_called()
    runtime.store.get_strong.assert_not_called()
    schedule.assert_called_once_with(runtime, 4)


@pytest.mark.parametrize("fanout", ["2", "4"])
def test_reconciler_validates_issuer_groups_before_initializing_clients(fanout: str) -> None:
    settings = _settings("reconciler")
    settings[FANOUT_SETTING] = fanout
    settings[BULK_RECOVERY_GROUPS] = dumps([None, sha256(b"second").hexdigest(), None, None])
    with patch("invoicing.composition.runtime.Session") as session:
        if fanout != str(GROUP_COUNT):
            with pytest.raises(ValueError, match="fan-out"):
                Runtime(settings)
            session.assert_not_called()
            return
        assert Runtime(settings).store.bulk_groups.group("second") == 1


def test_first_deployment_reads_both_lanes_without_requiring_capacity_from_writers() -> None:
    with patch("invoicing.composition.runtime.Session"):
        runtime = Runtime(_settings("reconciler"))
    assert not runtime.store.isolate_bulk
    worker = Mock()
    worker.run.return_value = (0, 0, 0, 0)
    reconcile._group(runtime, Mock(), worker, ReconcileGroup(0))
    assert callable(worker.run.call_args.kwargs["bulk"])
