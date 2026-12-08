from unittest.mock import AsyncMock

import pytest
from arservercontroller.services.agent_client import AgentClient, agent_connection
from arservercontroller.utils.errors import Ok


def test_agent_client_uses_configured_container_name_template(mocker):
    config = mocker.Mock(
        AGENT_URL_TEMPLATE="http://127.0.0.1",
        AGENT_HOST_TEMPLATE="{container_name}.kiri.localhost",
    )
    mocker.patch(
        "arservercontroller.services.agent_client.get_config", return_value=config
    )

    agent = AgentClient("172.18.0.2", "test-server")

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

    agent = AgentClient("172.18.0.2", "test-server")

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
