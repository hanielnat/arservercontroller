import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from arservercontroller.utils.errors import Ok

pytestmark = pytest.mark.integration


@pytest.mark.asyncio
async def test_create_server_async(client: TestClient) -> None:
    payload = {
        "name": "test-server-simple",
        "bind_port": 20002,
        "bind_address": "0.0.0.0",
        "a2s_port": 17779,
        "rcon_port": 19997,
        "reforger_config": {},
    }
    response = client.post("/api/v1/servers", json=payload)
    assert response.status_code == status.HTTP_201_CREATED


@pytest.mark.asyncio
async def test_create_server_and_websocket_logs(client: TestClient, mocker) -> None:
    # Mock docker_manager.create_server_container to avoid real docker calls
    mock_container = MagicMock()
    mock_container.id = "fake_container_id_123456789"
    mock_container.status = "created"

    async def side_effect(image_name, config, on_progress):
        await on_progress(
            {"phase": "docker", "step": "prepare", "message": "preparing"}
        )
        await on_progress({"phase": "docker", "step": "create", "message": "creating"})
        await on_progress(
            {
                "phase": "docker",
                "step": "created",
                "message": "created",
                "final": "true",
            }
        )
        return mock_container

    mocker.patch(
        "arservercontroller.services.docker.DockerContainerManager.create_server_container",
        side_effect=side_effect,
    )
    mocker.patch(
        "arservercontroller.services.docker.DockerContainerManager.get_container_network_ip",
        return_value=Ok("127.0.0.1"),
    )

    # Mock asyncio.sleep to avoid waiting 2 seconds during tests
    mocker.patch("asyncio.sleep", return_value=None)

    # Mock the AgentClient HTTP requests to avoid actual outbound connections during integration test
    mock_agent_client = MagicMock()
    mock_agent_client.is_ready = AsyncMock(return_value=True)
    mock_agent_client.start_server = AsyncMock(
        return_value={"status": "started", "pid": 1234}
    )
    mock_agent_client.close = AsyncMock()
    mocker.patch(
        "arservercontroller.services.agent_client.AgentClient",
        return_value=mock_agent_client,
    )

    payload = {
        "name": "test-server-ws",
        "bind_port": 20001,
        "bind_address": "0.0.0.0",
        "a2s_port": 17778,
        "rcon_port": 19998,
        "reforger_config": {},
    }

    # 1. Create server
    response = client.post("/api/v1/servers", json=payload)
    assert response.status_code == status.HTTP_201_CREATED
    server_data = response.json()
    server_id = server_data["id"]

    # 2. Connect to websocket and collect logs
    with client.websocket_connect(
        f"/api/v1/servers/ws/{server_id}/creation"
    ) as websocket:
        logs = []
        # We expect a series of logs until the final one
        while True:
            data = websocket.receive_json()
            logs.append(data)
            if data.get("final") == "true":
                break

        # 3. Assert logs are as expected
        # Expected steps in order: start -> prepare -> create -> created -> success
        steps = [log["step"] for log in logs]
        assert "start" in steps
        assert "prepare" in steps
        assert "create" in steps
        assert "created" in steps

        # Check some content
        start_log = next(log for log in logs if log["step"] == "start")
        assert "test-server-ws" in start_log["message"]

        created_log = next(log for log in logs if log["step"] == "created")
        assert created_log["final"] == "true"


@pytest.mark.asyncio
async def test_create_server_and_cancel_creation(client: TestClient, mocker) -> None:
    mock_container = MagicMock()
    mock_container.id = "fake_container_id_cancel"
    mock_container.status = "created"

    creation_started_event = asyncio.Event()
    cancel_event = asyncio.Event()

    async def side_effect(image_name, config, on_progress):
        await on_progress(
            {"phase": "docker", "step": "prepare", "message": "preparing"}
        )
        creation_started_event.set()
        try:
            await asyncio.wait_for(cancel_event.wait(), timeout=5.0)
        except TimeoutError:
            pass
        await on_progress({"phase": "docker", "step": "create", "message": "creating"})
        await on_progress({"phase": "docker", "step": "created", "message": "created"})
        return mock_container

    mocker.patch(
        "arservercontroller.services.docker.DockerContainerManager.create_server_container",
        side_effect=side_effect,
    )
    mocker.patch(
        "arservercontroller.services.docker.DockerContainerManager.get_container_network_ip",
        return_value=Ok("127.0.0.1"),
    )
    mock_agent_client = MagicMock()
    mock_agent_client.is_ready = AsyncMock(return_value=True)
    mock_agent_client.start_server = AsyncMock(
        return_value={"status": "started", "pid": 1234}
    )
    mock_agent_client.close = AsyncMock()
    mocker.patch(
        "arservercontroller.services.agent_client.AgentClient",
        return_value=mock_agent_client,
    )

    payload = {
        "name": "test-server-cancel",
        "bind_port": 20003,
        "bind_address": "0.0.0.0",
        "a2s_port": 17780,
        "rcon_port": 19999,
        "reforger_config": {},
    }

    response = client.post("/api/v1/servers", json=payload)
    assert response.status_code == status.HTTP_201_CREATED
    server_data = response.json()
    server_id = server_data["id"]

    with client.websocket_connect(
        f"/api/v1/servers/ws/{server_id}/creation"
    ) as websocket:
        await creation_started_event.wait()

        cancel_event.set()

        logs = []
        while True:
            data = websocket.receive_json()
            logs.append(data)
            if data.get("final") == "true":
                break

        steps = [log["step"] for log in logs]
        assert "start" in steps
        assert "prepare" in steps
        assert "cancel" in steps

        cancel_log = next(log for log in logs if log["step"] == "cancel")
        assert cancel_log["final"] == "true"
        assert "cancelled" in cancel_log["message"].lower()
