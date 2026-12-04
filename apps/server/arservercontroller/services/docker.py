import datetime
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any

import anyio
import docker
import docker.errors
from anyio import CancelScope
from anyio import from_thread as anyio_from_thread
from anyio import to_thread as anyio_to_thread
from docker.models.containers import Container
from docker.models.networks import Network
from docker.types import CancellableStream
from fastapi import Depends

from arservercontroller.api.dependencies import (
    DockerClientDep,
)
from arservercontroller.constants import AGENT_CONTAINER_NETWORK_NAME
from arservercontroller.core.config import get_directories
from arservercontroller.schemas.server_config import ServerConfig
from arservercontroller.services.event_bus import event_bus
from arservercontroller.services.logger import get_logger
from arservercontroller.utils.errors import Err, Ok, Result

logger = get_logger(__name__)

type ProgressData = dict[str, str]
type OnProgressCb = Callable[[ProgressData], Awaitable[None]]

container_created_ev: str = "container_created"
container_removed_ev: str = "container_removed"
container_creation_failed_ev: str = "container_creation_failed"


class DockerContainerManager:
    """Handles direct Docker interactions with progress reporting and Result types."""

    def __init__(self, docker_client: docker.DockerClient):
        self.client: docker.DockerClient = docker_client

    def container_status(self, id: str) -> Result[str, Exception]:
        try:
            status = self.client.containers.get(id).status
            return Ok(status)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return Err(e)

    def get_container_uptime_s(self, id: str) -> int:
        if len(id) == 0:
            return 0

        try:
            container = self.client.containers.get(id)
            container.reload()

            if container.status != "running":
                return 0

            started_at_str = container.attrs["State"]["StartedAt"]
            started_at = datetime.datetime.fromisoformat(started_at_str)

            if started_at.tzinfo is None:
                started_at = started_at.replace(tzinfo=datetime.UTC)

            now = datetime.datetime.now(datetime.UTC)
            uptime = int((now - started_at).total_seconds())
            return max(uptime, 0)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(f"Failed to get uptime for container '{id}': '{e}'")
            return 0

    def is_container_running(self, id: str) -> bool:
        try:
            return self.client.containers.get(id).status == "running"
        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return False

    async def start_container(self, id: str) -> Result[bool, Exception]:
        try:
            container = self.client.containers.get(id)
            container.start()
            container.reload()
            return Ok(True)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return Err(e)

    async def stop_container(self, id: str) -> Result[bool, Exception]:
        try:
            container = self.client.containers.get(id)
            container.stop()
            return Ok(True)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return Err(e)

    async def restart_container(self, id: str) -> Result[bool, Exception]:
        try:
            container = self.client.containers.get(id)
            container.restart()
            return Ok(True)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return Err(e)

    def get_or_create_agent_network(self) -> Network | None:
        try:
            return self.client.networks.get(AGENT_CONTAINER_NETWORK_NAME)

        except docker.errors.NotFound:
            return self.client.networks.create(
                name=AGENT_CONTAINER_NETWORK_NAME, driver="bridge", check_duplicate=True
            )

        except docker.errors.APIError as e:
            logger.error(e)
            return None

    def get_container_network_ip(self, id: str) -> Result[str, Exception]:
        try:
            if not id:
                return Err(RuntimeError("Container ID invalid"))

            if not self.is_container_running(id):
                return Err(
                    RuntimeError("Container must be running to get it's IP address")
                )

            container = self.client.containers.get(id)
            container.reload()

            try:
                networks: dict[str, Any] = container.attrs["NetworkSettings"][
                    "Networks"
                ]
            except KeyError as e:
                return Err(
                    RuntimeError(
                        f"Invalid NetworkSettings for container '{id[:16]}...': {e}"
                    )
                )

            agent_net = networks.get(AGENT_CONTAINER_NETWORK_NAME)

            if not agent_net:
                return Err(
                    ValueError("Agent network is missing in container attributes")
                )

            ip: str | None = agent_net.get("IPAddress")
            if not ip:  # retry
                container.reload()
                agent_net = (
                    container.attrs["NetworkSettings"]["Networks"].get(
                        AGENT_CONTAINER_NETWORK_NAME
                    )
                    or {}
                )
                ip = agent_net.get("IPAddress")

            if not ip:
                return Err(ValueError("Container has no IPAddress field"))

            return Ok(ip)

        except (docker.errors.NotFound, docker.errors.APIError) as e:
            logger.error(e)
            return Err(e)

    async def create_server_container(
        self, image_name: str, config: ServerConfig, on_progress: OnProgressCb
    ) -> Result[Container, Exception]:
        """Create container and report progress."""

        await on_progress(
            {
                "phase": "docker",
                "step": "prepare",
                "message": f"Preparing container for server '{config.name}'",
            }
        )

        port_bindings = {
            f"{config.bind_port}/udp": config.bind_port,
            f"{config.a2s_port}/udp": config.a2s_port,
            f"{config.rcon_port}/udp": config.rcon_port,
        }

        profile_host = Path(get_directories().DS_PROFILES_DIR) / config.name

        volumes = {
            str(profile_host): {"bind": f"/home/{config.name}", "mode": "rw"},
        }

        labels: dict[str, str] = {"com.arservercontroller": "true"}

        await on_progress(
            {
                "phase": "docker",
                "step": "create",
                "message": f"Creating container '{config.name}'",
            }
        )

        try:
            agent_net = self.get_or_create_agent_network()
            if not agent_net:
                raise RuntimeError("Can't create container with no agent network")

            container = self.client.containers.create(
                image=image_name,
                name=config.name,
                ports=port_bindings,
                network=agent_net.name,
                volumes=volumes,
                labels=labels,
                detach=True,
                environment=config.environment or {},
            )

            if container and container.id:
                _ = await event_bus.emit(
                    container_created_ev,
                    {"container_id": container.id, "server_id": config.id},
                )

                await on_progress(
                    {
                        "phase": "docker",
                        "step": "created",
                        "message": f"Container '{config.name}' created (id={container.id[:12]}...)",
                    }
                )

            return Ok(container)

        except Exception as err:  # noqa: BLE001
            _ = await event_bus.emit(
                container_creation_failed_ev, {"id": config.id, "error": err}
            )
            await on_progress(
                {
                    "phase": "docker",
                    "step": "error",
                    "message": f"Container creation failed: {err!s}",
                    "error": "true",
                }
            )
            return Err(err)

    async def stream_container_logs(
        self,
        container: Container,
        on_log: OnProgressCb,
        tail: int = 100,
        follow: bool = True,
        show_timestamp: bool = False,
    ) -> None:
        """Stream real container logs using docker-py."""

        await on_log(
            {
                "phase": "docker",
                "step": "logs",
                "message": "Starting to stream container logs...",
            }
        )

        send_stream, receive_stream = anyio.create_memory_object_stream[bytes](
            max_buffer_size=100
        )
        stop_event = anyio.Event()

        def read_logs() -> None:
            buffer = b""
            log_stream: CancellableStream[bytes] = container.logs(
                stdout=True,
                stderr=True,
                tail=tail,
                follow=follow,
                stream=True,
                timestamps=show_timestamp,
            )

            try:
                for chunk in log_stream:
                    if stop_event.is_set():
                        break

                    buffer += chunk
                    while b"\n" in buffer:
                        line, buffer = buffer.split(b"\n", 1)
                        _ = anyio_from_thread.run(send_stream.send, line)

            finally:
                log_stream.close()
                _ = anyio_from_thread.run(send_stream.send, b"")

        async with anyio.create_task_group() as task_group:
            with CancelScope() as _:
                task_group.start_soon(
                    anyio_to_thread.run_sync,
                    read_logs,
                    name="stream_container_logs::read_logs",
                )

                try:
                    async for line in receive_stream:
                        if line == b"":  # sentinel
                            break

                        decoded = line.decode("utf-8", errors="replace")
                        await on_log(
                            {
                                "phase": "docker",
                                "step": "logs",
                                "message": decoded,
                            }
                        )

                except anyio.get_cancelled_exc_class():
                    stop_event.set()
                    raise

                finally:
                    task_group.cancel_scope.cancel()

    async def remove_container(
        self, container_name: str, force: bool = True, volumes: bool = False
    ) -> None:
        await self._try_cleanup_container(container_name, force, volumes)
        _ = await event_bus.emit(container_removed_ev, {"name": container_name})

    async def remove_container_by_id(
        self, container_id: str, force: bool = True, volumes: bool = False
    ) -> None:
        await self._try_cleanup_container(container_id, force, volumes)
        _ = await event_bus.emit(container_removed_ev, {"id": container_id})

    async def _try_cleanup_container(
        self, container_name: str, force: bool, volumes: bool
    ) -> None:
        """Optimistic cleanup, remove if exists, ignore most errors."""
        if not container_name:
            return

        try:
            container = self.client.containers.get(container_name)
            container.remove(force=force, v=volumes)

        except docker.errors.NotFound, docker.errors.APIError:
            pass


_docker_manager: DockerContainerManager | None = None


def get_docker_manager(docker_client: DockerClientDep) -> DockerContainerManager:
    global _docker_manager
    if _docker_manager is None:
        _docker_manager = DockerContainerManager(docker_client)

    return _docker_manager


type DockerContainerManagerDep = Annotated[
    DockerContainerManager, Depends(get_docker_manager)
]
