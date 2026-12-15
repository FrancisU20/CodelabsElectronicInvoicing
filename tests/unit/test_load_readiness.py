from unittest.mock import Mock, patch

import pytest

from tests.integration.load_readiness import (
    DEPTHS,
    _require_routes,
    require_alarms_ok,
    require_drain,
    require_recovery,
)


@pytest.mark.arch("§17 P-15")
@pytest.mark.parametrize("field", [*DEPTHS, None])
def test_load_requires_all_depths_on_every_queue(field: str | None) -> None:
    session = Mock()
    queues = session.client.return_value
    queues.get_queue_url.side_effect = lambda QueueName: {"QueueUrl": QueueName}

    def inspect(QueueUrl: str, AttributeNames: list[str]) -> dict[str, dict[str, str]]:
        depths = dict.fromkeys(AttributeNames, "0")
        if QueueUrl.endswith("reconciler-dlq"):
            if field is None:
                depths.pop(DEPTHS[0])
            if field:
                depths[field] = "1"
        return {"Attributes": depths}

    queues.get_queue_attributes.side_effect = inspect
    with pytest.raises(ValueError, match="not drained"):
        require_drain(session)
    assert queues.get_queue_attributes.call_count == 12


@pytest.mark.arch("§17 P-15")
def test_load_refuses_a_previous_batch_without_closure() -> None:
    dev = Mock()
    dev.store.get_strong.return_value.attributes = {}
    with (
        patch("tests.integration.load_readiness.reference", return_value="synthetic"),
        pytest.raises(ValueError, match="still open"),
    ):
        require_recovery(dev, "previous")
    dev.session.client.assert_not_called()


@pytest.mark.arch("§17 P-15")
def test_load_requires_enabled_recovery_routes() -> None:
    session = Mock()
    client = session.client.return_value
    client.list_event_source_mappings.side_effect = lambda FunctionName: {
        "EventSourceMappings": [{"State": "Enabled", "EventSourceArn": "synthetic:" + FunctionName}]
    }
    client.get_function_configuration.return_value = {"FunctionArn": "synthetic"}
    client.list_rule_names_by_target.return_value = {"RuleNames": ["ReconcileDue"]}
    client.describe_rule.return_value = {"State": "DISABLED"}
    with pytest.raises(ValueError, match="Inactive"):
        _require_routes(session)
    client.describe_rule.return_value = {"State": "ENABLED"}
    _require_routes(session)


@pytest.mark.arch("§17 P-15")
@pytest.mark.parametrize("state", ["OK", "ALARM", "INSUFFICIENT_DATA", None])
def test_load_requires_quiet_alarms(state: str | None) -> None:
    session = Mock()
    pages = session.client.return_value.get_paginator.return_value.paginate
    pages.return_value = (
        [{"MetricAlarms": [{"StateValue": "OK"}]}, {"CompositeAlarms": [{"StateValue": state}]}]
        if state
        else [{}]
    )
    if state == "OK":
        require_alarms_ok(session, "synthetic-")
        pages.assert_called_once_with(
            AlarmNamePrefix="synthetic-", AlarmTypes=["MetricAlarm", "CompositeAlarm"]
        )
        return
    with pytest.raises(ValueError, match="quiet"):
        require_alarms_ok(session, "synthetic-")
