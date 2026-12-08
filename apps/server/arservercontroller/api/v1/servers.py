import asyncio
import uuid
from asyncio import Queue
from collections.abc import AsyncIterable
from typing import Any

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

from arservercontroller.constants import ServerStatusEnum
from arservercontroller.core.errors import AppError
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

server_router = APIRouter(prefix="/servers", tags=["server"])


@server_router.get("/")
async def get_servers(
    server_controller: ServerControllerDep, offset: int = 0, limit: int = 5
) -> ServersOut:
    servers = server_controller.get_servers(offset, limit)
    servers_out = [ServerOut.model_validate(server) for server in servers]
    return ServersOut(data=servers_out, count=len(servers_out))


@server_router.post("/", status_code=status.HTTP_201_CREATED)
async def add_server(
    server_config: ServerConfigCreate, server_controller: ServerControllerDep
) -> ServerConfig:
    server_id = uuid.uuid4()

    config_dict = server_config.model_dump()
    config_dict.update({"id": server_id, "container_id": ""})
    server_config_data = ServerConfig.model_validate(config_dict)

    out_db = Server(id=server_id, name=server_config.name)
    out_db.serverConfigData = server_config_data

    result = await server_controller.add_server(out_db)
    if result.is_err():
        raise result.error()

    return result.value()


@server_router.post("/{server_id}/cancel")
async def cancel_server_creation(
    server_id: UUID4, server_controller: ServerControllerDep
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
    websocket: WebSocket, server_id: UUID4, creation_manager: ServerCreationManagerDep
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
            except WebSocketDisconnect, RuntimeError:
                pass


@server_router.patch("/{server_id}")
async def update_server(
    server_id: UUID4,
    new_server: ServerConfigUpdate,
    server_controller: ServerControllerDep,
) -> ServerOut:
    result = await server_controller.update_server(server_id, new_server)
    if result.is_err():
        raise result.error()

    return ServerOut.model_validate(
        server_controller.get_server_by_id(server_id).value()
    )


@server_router.delete("/{server_id}")
async def delete_server(
    server_id: UUID4, server_controller: ServerControllerDep, force: bool = False
) -> None:
    result = await server_controller.remove_server(server_id, force)
    if result.is_err():
        raise result.error()


@server_router.post("/{server_id}/start")
async def start_server(
    server_id: UUID4, server_controller: ServerControllerDep
) -> None:
    result = await server_controller.start(server_id)
    if result.is_err():
        raise result.error()


@server_router.post("/{server_id}/stop")
async def stop_server(server_id: UUID4, server_controller: ServerControllerDep) -> None:
    result = await server_controller.stop(server_id)
    if result.is_err():
        raise result.error()


@server_router.post("/{server_id}/restart")
async def restart_server(
    server_id: UUID4,
    server_controller: ServerControllerDep,
) -> None:
    result = await server_controller.restart(server_id)
    if result.is_err():
        raise result.error()


@server_router.post("/{server_id}/config")
async def reload_config(
    server_id: UUID4,
    reforger_config: dict[str, Any],
    server_controller: ServerControllerDep,
):
    result = await server_controller.reload_config(server_id, reforger_config)
    if result.is_err():
        raise result.error()


@server_router.get("/status/")
async def server_process_status(
    server_id: UUID4, server_controller: ServerControllerDep
) -> ServerStatusOut:
    server_result = server_controller.get_server_by_id(server_id)
    if server_result.is_err():
        raise server_result.error()

    container_result = server_controller.docker_manager.container_status(
        server_result.value().serverConfigData.container_id
    )
    if container_result.is_err():
        raise container_result.error()

    container = ServerStatusEnum(container_result.value())

    uptime = server_controller.get_server_uptime_s(server_id)

    has_exited = container == ServerStatusEnum.EXITED
    agent = (
        ServerStatusEnum.RUNNING
        if not has_exited and await server_controller.is_agent_running(server_id)
        else ServerStatusEnum.EXITED
    )

    reforger = ReforgerProcessStatusOut(
        pid=await server_controller.get_reforger_pid(server_id),
        status=(
            ServerStatusEnum.RUNNING
            if not has_exited
            and await server_controller.is_reforger_process_running(server_id)
            else ServerStatusEnum.EXITED
        ),
    )

    return ServerStatusOut(
        container=container, reforger=reforger, agent=agent, uptime_s=uptime
    )


@server_router.get("/{server_id}/logs/stream", response_class=EventSourceResponse)
async def stream_logs(
    request: Request,
    server_id: UUID4,
    server_controller: ServerControllerDep,
    limit: int = 100,
    follow: bool = True,
) -> AsyncIterable[ServerSentEvent]:
    queue: Queue[str | None] = Queue()

    async def producer() -> None:
        try:
            await server_controller.stream_reforger_logs(
                server_id, queue, limit, follow
            )

        except AppError as e:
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

            splitted = line.split(" ")
            if splitted[0] == "[error]":
                line = " ".join(splitted[1:])
                yield ServerSentEvent(raw_data=line, event="error")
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
    server_controller: ServerControllerDep,
    tail: int = 100,
    follow: bool = True,
    show_timestamp: bool = False,
) -> AsyncIterable[ServerSentEvent]:
    queue: Queue[dict[str, Any] | None] = Queue()

    async def on_log(data: dict[str, Any]) -> None:
        if await request.is_disconnected():
            return
        await queue.put(data)

    task = asyncio.create_task(
        server_controller.stream_container_logs(
            server_id, queue, on_log, tail, follow, show_timestamp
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
