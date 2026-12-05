from types import SimpleNamespace
from typing import cast

import docker.errors
import pytest
from docker.client import DockerClient

from arservercontroller.services.docker import DockerContainerManager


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
