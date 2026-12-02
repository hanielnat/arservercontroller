import asyncio
import uuid
from asyncio import Queue
from collections.abc import AsyncIterable
from typing import Any

from docker.errors import NotFound
from fastapi import (
    APIRouter,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import UUID4
from starlette.websockets import WebSocketState

from arservercontroller.api.dependencies import DbSessionDep, DockerClientDep
from arservercontroller.constants import ServerStatusEnum
from arservercontroller.db.models.server import Server
from arservercontroller.schemas.server import (
    ReforgerProcessStatusOut,
    ServerOut,
    ServersOut,
    ServerStatusOut,
)
from arservercontroller.schemas.server_config import (
    ServerConfig,
    ServerConfigCreate,
    ServerConfigUpdate,
)
from arservercontroller.services.controller import ServerControllerDep
from arservercontroller.services.creation_manager import ServerCreationManagerDep
from arservercontroller.services.docker import DockerContainerManagerDep

server_router = APIRouter(prefix="/servers", tags=["server"])


def find_server_by_id(id: UUID4, db: DbSessionDep) -> Server:
    model = db.get(Server, id)
    if not model:
        raise HTTPException(404, "Server not found.")

    return model


def ensure_container_exists(model: Server, docker_client: DockerClientDep) -> None:
    container_id = model.serverConfigData.container_id
    not_found = HTTPException(status.HTTP_404_NOT_FOUND, "container not found")

    if len(container_id) > 0:
        try:
            _ = docker_client.containers.get(container_id)
            return

        except NotFound:
            raise not_found

    raise not_found


@server_router.get("/")
async def get_servers(db: DbSessionDep, offset: int = 0, limit: int = 10) -> ServersOut:
    servers = db.query(Server).offset(offset).limit(limit).all()
    servers_out = [ServerOut.model_validate(server) for server in servers]
    return ServersOut(data=servers_out, count=len(servers_out))


@server_router.post("/", status_code=status.HTTP_201_CREATED)
async def add_server(
    server_config: ServerConfigCreate,
    server_controller: ServerControllerDep,
) -> ServerConfig:
    server_id = uuid.uuid4()

    config_dict = server_config.model_dump()
    config_dict.update({"id": server_id, "container_id": ""})
    server_config_data = ServerConfig.model_validate(config_dict)

    out_db = Server(id=server_id, name=server_config.name)
    out_db.serverConfigData = server_config_data

    try:
        config = await server_controller.add_server(out_db)

    except Exception as err:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Failed to start server creation: {str(err)}",
        )

    return config


@server_router.post("/{server_id}/cancel")
async def cancel_server_creation(
    server_id: UUID4,
    server_controller: ServerControllerDep,
) -> dict[str, bool]:
    cancelled = await server_controller.cancel_creation(server_id)
    if not cancelled:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            "No active creation task found for this server",
        )

    return {"cancelled": True}


@server_router.websocket("/ws/{server_id}/creation")
async def websocket_server_creation_logs(
    websocket: WebSocket,
    server_id: UUID4,
    creation_manager: ServerCreationManagerDep,
) -> None:
    await websocket.accept()

    try:
        await creation_manager.stream_logs(server_id, websocket)

    except WebSocketDisconnect:
        pass

    finally:
        if websocket.application_state == WebSocketState.CONNECTED:
            try:
                await websocket.close()
            except (WebSocketDisconnect, RuntimeError):
                pass


@server_router.patch("/{server_id}")
async def update_server(
    server_id: UUID4,
    new_server: ServerConfigUpdate,
    server_controller: ServerControllerDep,
    db: DbSessionDep,
    docker_client: DockerClientDep,
) -> ServerOut:
    model = find_server_by_id(server_id, db)
    ensure_container_exists(model, docker_client)

    _, err = await server_controller.update_server(model, new_server)
    if err:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, err)

    return ServerOut.model_validate(model)


@server_router.delete("/{server_id}")
async def delete_server(
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    force: bool = False,
) -> None:
    model = find_server_by_id(server_id, db)

    result, err = await server_controller.remove_server(model, force)
    if not result:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Failed to delete server: {err}",
        )


@server_router.post("/{server_id}/start")
async def start_server(
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
) -> None:
    model = find_server_by_id(server_id, db)
    ensure_container_exists(model, docker_client)

    result, err = await server_controller.start(model)
    if not result:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"{err}")


@server_router.post("/{server_id}/stop")
async def stop_server(
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
) -> None:
    model = find_server_by_id(server_id, db)
    ensure_container_exists(model, docker_client)

    result, err = await server_controller.stop(model)
    if not result:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"{err}")


@server_router.post("/{server_id}/restart")
async def restart_server(
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
) -> None:
    model = find_server_by_id(server_id, db)
    ensure_container_exists(model, docker_client)

    result, err = await server_controller.restart(model)
    if not result:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"{err}")


@server_router.post("/{server_id}/config")
async def reload_config(
    server_id: UUID4,
    reforger_config: dict[str, Any],
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
):
    model = find_server_by_id(server_id, db)
    ensure_container_exists(model, docker_client)

    result, err = await server_controller.reload_config(model, reforger_config)

    if not result:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, f"{err}")


@server_router.get("/status/")
async def server_process_status(
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_manager: DockerContainerManagerDep,
) -> ServerStatusOut:
    model = find_server_by_id(server_id, db)

    container = (
        ServerStatusEnum.RUNNING
        if server_controller.is_server_running(model)
        else ServerStatusEnum.DEAD
    )

    uptime = docker_manager.get_container_uptime_s(model.serverConfigData.container_id)

    agent = (
        ServerStatusEnum.RUNNING
        if await server_controller.is_agent_running(model)
        else ServerStatusEnum.DEAD
    )

    reforger = ReforgerProcessStatusOut(
        pid=await server_controller.get_reforger_pid(model),
        status=(
            ServerStatusEnum.RUNNING
            if await server_controller.is_reforger_process_running(model)
            else ServerStatusEnum.DEAD
        ),
    )

    return ServerStatusOut(
        container=container, reforger=reforger, agent=agent, uptime_s=uptime
    )


@server_router.get("/{server_id}/logs/stream", response_class=EventSourceResponse)
async def stream_logs(
    request: Request,
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
    limit: int = 100,
    follow: bool = True,
) -> AsyncIterable[ServerSentEvent]:
    model = find_server_by_id(server_id, db)
    queue: Queue[str | None] = Queue()
    ensure_container_exists(model, docker_client)

    async def producer() -> None:
        try:
            await server_controller.stream_reforger_logs(model, queue, limit, follow)
        except Exception as e:
            await queue.put(f"[error] {e}")
        finally:
            await queue.put(None)  # sentinel

    task = asyncio.create_task(producer())

    try:
        while True:
            if await request.is_disconnected():
                break

            line = await queue.get()
            if line is None:
                break

            yield ServerSentEvent(raw_data=line, event="log")
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


@server_router.get(
    "/{server_id}/container/logs/stream", response_class=EventSourceResponse
)
async def stream_container_logs(
    request: Request,
    server_id: UUID4,
    db: DbSessionDep,
    server_controller: ServerControllerDep,
    docker_client: DockerClientDep,
    tail: int = 100,
    follow: bool = True,
    show_timestamp: bool = False,
) -> AsyncIterable[ServerSentEvent]:
    model = find_server_by_id(server_id, db)
    queue: Queue[dict[str, Any] | None] = Queue()
    ensure_container_exists(model, docker_client)

    async def on_log(data: dict[str, Any]) -> None:
        if await request.is_disconnected():
            return
        await queue.put(data)

    task = asyncio.create_task(
        server_controller.stream_container_logs(
            model, queue, on_log, tail, follow, show_timestamp
        )
    )

    try:
        while True:
            if await request.is_disconnected():
                break

            item = await queue.get()
            if item is None:
                break

            message = item.get("message", "")
            event_name = "error" if item.get("error") else "log"

            yield ServerSentEvent(
                raw_data=message,
                event=event_name,
            )
    finally:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
