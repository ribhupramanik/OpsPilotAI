from dataclasses import FrozenInstanceError
from typing import get_args

import pytest

from app.remediation.catalogue import (
    ACTION_CATALOGUE,
    ActionDefinition,
    get_action_definition,
)
from app.remediation.schemas import RemediationActionType


def test_catalogue_contains_every_supported_action():
    assert set(ACTION_CATALOGUE) == set(get_args(RemediationActionType))


@pytest.mark.parametrize(
    "action",
    [
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
    ],
)
def test_diagnostic_actions_are_read_only(action):
    definition = get_action_definition(action)

    assert isinstance(definition, ActionDefinition)
    assert definition.action == action
    assert definition.risk_level == "low"
    assert definition.changes_state is False
    assert definition.requires_approval is False
    assert definition.allowed_targets == ("demo-api",)


def test_reset_demo_fault_requires_approval():
    definition = get_action_definition("reset_demo_fault")

    assert definition.action == "reset_demo_fault"
    assert definition.risk_level == "medium"
    assert definition.changes_state is True
    assert definition.requires_approval is True
    assert definition.allowed_targets == ("demo-api",)


@pytest.mark.parametrize(
    "action",
    [
        "check_service_health",
        "inspect_service_metrics",
        "inspect_service_logs",
        "reset_demo_fault",
    ],
)
def test_action_definitions_have_descriptions(action):
    definition = get_action_definition(action)

    assert isinstance(definition.description, str)
    assert definition.description.strip()


@pytest.mark.parametrize(
    "action",
    [
        "execute_shell_command",
        "restart_container",
        "delete_database",
        "",
    ],
)
def test_catalogue_rejects_unknown_actions(action):
    with pytest.raises(ValueError, match="Unsupported remediation action"):
        get_action_definition(action)


def test_action_definition_is_immutable():
    definition = get_action_definition("reset_demo_fault")

    with pytest.raises(FrozenInstanceError):
        definition.requires_approval = False


def test_action_catalogue_is_immutable():
    with pytest.raises(TypeError):
        ACTION_CATALOGUE["reset_demo_fault"] = get_action_definition(
            "check_service_health"
        )


def test_state_changing_actions_always_require_approval():
    for definition in ACTION_CATALOGUE.values():
        assert not definition.changes_state or definition.requires_approval


def test_catalogue_keys_match_action_definitions():
    for action, definition in ACTION_CATALOGUE.items():
        assert definition.action == action


@pytest.mark.parametrize(
    ("action", "required_phrases"),
    [
        (
            "check_service_health",
            (
                "current health endpoint",
                "not historical application health",
            ),
        ),
        (
            "inspect_service_metrics",
            (
                "execution-time evaluation",
                "preceding 60 seconds",
                "histogram-based p95 estimate",
            ),
        ),
        (
            "inspect_service_logs",
            (
                "execution-time evaluation",
                "up to 60 seconds",
                "100 records",
                "not complete incident history",
            ),
        ),
    ],
)
def test_diagnostic_descriptions_preserve_execution_scope(
    action,
    required_phrases,
):
    description = get_action_definition(action).description.lower()

    for phrase in required_phrases:
        assert phrase in description
