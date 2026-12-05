from types import SimpleNamespace
from typing import cast

import docker.errors
import pytest
from docker.client import DockerClient

from arservercontroller.core.errors import ContainerIdUndefinedError
from arservercontroller.db.models.server import Server
from arservercontroller.schemas.server_config import ServerConfig
from arservercontroller.services.controller import ServerController
from arservercontroller.services.docker import DockerContainerManager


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
