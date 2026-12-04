from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from app.demo.faults import FaultController
from app.demo.main import create_demo_app

FAULT_TOKEN = "synthetic-integration-fault-token"

AUTH_HEADERS = {
    "X-Demo-Fault-Token": FAULT_TOKEN,
}


@pytest.fixture
def controller():
    return FaultController()


@pytest.fixture
def client():
    with TestClient(create_demo_app(fault_token=FAULT_TOKEN)) as test_client:
        yield test_client


def test_fault_controller_initial_snapshot(controller):
    snapshot = controller.snapshot()

    assert isinstance(snapshot.instance_id, UUID)
    assert snapshot.generation == 0
    assert snapshot.mode == "normal"

    assert snapshot.changed_at.utcoffset() == timedelta(0)

    assert snapshot.changed_at <= datetime.now(UTC)

    assert controller.snapshot() == snapshot

    another_controller = FaultController()

    assert another_controller.snapshot().instance_id != snapshot.instance_id


def test_fault_generation_changes_on_repeated_configuration(
    controller,
):
    initial = controller.snapshot()

    controller.set_mode("dependency_failure")

    first = controller.snapshot()

    controller.set_mode("dependency_failure")

    second = controller.snapshot()

    assert first.instance_id == initial.instance_id
    assert second.instance_id == initial.instance_id

    assert first.generation == initial.generation + 1

    assert second.generation == first.generation + 1

    assert first.mode == "dependency_failure"
    assert second.mode == "dependency_failure"


def test_conditional_reset_restores_normal_mode(controller):
    controller.set_mode("dependency_failure")

    previous = controller.snapshot()

    result = controller.reset_if_current(
        instance_id=previous.instance_id,
        generation=previous.generation,
    )

    assert result is not None

    assert result.instance_id == previous.instance_id
    assert result.generation == previous.generation + 1
    assert result.mode == "normal"

    assert result.changed_at.utcoffset() == timedelta(0)

    assert controller.snapshot() == result

    assert controller.next_mode() == "normal"


@pytest.mark.parametrize(
    "scenario",
    [
        "stale_generation",
        "different_instance",
        "already_normal",
    ],
)
def test_conditional_reset_rejects_invalid_fault_identity(
    controller,
    scenario,
):
    controller.set_mode("dependency_failure")

    observed = controller.snapshot()

    instance_id = observed.instance_id
    generation = observed.generation

    if scenario == "stale_generation":
        controller.set_mode("high_latency")

    elif scenario == "different_instance":
        instance_id = FaultController().snapshot().instance_id

    else:
        controller.set_mode("normal")
        generation = controller.snapshot().generation

    before_reset = controller.snapshot()

    result = controller.reset_if_current(
        instance_id=instance_id,
        generation=generation,
    )

    assert result is None

    assert controller.snapshot() == before_reset


def test_concurrent_conditional_resets_allow_only_one_success(
    controller,
):
    controller.set_mode("dependency_failure")

    observed = controller.snapshot()

    barrier = Barrier(2, timeout=5)

    def reset():
        barrier.wait()

        return controller.reset_if_current(
            instance_id=observed.instance_id,
            generation=observed.generation,
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(reset) for _ in range(2)]

        results = [future.result(timeout=10) for future in futures]

    successful = [result for result in results if result is not None]

    assert len(successful) == 1
    assert results.count(None) == 1

    final = controller.snapshot()

    assert final.mode == "normal"

    assert final.generation == observed.generation + 1

    assert final == successful[0]


def get_fault_state(client):
    response = client.get(
        "/internal/faults/state",
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200

    return response.json()


def inject_fault(
    client,
    mode="dependency_failure",
):
    response = client.post(
        "/internal/faults",
        headers=AUTH_HEADERS,
        json={"mode": mode},
    )

    assert response.status_code == 200
    assert response.json() == {"mode": mode}

    return get_fault_state(client)


def reset_payload(state):
    return {
        "instance_id": state["instance_id"],
        "generation": state["generation"],
    }


def test_conditional_reset_api_restores_order_workload(client):
    initial = get_fault_state(client)

    assert set(initial) == {
        "instance_id",
        "generation",
        "mode",
        "changed_at",
    }

    assert UUID(initial["instance_id"])
    assert initial["generation"] == 0
    assert initial["mode"] == "normal"

    changed_at = datetime.fromisoformat(initial["changed_at"])

    assert changed_at.utcoffset() == timedelta(0)

    fault = inject_fault(client)

    assert fault["instance_id"] == initial["instance_id"]

    assert fault["generation"] == initial["generation"] + 1

    assert fault["mode"] == "dependency_failure"

    assert client.get("/health").status_code == 200

    assert client.get("/orders/1001").status_code == 503

    response = client.post(
        "/internal/faults/reset",
        headers=AUTH_HEADERS,
        json=reset_payload(fault),
    )

    assert response.status_code == 200

    recovered = response.json()

    assert recovered["mode"] == "normal"

    assert recovered["generation"] == fault["generation"] + 1

    assert recovered["instance_id"] == fault["instance_id"]

    assert get_fault_state(client) == recovered

    assert client.get("/orders/1001").status_code == 200

    duplicate = client.post(
        "/internal/faults/reset",
        headers=AUTH_HEADERS,
        json=reset_payload(fault),
    )

    assert duplicate.status_code == 409

    assert get_fault_state(client) == recovered


def test_reset_api_rejects_already_normal_service(client):
    state = get_fault_state(client)

    response = client.post(
        "/internal/faults/reset",
        headers=AUTH_HEADERS,
        json=reset_payload(state),
    )

    assert response.status_code == 409

    assert get_fault_state(client) == state


def test_reset_api_rejects_another_service_instance(client):
    state = inject_fault(client)

    response = client.post(
        "/internal/faults/reset",
        headers=AUTH_HEADERS,
        json={
            "instance_id": str(uuid4()),
            "generation": state["generation"],
        },
    )

    assert response.status_code == 409

    assert get_fault_state(client) == state

    assert client.get("/orders/1001").status_code == 503


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/internal/faults/state"),
        ("POST", "/internal/faults/reset"),
    ],
)
@pytest.mark.parametrize(
    ("configured_token", "supplied_token", "expected_status"),
    [
        (None, FAULT_TOKEN, 404),
        (FAULT_TOKEN, None, 403),
        (FAULT_TOKEN, "incorrect-token", 403),
    ],
)
def test_fault_endpoints_require_authentication(
    method,
    path,
    configured_token,
    supplied_token,
    expected_status,
):
    headers = {} if supplied_token is None else {"X-Demo-Fault-Token": supplied_token}

    with TestClient(create_demo_app(fault_token=configured_token)) as test_client:
        if method == "GET":
            response = test_client.get(
                path,
                headers=headers,
            )

        else:
            response = test_client.post(
                path,
                headers=headers,
                json={
                    "instance_id": str(uuid4()),
                    "generation": 0,
                },
            )

    assert response.status_code == expected_status

    assert FAULT_TOKEN not in response.text


@pytest.mark.parametrize(
    "scenario",
    [
        "negative_generation",
        "boolean_generation",
        "string_generation",
        "float_generation",
        "missing_generation",
        "invalid_instance",
        "extra_mode",
        "extra_force",
    ],
)
def test_reset_api_rejects_invalid_payload(
    client,
    scenario,
):
    state = inject_fault(client)

    payload = reset_payload(state)

    if scenario == "negative_generation":
        payload["generation"] = -1

    elif scenario == "boolean_generation":
        payload["generation"] = True

    elif scenario == "string_generation":
        payload["generation"] = str(state["generation"])

    elif scenario == "float_generation":
        payload["generation"] = float(state["generation"])

    elif scenario == "missing_generation":
        payload.pop("generation")

    elif scenario == "invalid_instance":
        payload["instance_id"] = "invalid-uuid"

    elif scenario == "extra_mode":
        payload["mode"] = "normal"

    else:
        payload["force"] = True

    response = client.post(
        "/internal/faults/reset",
        headers=AUTH_HEADERS,
        json=payload,
    )

    assert response.status_code == 422

    assert get_fault_state(client) == state

    assert client.get("/orders/1001").status_code == 503
