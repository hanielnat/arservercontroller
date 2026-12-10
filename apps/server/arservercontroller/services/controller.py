import json
import os
from asyncio import Queue
from pathlib import Path
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import Depends

from arservercontroller.api.dependencies import DbSessionDep, DockerClientDep
from arservercontroller.constants import RECREATE_FIELDS, ServerStatusEnum
from arservercontroller.core.config import get_config, get_directories
from arservercontroller.core.errors import (
    AgentHTTPError,
    AppError,
    ContainerIdUndefinedError,
    ContainerNameAlreadyUsedError,
    ContainerNotFoundError,
    ContainerNotRunningError,
    ContainerPortAlreadyUsedError,
    ServerCreationError,
    ServerNotFoundError,
)
from arservercontroller.db.models.server import Server
from arservercontroller.schemas.server_config import ServerConfig, ServerConfigUpdate
from arservercontroller.services.agent_client import agent_connection
from arservercontroller.services.creation_manager import ServerCreationManagerDep
from arservercontroller.services.docker import DockerContainerManagerDep, OnProgressCb
from arservercontroller.services.logger import get_logger
from arservercontroller.utils.errors import Err, Ok, Result
from arservercontroller.utils.servers import make_command_line

logger = get_logger(__name__)

type ControllerResult = Result[bool, AppError]
type ServerRef = UUID | Server


class ServerController:
    def __init__(
        self,
        db: DbSessionDep,
        docker_client: DockerClientDep,
        docker_manager: DockerContainerManagerDep,
        creation_manager: ServerCreationManagerDep,
    ) -> None:
        self._db = db
        self._docker = docker_client
        self.docker_manager = docker_manager
        self.creation_manager = creation_manager

    def _remove_server_data(self, server_id: UUID) -> None:
        model_result = self.get_server_by_id(server_id)
        if model_result.is_err():
            return

        model = model_result.value()
        server_profile = get_directories().DS_PROFILES_DIR / f"{model.name}"

        import shutil

        shutil.rmtree(server_profile, ignore_errors=True)

        self._db.delete(model)
        self._db.commit()

    def container_exists(self, container_id: str) -> bool:
        return self.docker_manager.container_exists(container_id)

    def _get_model(self, server: ServerRef) -> Result[Server, ServerNotFoundError]:
        if isinstance(server, Server):
            return Ok(server)

        return self.get_server_by_id(server)

    async def _get_reforger_process_status(
        self, server: ServerRef
    ) -> tuple[int | None, bool]:
        result: tuple[int | None, bool] = (None, False)

        model_result = self._get_model(server)
        if model_result.is_err():
            return result

        model = model_result.value()

        if not self.is_server_running(server):
            return result

        container_id = model.serverConfigData.container_id
        if not container_id:
            return result

        async with agent_connection(
            self.docker_manager, container_id, model.name
        ) as agent:
            reforger_status = await agent.get_status()
            pid: int | None = reforger_status["pid"]
            running: bool = reforger_status["running"]

            result = (pid, running)
            return result

    def get_servers(self, offset: int = 0, limit: int = 5) -> list[Server]:
        return self._db.query(Server).offset(offset).limit(limit).all()

    def get_server_by_id(self, server_id: UUID) -> Result[Server, ServerNotFoundError]:
        model = self._db.get(Server, server_id)
        if not model:
            return Err(ServerNotFoundError(str(server_id)))

        return Ok(model)

    def is_container_name_already_used(
        self, name: str, exclude_server_id: UUID | None = None
    ) -> bool:
        query = self._db.query(Server).filter(Server.name == name)
        if exclude_server_id is not None:
            query = query.filter(Server.id != exclude_server_id)
        return query.first() is not None

    def is_server_running(self, server: ServerRef) -> bool:
        result: bool = False

        model_result = self._get_model(server)
        if model_result.is_err():
            return result
        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not self.container_exists(container_id):
            return result

        if (
            self.docker_manager.is_container_running(container_id)
            and model.serverConfigData.status == ServerStatusEnum.RUNNING
        ):
            result = True

        return result

    async def is_agent_running(self, server: ServerRef) -> bool:
        result: bool = False

        if not self.is_server_running(server):
            return result

        model_result = self._get_model(server)
        if model_result.is_err():
            return result

        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not self.container_exists(container_id):
            return result

        async with agent_connection(
            self.docker_manager, container_id, model.name
        ) as agent:
            result = await agent.is_ready()
            return result

    async def is_reforger_process_running(self, server: ServerRef) -> bool:
        pid, running = await self._get_reforger_process_status(server)
        return running and (pid is not None and pid > 0)

    def get_server_uptime_s(self, server: ServerRef) -> int:
        model_result = self._get_model(server)
        if model_result.is_err():
            return 0

        return self.docker_manager.get_container_uptime_s(
            model_result.value().serverConfigData.container_id
        )

    async def get_reforger_pid(self, server: ServerRef) -> int | None:
        pid, _ = await self._get_reforger_process_status(server)
        return pid

    async def add_server(self, server: Server) -> Result[ServerConfig, AppError]:
        if not server.serverConfigData:
            return Err(ServerCreationError("server config data is None"))

        config: ServerConfig = server.serverConfigData

        if self.is_container_name_already_used(server.name):
            return Err(ContainerNameAlreadyUsedError(server.name))

        if self.docker_manager.container_exists(server.name):
            return Err(
                AppError(
                    "There is already a container using that name, try deleting it."
                )
            )

        servers = self._db.query(Server).filter(Server.id != server.id).all()

        requested_ports = {
            "bindPort": config.bind_port,
            "a2sPort": config.a2s_port,
            "rconPort": config.rcon_port,
        }
        requested_ports.update(
            {
                f"extraPorts[{port_type}]": port
                for port_type, port in config.extra_ports or []
            }
        )

        for port_type, port in requested_ports.items():
            if port is not None and list(requested_ports.values()).count(port) > 1:
                return Err(ContainerPortAlreadyUsedError(port_type, port))

        for existing in servers:
            existing_config = existing.serverConfigData
            existing_ports = {
                "bindPort": existing_config.bind_port,
                "a2sPort": existing_config.a2s_port,
                "rconPort": existing_config.rcon_port,
            }
            existing_ports.update(
                {
                    f"extraPorts[{port_type}]": port
                    for port_type, port in existing_config.extra_ports or []
                }
            )

            for port_type, port in requested_ports.items():
                if port is not None and port in existing_ports.values():
                    return Err(ContainerPortAlreadyUsedError(port_type, port))

        self._db.add(server)
        self._db.commit()
        self._db.refresh(server)

        creation_result = await self.creation_manager.start_creation(
            server.id, config, get_config().CONTAINER_IMAGE_NAME
        )
        if creation_result.is_err():
            return Err(creation_result.error())

        logger.info(f"Server creation started for '{config.name}' (id: '{server.id}')")

        out_server = ServerConfig.model_validate(obj=server.serverConfigData)
        return Ok(out_server)

    async def remove_server(
        self, server: ServerRef, force: bool
    ) -> Result[bool, AppError]:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()
        server_id = model.id

        container_id = model.serverConfigData.container_id
        if not force and not container_id:
            return Err(ContainerIdUndefinedError())

        stop_result = await self.stop(model)
        if stop_result.is_err() and not force:
            return Err(stop_result.error())

        logger.info(f"Removing container (id='{container_id}')")
        await self.docker_manager.remove_container_by_id(container_id, force, force)
        logger.info("Container removed")

        self._remove_server_data(server_id)
        logger.info(f"Server removed (id='{model.id}')")
        return Ok(True)

    async def cancel_creation(self, server_id: UUID) -> bool:
        cancelled = self.creation_manager.cancel_creation(server_id)
        if cancelled:
            logger.info(f"Creation cancelled for server id '{server_id}'")

        return cancelled

    def _needs_recreate(self, old: ServerConfig, update: dict[str, Any]) -> bool:
        for field in RECREATE_FIELDS:
            if field not in update:
                continue

            if getattr(old, field) != update[field]:
                return True

        return False

    async def update_server(
        self, server: ServerRef, new_server: ServerConfigUpdate
    ) -> Result[bool, AppError]:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()
        server_id = model.id
        current = model.serverConfigData
        update_data = new_server.model_dump(
            exclude_unset=True, exclude={"container_id"}
        )
        if "reforger_config" in new_server.model_fields_set:
            update_data["reforger_config"] = new_server.reforger_config
        updated = current.model_copy(update=update_data)
        current_name = model.serverConfigData.name
        updated_name = str(update_data.get("name", current_name))
        name_changed = current_name != updated_name
        recreate = self._needs_recreate(current, update_data)
        was_running = self.is_server_running(server_id)

        container_id = current.container_id
        if not self.container_exists(container_id):
            return Err(ContainerNotFoundError(container_id))

        if name_changed and self.is_container_name_already_used(
            updated_name, server_id
        ):
            return Err(ContainerNameAlreadyUsedError(updated_name))

        if recreate:
            if was_running:
                stop_result = await self.stop(model)
                if stop_result.is_err():
                    return Err(stop_result.error())

            await self.docker_manager.remove_container_by_id(container_id, True, True)

            if name_changed:
                profiles = Path(get_directories().DS_PROFILES_DIR)
                current_profile = profiles / current_name
                new_profile = profiles / updated_name

                if current_profile.exists():
                    current_profile.rename(new_profile)

            model.name = updated.name
            model.serverConfigData = updated.model_copy(update={"container_id": ""})

            self._db.commit()
            self._db.refresh(model)

            creation_result = await self.creation_manager.start_creation(
                model.id, model.serverConfigData, get_config().CONTAINER_IMAGE_NAME
            )
            if creation_result.is_err():
                return Err(creation_result.error())

            return Ok(True)

        model.name = updated.name
        model.serverConfigData = updated

        soft_reload_fields = {"command_line", "reforger_config"}
        if soft_reload_fields & update_data.keys():
            reload_result = await self.reload_config(
                model,
                update_data.get(
                    "reforger_config", model.serverConfigData.reforger_config
                ),
            )

            if reload_result.is_err():
                return Err(reload_result.error())

        self._db.commit()
        self._db.refresh(model)
        return Ok(True)

    async def reload_config(
        self, server: ServerRef, config: dict[str, Any]
    ) -> ControllerResult:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not self.container_exists(container_id):
            return Err(ContainerNotFoundError(container_id))

        # write the config file if the server is not running
        if not self.is_server_running(server):
            profile = get_directories().DS_PROFILES_DIR / model.serverConfigData.name
            config_host = profile / "config.json"

            if not config_host.exists():
                return Err(
                    AppError(
                        f"Server config file does not exists (serverId='{model.id}', config='{config_host!s}')"
                    )
                )

            config_str = json.dumps(config, skipkeys=True, indent=4)
            written = config_host.write_text(config_str, encoding="utf-8")
            if written != len(config_str):
                return Err(
                    AppError(
                        f"Incomplete config write (serverId='{model.id}', config='{config_host!s}')"
                    )
                )

            try:
                self._write_agent_launch_state(model, profile)
            except AppError as e:
                return Err(e)

            logger.info(f"Server config written to '{config_host!s}'")
            return Ok(True)

        # create an agent and ask to reload the server with new config and launch options
        async with agent_connection(
            self.docker_manager, container_id, model.name
        ) as agent:
            config_path = f"/home/{model.serverConfigData.name}/config.json"
            command_line = make_command_line(
                model.serverConfigData.name,
                model.serverConfigData.bind_port,
                model.serverConfigData.a2s_port,
                model.serverConfigData.command_line,
            )

            result = await agent.reload_config(command_line, config_path, config)

            logger.info(
                f"Server config reloaded (server_id='{model.id}', result='{json.dumps(result)}')"
            )
            return Ok(True)

    def _write_agent_launch_state(self, model: Server, profile: Path) -> None:
        state_path = profile / "agent-state.json"
        temporary_path: Path | None = None

        try:
            if state_path.exists():
                state = json.loads(state_path.read_text(encoding="utf-8"))
                if not isinstance(state, dict) or not isinstance(
                    state.get("desired_running"), bool
                ):
                    raise ValueError("agent state has no valid desired_running value")
                desired_running = state["desired_running"]
            else:
                desired_running = False

            server_config = model.serverConfigData
            launch_options = make_command_line(
                server_config.name,
                server_config.bind_port,
                server_config.a2s_port,
                server_config.command_line,
            )
            temporary_path = state_path.with_suffix(f".{uuid4().hex}.tmp")
            with temporary_path.open("w", encoding="utf-8") as state_file:
                json.dump(
                    {
                        "launch_options": launch_options,
                        "desired_running": desired_running,
                    },
                    state_file,
                )
                state_file.flush()
                os.fsync(state_file.fileno())
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, state_path)
        except (OSError, json.JSONDecodeError, ValueError) as e:
            raise AppError(
                f"Could not update agent launch state at '{state_path}': {e}"
            ) from e
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink(missing_ok=True)
                except OSError as e:
                    logger.warning(
                        f"Could not remove temporary agent state file "
                        f"'{temporary_path}': {e}"
                    )

    async def stream_reforger_logs(
        self, server: ServerRef, queue: Queue[str | None], limit: int, follow: bool
    ) -> None:
        model_result = self._get_model(server)
        if model_result.is_err():
            raise model_result.error()

        if not self.is_server_running(server):
            raise ContainerNotRunningError()

        model = model_result.value()
        async with agent_connection(
            self.docker_manager, model.serverConfigData.container_id, model.name
        ) as agent:
            async for i in agent.stream_logs(limit, follow):
                await queue.put(i)

    async def stream_container_logs(
        self,
        server: ServerRef,
        queue: Queue[dict[str, Any] | None],
        on_log: OnProgressCb,
        tail: int,
        follow: bool,
        show_timestamp: bool,
    ) -> None:
        model_result = self._get_model(server)
        if model_result.is_err():
            raise model_result.error()

        model = model_result.value()
        try:
            if not self.is_server_running(server):
                raise ContainerNotRunningError()

            container = self._docker.containers.get(model.serverConfigData.container_id)
            await self.docker_manager.stream_container_logs(
                container,
                on_log=on_log,
                tail=tail,
                follow=follow,
                show_timestamp=show_timestamp,
            )

        except AppError as e:
            await queue.put({"error": True, "message": str(e)})

        finally:
            await queue.put(None)  # sentinel

    async def start(self, server: ServerRef) -> ControllerResult:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not container_id:
            return Err(ContainerIdUndefinedError())

        if not self.docker_manager.is_container_running(container_id):
            logger.info(f"Starting container of Server '{model.id}'")
            started = await self.docker_manager.start_container(container_id)
            if started.is_err():
                raise started.error()

        async with agent_connection(
            self.docker_manager, container_id, model.name
        ) as agent:
            await agent.start_server(
                make_command_line(
                    model.serverConfigData.name,
                    model.serverConfigData.bind_port,
                    model.serverConfigData.a2s_port,
                    model.serverConfigData.command_line,
                )
            )

        container_status = self.docker_manager.container_status(container_id)
        if container_status.is_err():
            raise container_status.error()

        model.serverConfigData = model.serverConfigData.model_copy(
            update={"status": container_status.value()}
        )
        self._db.commit()
        logger.info(f"Container started of server '{model.id}'")
        return Ok(True)

    async def stop(self, server: ServerRef) -> ControllerResult:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not container_id:
            return Err(ContainerIdUndefinedError())

        if not self.docker_manager.is_container_running(container_id):
            return Err(ContainerNotRunningError())

        logger.info(f"Stopping container of server '{model.id}'")
        async with agent_connection(
            self.docker_manager, container_id, model.name
        ) as agent:
            try:
                await agent.stop_server()
            except AgentHTTPError as e:
                if e.response.status_code != 400:
                    raise

        stopped = await self.docker_manager.stop_container(container_id)
        if stopped.is_err():
            raise stopped.error()

        container_status = self.docker_manager.container_status(container_id)
        if container_status.is_err():
            raise container_status.error()

        model.serverConfigData = model.serverConfigData.model_copy(
            update={"status": container_status.value()}
        )
        self._db.commit()
        logger.info(f"Container of server '{model.id}' stopped.")
        return Ok(True)

    async def restart(self, server: ServerRef) -> ControllerResult:
        model_result = self._get_model(server)
        if model_result.is_err():
            return Err(model_result.error())

        model = model_result.value()

        container_id = model.serverConfigData.container_id
        if not container_id:
            return Err(ContainerIdUndefinedError())

        container_restart_attempted = False
        try:
            logger.info(f"Restarting container of Server '{model.id}'")

            async with agent_connection(
                self.docker_manager, container_id, model.name
            ) as agent:
                await agent.stop_server()

            container_restart_attempted = True
            restarted = await self.docker_manager.restart_container(container_id)
            if restarted.is_err():
                raise restarted.error()

            container_status = self.docker_manager.container_status(container_id)
            if container_status.is_err():
                raise container_status.error()

            model.serverConfigData = model.serverConfigData.model_copy(
                update={"status": container_status.value()}
            )

            async with agent_connection(
                self.docker_manager, container_id, model.name
            ) as agent:
                await agent.start_server(
                    make_command_line(
                        model.serverConfigData.name,
                        model.serverConfigData.bind_port,
                        model.serverConfigData.a2s_port,
                        model.serverConfigData.command_line,
                    )
                )

            container_status = self.docker_manager.container_status(container_id)
            if container_status.is_err():
                raise container_status.error()

            model.serverConfigData = model.serverConfigData.model_copy(
                update={"status": container_status.value()}
            )
            self._db.refresh(model)
            self._db.commit()

            logger.info(f"Container of Server '{container_id[:12]}...' restarted.")
            return Ok(True)

        except Exception:
            if container_restart_attempted:
                await self.docker_manager.stop_container(container_id)
            raise


def get_server_controller(
    db: DbSessionDep,
    docker_client: DockerClientDep,
    docker_manager: DockerContainerManagerDep,
    creation_manager: ServerCreationManagerDep,
) -> ServerController:
    return ServerController(db, docker_client, docker_manager, creation_manager)


type ServerControllerDep = Annotated[ServerController, Depends(get_server_controller)]
