import asyncio
from asyncio import CancelledError, Queue, Task
from collections.abc import Callable
from pathlib import Path
from typing import Annotated
from uuid import UUID

from docker.models.containers import Container
from fastapi import Depends, WebSocket
from sqlalchemy.orm import Session, sessionmaker

from arservercontroller.constants import ServerStatusEnum
from arservercontroller.core.config import get_config, get_directories
from arservercontroller.core.errors import (
    AgentHTTPError,
    ServerCreationError,
    ServerNotFoundError,
)
from arservercontroller.db.models.server import Server
from arservercontroller.db.session import SessionLocal
from arservercontroller.schemas.server_config import ServerConfig
from arservercontroller.services.docker import (
    DockerContainerManager,
    DockerContainerManagerDep,
    OnProgressCb,
    ProgressData,
)
from arservercontroller.services.event_bus import event_bus
from arservercontroller.services.logger import exception_location, get_logger
from arservercontroller.utils.errors import Err, Ok, Result
from arservercontroller.utils.servers import make_command_line

logger = get_logger(__name__)


creation_progress_ev = "creation_progress"
creation_started_ev = "creation_started"
creation_completed_ev = "creation_completed"
creation_cancelled_ev = "creation_cancelled"
creation_failed_ev = "creation_failed"


class ServerCreationManager:
    def __init__(
        self,
        docker_manager: DockerContainerManager,
        session_factory: Callable[[], Session] | sessionmaker[Session] = SessionLocal,
    ):
        self.docker: DockerContainerManager = docker_manager
        self._session_factory: Callable[[], Session] | sessionmaker[Session] = (
            session_factory
        )
        self._queues: dict[UUID, Queue[ProgressData]] = {}
        self._tasks: dict[UUID, Task[None]] = {}
        self._background_logs: dict[UUID, Task[None]] = {}

    def is_creating(self, server_id: UUID) -> bool:
        return server_id in self._tasks

    def get_or_create_queue(self, server_id: UUID) -> Queue[ProgressData]:
        """Get or create log queue for a server."""
        if server_id not in self._queues:
            self._queues[server_id] = Queue()

        return self._queues[server_id]

    async def start_creation(
        self, server_id: UUID, config: ServerConfig, image_name: str
    ) -> Result[Task[None], ServerCreationError]:
        """Start async creation process for a server and returns it's task."""

        if self.is_creating(server_id):
            return Err(ServerCreationError("Server already being created"))

        queue = self.get_or_create_queue(server_id)

        async def progress(msg: ProgressData) -> None:
            await queue.put(msg)
            await event_bus.emit(creation_progress_ev, {"server_id": server_id, **msg})

        await event_bus.emit(
            creation_started_ev, {"server_id": server_id, "name": config.name}
        )

        task = asyncio.create_task(
            self._run_creation(server_id, config, image_name, progress)
        )
        self._tasks[server_id] = task
        task.add_done_callback(
            lambda completed_task: self._cleanup_on_done(server_id, completed_task)
        )

        return Ok(task)

    def _cleanup_on_done(self, server_id: UUID, task: Task[None]) -> None:
        """Remove tracking structures after task completes / is cancelled."""
        _ = self._background_logs.pop(server_id, None)
        _ = self._tasks.pop(server_id, None)

        if task.cancelled():
            return

        error = task.exception()
        if error is not None:
            logger.error(
                "Server creation task failed",
                exc_info=error,
                extra={"exception_location": exception_location(Exception(error))},
            )

    async def _handle_creation_failed(
        self, server_id: UUID, container: Container | None
    ) -> None:

        try:
            with self._session_factory() as db:
                server: Server | None = db.get(Server, server_id)
                if not server:
                    return

                if container and container.id and get_config().CLEAN_FAILED_CONTAINERS:
                    profile_host = Path(get_directories().DS_PROFILES_DIR / server.name)

                    import shutil

                    shutil.rmtree(profile_host, ignore_errors=True)

                    await self.docker.remove_container_by_id(container.id, volumes=True)

                if get_config().CLEAN_FAILED_CONTAINERS:
                    db.delete(server)
                else:
                    self._update_server_status_in_session(
                        server, ServerStatusEnum.EXITED
                    )
                db.commit()

        except Exception as e:
            logger.exception(
                "Error handling failed server creation",
                exc_info=e,
                extra={"exception_location": exception_location(e)},
            )

    def _update_server_status_in_session(
        self, model: Server, status: ServerStatusEnum
    ) -> None:
        model.serverConfigData = model.serverConfigData.model_copy(
            update={"status": status}
        )

    def _update_server_status(self, server_id: UUID, status: ServerStatusEnum) -> None:
        with self._session_factory() as db:
            model: Server | None = db.get(Server, server_id)
            if not model:
                raise ServerNotFoundError(str(server_id))

            self._update_server_status_in_session(model, status)
            db.commit()

    async def _run_creation(
        self,
        server_id: UUID,
        config: ServerConfig,
        image_name: str,
        progress: OnProgressCb,
    ) -> None:
        await progress(
            {
                "phase": "manager",
                "step": "start",
                "message": f"Starting creation of server '{config.name}'",
            }
        )

        container: Container | None = None
        try:
            profile_host = Path(get_directories().DS_PROFILES_DIR / config.name)

            # ensure profile path exists before volume creation
            profile_host.mkdir(parents=True, exist_ok=True)

            profile_config = profile_host / "config.json"

            import json

            profile_config.write_text(
                json.dumps(config.reforger_config, skipkeys=True, indent=4),
                encoding="utf-8",
            )

            container = await self.docker.create_server_container(
                image_name, config, progress
            )
            container_id = container.id
            if not container_id:
                raise ServerCreationError(
                    "Docker returned a container without an ID",
                    str(server_id),
                    "manager",
                )

            # reload container state to set new status
            container.reload()
            self._update_server_status(server_id, ServerStatusEnum(container.status))

            # import AgentClient and ask to start server
            from arservercontroller.services.agent_client import agent_connection

            async with agent_connection(
                self.docker, container_id, config.name, float(60 * 3)
            ) as agent:
                try:
                    await progress(
                        {
                            "phase": "manager",
                            "step": "agent_start",
                            "message": f"Calling agent /start inside container ({container_id})",
                        }
                    )

                    # call agent /start with launch options
                    agent_res = await agent.start_server(
                        make_command_line(
                            config.name,
                            config.bind_port,
                            config.a2s_port,
                            config.command_line,
                        )
                    )

                    await progress(
                        {
                            "phase": "manager",
                            "step": "agent_started",
                            "message": f"Agent started server process with PID {agent_res.get('pid')}",
                        }
                    )

                except AgentHTTPError as e:
                    await progress(
                        {
                            "phase": "manager",
                            "step": "agent_error",
                            "message": f"Failed to start server via agent: {e!s}",
                            "error": "true",
                        }
                    )
                    raise

            with self._session_factory() as db:
                server: Server | None = db.get(Server, server_id)
                if not server or not server.serverConfigData:
                    raise ServerNotFoundError(str(server_id))

                server.serverConfigData = server.serverConfigData.model_copy(
                    update={"container_id": container.id}
                )
                db.commit()

            await progress(
                {
                    "phase": "manager",
                    "step": "success",
                    "message": "Server creation completed successfully",
                    "final": "true",
                }
            )

            await event_bus.emit(
                creation_completed_ev,
                {"server_id": server_id, "container_id": container.id},
            )

        except CancelledError:
            await progress(
                {
                    "phase": "manager",
                    "step": "cancel",
                    "message": "Creation cancelled by user",
                    "final": "true",
                }
            )

            await event_bus.emit(creation_cancelled_ev, {"server_id": server_id})
            await self._handle_creation_failed(server_id, container)
            raise

        except Exception as exc:
            await progress(
                {
                    "phase": "manager",
                    "step": "error",
                    "message": f"Unexpected error during creation: {exc!s}",
                    "error": "true",
                    "final": "true",
                }
            )

            await event_bus.emit(
                creation_failed_ev, {"server_id": server_id, "error": str(exc)}
            )
            await self._handle_creation_failed(server_id, container)
            raise

    def cancel_creation(self, server_id: UUID) -> bool:
        task = self._tasks.get(server_id)
        if task is None or task.done():
            return False

        return task.cancel()

    async def stream_logs(self, server_id: UUID, websocket: WebSocket) -> None:
        """Stream logs to WebSocket until queue is closed or client disconnects."""
        queue = self.get_or_create_queue(server_id)

        try:
            while True:
                msg = await queue.get()
                await websocket.send_json(msg)
                if msg.get("final"):
                    break
        finally:
            self._queues.pop(server_id, None)


_server_creation_manager: ServerCreationManager | None = None


def get_server_creation_manager(
    docker_manager: DockerContainerManagerDep,
) -> ServerCreationManager:
    global _server_creation_manager
    if _server_creation_manager is None:
        _server_creation_manager = ServerCreationManager(docker_manager)

    return _server_creation_manager


type ServerCreationManagerDep = Annotated[
    ServerCreationManager, Depends(get_server_creation_manager)
]
