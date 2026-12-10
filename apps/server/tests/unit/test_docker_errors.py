from types import SimpleNamespace
from typing import cast
from unittest.mock import Mock

import docker.errors
import pytest
from arservercontroller.schemas.server_config import ServerConfig
from arservercontroller.services.docker import DockerContainerManager
from docker.client import DockerClient


class FakeContainers:
    def __init__(self, container: object):
        self.container = container

    def get(self, _container_id: str) -> object:
        if isinstance(self.container, BaseException):
            raise self.container
        return self.container


def make_manager(container: object) -> DockerContainerManager:
    client = cast(
        DockerClient,
        SimpleNamespace(containers=FakeContainers(container)),
    )
    return DockerContainerManager(client)


def test_container_exists_returns_false_for_not_found() -> None:
    manager = make_manager(docker.errors.NotFound("missing"))

    assert manager.container_exists("missing-id") is False


def test_container_exists_bubbles_api_errors() -> None:
    manager = make_manager(docker.errors.APIError("docker unavailable"))

    with pytest.raises(docker.errors.APIError, match="docker unavailable"):
        manager.container_exists("container-id")


@pytest.mark.asyncio
async def test_start_container_bubbles_api_errors() -> None:
    class Container:
        status = "created"

        def start(self) -> None:
            raise docker.errors.APIError("docker unavailable")

        def reload(self) -> None:
            raise AssertionError("reload should not be reached")

    manager = make_manager(Container())

    with pytest.raises(docker.errors.APIError, match="docker unavailable"):
        await manager.start_container("container-id")


@pytest.mark.asyncio
async def test_create_server_container_uses_unless_stopped_restart_policy(
    tmp_path, mocker
) -> None:
    client = Mock()
    client.networks.get.return_value = SimpleNamespace(name="agent-network")
    container = Mock(id="container-id")
    client.containers.run.return_value = container
    manager = DockerContainerManager(client)
    config = ServerConfig(name="test-server", reforger_config={})
    mocker.patch(
        "arservercontroller.services.docker.get_directories",
        return_value=SimpleNamespace(DS_PROFILES_DIR=tmp_path),
    )

    async def on_progress(_data: dict[str, str]) -> None:
        return None

    await manager.create_server_container("image", config, on_progress)

    client.images.pull.assert_not_called()
    assert client.containers.run.call_args.kwargs["restart_policy"] == {
        "Name": "unless-stopped"
    }


@pytest.mark.asyncio
async def test_create_server_container_pulls_missing_image(tmp_path, mocker) -> None:
    client = Mock()
    client.images.get.side_effect = docker.errors.ImageNotFound("image not found")
    client.networks.get.return_value = SimpleNamespace(name="agent-network")
    client.containers.run.return_value = Mock(id="container-id")
    manager = DockerContainerManager(client)
    config = ServerConfig(name="test-server", reforger_config={})
    progress: list[dict[str, str]] = []
    mocker.patch(
        "arservercontroller.services.docker.get_directories",
        return_value=SimpleNamespace(DS_PROFILES_DIR=tmp_path),
    )

    async def on_progress(data: dict[str, str]) -> None:
        progress.append(data)

    await manager.create_server_container("image", config, on_progress)

    client.images.pull.assert_called_once_with("image")
    assert any(
        entry["step"] == "pull" and "pulling it" in entry["message"]
        for entry in progress
    )
    assert client.containers.run.called
