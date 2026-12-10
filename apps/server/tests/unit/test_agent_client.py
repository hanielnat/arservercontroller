from unittest.mock import AsyncMock

import httpx
import pytest
from arservercontroller.core.errors import AgentError
from arservercontroller.services.agent_client import (
    AgentClient,
    agent_connection,
)
from arservercontroller.utils.errors import Err, Ok


def test_agent_client_uses_configured_container_name_template(mocker):
    config = mocker.Mock(
        AGENT_URL_TEMPLATE="http://127.0.0.1",
        AGENT_HOST_TEMPLATE="{container_name}.kiri.localhost",
    )
    mocker.patch(
        "arservercontroller.services.agent_client.get_config", return_value=config
    )

    agent = AgentClient("172.18.0.2", 60, "test-server")

    assert agent.base_url == "http://127.0.0.1"
    assert agent.client.headers["Host"] == "test-server.kiri.localhost"


def test_agent_client_defaults_to_container_ip(mocker):
    config = mocker.Mock(
        AGENT_URL_TEMPLATE="http://{container_ip}:8080",
        AGENT_HOST_TEMPLATE="",
    )
    mocker.patch(
        "arservercontroller.services.agent_client.get_config", return_value=config
    )

    agent = AgentClient("172.18.0.2", 60, "test-server")

    assert agent.base_url == "http://172.18.0.2:8080"
    assert "Host" not in agent.client.headers


@pytest.mark.asyncio
async def test_concurrent_agent_connections_use_independent_clients(mocker):
    first_agent = AsyncMock(spec=AgentClient)
    first_agent.is_ready.return_value = True
    second_agent = AsyncMock(spec=AgentClient)
    second_agent.is_ready.return_value = True
    create_agent = mocker.patch(
        "arservercontroller.services.agent_client.AgentClient",
        side_effect=[first_agent, second_agent],
    )
    docker_manager = mocker.Mock()
    docker_manager.get_container_network_ip.return_value = Ok("172.18.0.2")

    first_context = agent_connection(docker_manager, "container-id", "server")
    second_context = agent_connection(docker_manager, "container-id", "server")
    first = await first_context.__aenter__()
    second = await second_context.__aenter__()

    assert first is first_agent
    assert second is second_agent
    assert create_agent.call_count == 2

    await first_context.__aexit__(None, None, None)

    first_agent.close.assert_awaited_once()
    second_agent.close.assert_not_awaited()

    await second_context.__aexit__(None, None, None)
    second_agent.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_agent_connection_retries_until_agent_is_ready(mocker):
    agent = AsyncMock(spec=AgentClient)
    agent.is_ready.side_effect = [httpx.ConnectError("connection refused"), True]
    mocker.patch(
        "arservercontroller.services.agent_client.AgentClient", return_value=agent
    )
    sleep = mocker.patch(
        "arservercontroller.services.agent_client.asyncio.sleep",
        new_callable=AsyncMock,
    )
    docker_manager = mocker.Mock()
    docker_manager.get_container_network_ip.return_value = Ok("172.18.0.2")

    async with agent_connection(docker_manager, "container-id", timeout=1):
        pass

    assert agent.is_ready.await_count == 2
    sleep.assert_awaited_once_with(0.5)
    agent.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_agent_connection_preserves_ip_lookup_error(mocker):
    docker_manager = mocker.Mock()
    docker_manager.get_container_network_ip.return_value = Err(
        AgentError("Docker network unavailable")
    )

    with pytest.raises(AgentError, match="Container IP retrieval failed"):
        async with agent_connection(docker_manager, "container-id"):
            pass


@pytest.mark.asyncio
async def test_start_server_waits_for_steamcmd_update(mocker):
    config = mocker.Mock(
        AGENT_URL_TEMPLATE="http://127.0.0.1",
        AGENT_HOST_TEMPLATE="",
    )
    mocker.patch(
        "arservercontroller.services.agent_client.get_config", return_value=config
    )
    agent = AgentClient("172.18.0.2", 60)
    response = mocker.Mock()
    response.json.return_value = {"status": "started", "pid": 123}
    post = mocker.patch.object(
        agent.client, "post", new=AsyncMock(return_value=response)
    )
    launch_options = ["-config", "/home/test-server/config.json"]

    await agent.start_server(launch_options)

    assert post.await_args.kwargs["timeout"] >= 1800.0
    await agent.close()
