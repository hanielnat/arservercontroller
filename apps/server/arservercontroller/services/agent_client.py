import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Any

import httpx

from arservercontroller.core.config import get_config
from arservercontroller.core.errors import AgentError, AgentHTTPError
from arservercontroller.services.docker import DockerContainerManagerDep
from arservercontroller.services.logger import get_logger

logger = get_logger(__name__)

SERVER_OPERATION_TIMEOUT = 1860.0
AGENT_READY_RETRY_INTERVAL = 0.5


class AgentClient:
    """HTTP client to communicate with the agent sidecar inside the container."""

    def __init__(
        self,
        container_ip: str,
        container_name: str | None = None,
        timeout: float = 30.0,
    ):
        config = get_config()
        container_name = container_name or container_ip
        self.base_url = config.AGENT_URL_TEMPLATE.format(
            container_ip=container_ip,
            container_name=container_name,
        )
        headers = {}
        if config.AGENT_HOST_TEMPLATE:
            headers["Host"] = config.AGENT_HOST_TEMPLATE.format(
                container_ip=container_ip,
                container_name=container_name,
            )
        self.client = httpx.AsyncClient(
            base_url=self.base_url, timeout=timeout, headers=headers
        )

    def _raise_for_status(self, response: httpx.Response) -> None:
        try:
            response.raise_for_status()
        except httpx.HTTPStatusError as e:
            raise AgentHTTPError(
                f"{e}; response body: {response.text}", e.request, response
            ) from e

    async def close(self) -> None:
        await self.client.aclose()

    async def is_ready(self) -> bool:
        response = await self.client.get("/health")
        return response.status_code == HTTPStatus.OK

    async def start_server(self, launch_options: list[str]) -> dict[str, Any]:
        """Calls /start endpoint to launch game server using pre-mounted config."""
        url = "/start"

        logger.debug(
            f"Calling agent /start at {self.base_url} with options: {launch_options}"
        )
        response = await self.client.post(
            url, json=launch_options, timeout=SERVER_OPERATION_TIMEOUT
        )
        self._raise_for_status(response)
        return response.json()

    async def stop_server(self) -> dict[str, Any]:
        """Calls /stop endpoint to cleanly stop the game process."""
        url = "/stop"
        logger.debug(f"Calling agent /stop at {self.base_url}")
        response = await self.client.post(url, timeout=SERVER_OPERATION_TIMEOUT)
        self._raise_for_status(response)
        return response.json()

    async def reload_config(
        self, launch_options: list[str], config_path: str, config: dict[str, Any]
    ) -> dict[str, Any]:
        """Calls /stop and /start endpoint to write new config and restart the game process."""
        url = "/reload"

        payload = {
            "launch_options": launch_options,
            "config_path": config_path,
            "config": config,
        }

        import json

        logger.debug(
            f"Calling agent /reload at {self.base_url} with payload: {json.dumps(payload)}"
        )

        response = await self.client.post(
            url, json=payload, timeout=SERVER_OPERATION_TIMEOUT
        )
        self._raise_for_status(response)
        return response.json()

    async def get_status(self) -> dict[str, Any]:
        """Calls /status endpoint to get process state and PID."""
        url = "/status"
        response = await self.client.get(url)
        self._raise_for_status(response)
        return response.json()

    async def stream_logs(self, limit: int, follow: bool) -> AsyncIterator[str]:
        """Calls /logs/stream endpoint to get logs from a running reforger server process via SSE."""
        url = "/logs/stream"

        logger.debug(
            f"Calling agent /logs/stream at {self.base_url} with params: limit={limit} follow={follow}"
        )

        params = {"limit": limit, "follow": str(follow).lower()}
        async with self.client.stream("GET", url, params=params) as stream:
            event_type = "log"
            data_lines: list[str] = []

            async for raw in stream.aiter_lines():
                line = raw.rstrip("\r")

                # end of a SSE event
                if line == "":
                    if data_lines:
                        payload = "\n".join(data_lines)

                        if event_type == "log":
                            yield payload

                        data_lines.clear()
                        event_type = "log"

                    continue

                # comment / keep-alive
                if line.startswith(":"):
                    continue

                if line.startswith("event:"):
                    event_type = line[6:].strip()
                    continue

                if line.startswith("data:"):
                    data_lines.append(line[5:].lstrip())
                    continue

                # default case
                data_lines.append(line)


def connect_to_agent(
    docker_manager: DockerContainerManagerDep,
    container_id: str,
    container_name: str | None = None,
    timeout: float = 30.0,
) -> AgentClient:
    ip_result = docker_manager.get_container_network_ip(container_id)
    if ip_result.is_err():
        raise AgentError(f"Container IP retrieval failed: {ip_result.error()!s}")

    ip_address: str = ip_result.value()
    return AgentClient(ip_address, container_name, timeout)


@asynccontextmanager
async def agent_connection(
    docker_manager: DockerContainerManagerDep,
    container_id: str,
    container_name: str | None = None,
    timeout: float = 30.0,
) -> AsyncGenerator[AgentClient]:
    agent: AgentClient | None = None
    try:
        agent = connect_to_agent(docker_manager, container_id, container_name, timeout)
        deadline = asyncio.get_running_loop().time() + timeout
        while True:
            try:
                if not await agent.is_ready():
                    raise AgentError("Container agent is not ready")
                break
            except (httpx.ConnectError, httpx.ConnectTimeout) as e:
                remaining = deadline - asyncio.get_running_loop().time()
                if remaining <= 0:
                    raise AgentError(
                        f"Container agent did not become reachable within {timeout:g} seconds"
                    ) from e
                await asyncio.sleep(min(AGENT_READY_RETRY_INTERVAL, remaining))

        yield agent

    finally:
        if agent is not None:
            await agent.close()
