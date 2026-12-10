import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock

import docker.errors
import pytest
from arservercontroller.core.errors import ContainerIdUndefinedError
from arservercontroller.db.models.server import Server
from arservercontroller.schemas.server_config import ServerConfig, ServerConfigUpdate
from arservercontroller.services.controller import ServerController
from arservercontroller.services.docker import DockerContainerManager
from arservercontroller.utils.errors import Ok
from arservercontroller.utils.servers import make_command_line
from docker.client import DockerClient


class FakeContainers:
    def __init__(self, error: Exception | None = None, value: object = None):
        self.error = error
        self.value = value

    def get(self, _container_id: str) -> object:
        if self.error is not None:
            raise self.error
        return self.value


def make_controller(containers: FakeContainers) -> ServerController:
    controller = ServerController.__new__(ServerController)
    docker_client = cast(
        DockerClient,
        SimpleNamespace(containers=containers),
    )
    controller._docker = docker_client
    controller.docker_manager = DockerContainerManager(docker_client)
    return controller


def make_model(container_id: str) -> Server:
    config = ServerConfig(
        name="test-server",
        container_id=container_id,
        reforger_config={},
    )
    model = Server(id=config.id, name=config.name)
    model.serverConfigData = config
    return model


def test_container_exists_returns_false_for_missing_container() -> None:
    controller = make_controller(FakeContainers(docker.errors.NotFound("missing")))

    assert controller.container_exists("missing-id") is False


def test_container_exists_bubbles_unexpected_docker_errors() -> None:
    error = docker.errors.APIError("docker unavailable")
    controller = make_controller(FakeContainers(error))

    with pytest.raises(docker.errors.APIError, match="docker unavailable"):
        controller.container_exists("container-id")


@pytest.mark.asyncio
async def test_start_returns_result_for_missing_container_id() -> None:
    controller = make_controller(FakeContainers(value=object()))

    result = await controller.start(make_model(""))

    assert result.is_err()
    assert isinstance(result.error(), ContainerIdUndefinedError)


@pytest.mark.asyncio
async def test_start_bubbles_unexpected_infrastructure_errors() -> None:
    class DockerManager:
        def is_container_running(self, _container_id: str) -> bool:
            raise RuntimeError("docker host unavailable")

    controller = make_controller(FakeContainers(value=object()))
    controller.docker_manager = cast(DockerContainerManager, DockerManager())

    with pytest.raises(RuntimeError, match="docker host unavailable"):
        await controller.start(make_model("container-id"))


@pytest.mark.asyncio
async def test_restart_reconnects_to_agent_after_container_restart(mocker) -> None:
    class RestartingDocker:
        async def restart_container(self, _container_id: str):
            return Ok(True)

        def container_status(self, _container_id: str):
            return Ok("running")

        async def stop_container(self, _container_id: str):
            return Ok(True)

    @asynccontextmanager
    async def connected_agent(agent):
        yield agent

    controller = make_controller(FakeContainers(value=object()))
    controller.docker_manager = cast(DockerContainerManager, RestartingDocker())
    controller._db = mocker.Mock()
    model = make_model("container-id")
    mocker.patch.object(controller, "_get_model", return_value=Ok(model))

    first_agent = mocker.Mock()
    first_agent.stop_server = AsyncMock(return_value={"status": "stopped"})
    second_agent = mocker.Mock()
    second_agent.start_server = AsyncMock(return_value={"status": "started"})
    connect = mocker.patch(
        "arservercontroller.services.controller.agent_connection",
        side_effect=[
            connected_agent(first_agent),
            connected_agent(second_agent),
        ],
    )

    result = await controller.restart(model)

    assert result.is_ok()
    assert connect.call_count == 2
    first_agent.stop_server.assert_awaited_once()
    first_agent.start_server.assert_not_called()
    second_agent.start_server.assert_awaited_once()
    second_agent.stop_server.assert_not_called()


@pytest.mark.asyncio
async def test_restart_does_not_stop_container_if_agent_stop_fails(mocker) -> None:
    @asynccontextmanager
    async def connected_agent(agent):
        yield agent

    docker_manager = mocker.Mock()
    controller = make_controller(FakeContainers(value=object()))
    controller.docker_manager = docker_manager
    model = make_model("container-id")
    mocker.patch.object(controller, "_get_model", return_value=Ok(model))

    agent = mocker.Mock()
    agent.stop_server = AsyncMock(side_effect=RuntimeError("graceful stop failed"))
    mocker.patch(
        "arservercontroller.services.controller.agent_connection",
        return_value=connected_agent(agent),
    )

    with pytest.raises(RuntimeError, match="graceful stop failed"):
        await controller.restart(model)

    docker_manager.restart_container.assert_not_called()
    docker_manager.stop_container.assert_not_called()


@pytest.mark.asyncio
async def test_update_server_persists_reforger_config(mocker) -> None:
    controller = make_controller(FakeContainers(value=object()))
    controller._db = mocker.Mock()
    model = make_model("container-id")
    new_config = {"game": {"name": "updated"}}
    mocker.patch.object(controller, "container_exists", return_value=True)
    mocker.patch.object(controller, "is_server_running", return_value=False)
    reload_config = mocker.patch.object(
        controller, "reload_config", return_value=Ok(True)
    )

    result = await controller.update_server(
        model, ServerConfigUpdate(reforger_config=new_config)
    )

    assert result.is_ok()
    assert model.data["reforger_config"] == new_config
    reload_config.assert_awaited_once_with(model, new_config)
    controller._db.commit.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("saved_desired_running", [True, False, None])
async def test_reload_config_updates_saved_launch_options_when_stopped(
    tmp_path, mocker, saved_desired_running
) -> None:
    model = make_model("container-id")
    model.serverConfigData = model.serverConfigData.model_copy(
        update={"command_line": ["-new-option", "value"]}
    )
    profile = tmp_path / model.name
    profile.mkdir()
    (profile / "config.json").write_text("{}", encoding="utf-8")
    state_path = profile / "agent-state.json"
    if saved_desired_running is not None:
        state_path.write_text(
            json.dumps(
                {
                    "launch_options": ["-old-option"],
                    "desired_running": saved_desired_running,
                }
            ),
            encoding="utf-8",
        )

    controller = make_controller(FakeContainers(value=object()))
    mocker.patch.object(controller, "is_server_running", return_value=False)
    mocker.patch(
        "arservercontroller.services.controller.get_directories",
        return_value=SimpleNamespace(DS_PROFILES_DIR=tmp_path),
    )

    result = await controller.reload_config(model, {"updated": True})

    assert result.is_ok()
    saved_state = json.loads(state_path.read_text(encoding="utf-8"))
    assert saved_state["launch_options"] == make_command_line(
        model.name,
        model.serverConfigData.bind_port,
        model.serverConfigData.a2s_port,
        model.serverConfigData.command_line,
    )
    assert saved_state["desired_running"] is (
        saved_desired_running if saved_desired_running is not None else False
    )
