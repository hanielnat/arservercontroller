import asyncio
import datetime
import json
import os
import re
import signal
import subprocess
from collections.abc import AsyncIterable, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from queue import Empty, Queue
from threading import Lock, Thread
from typing import Annotated, Any, TextIO
from urllib.request import Request as UrlRequest
from urllib.request import urlopen

from fastapi import APIRouter, Body, Depends, FastAPI, HTTPException, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent

from sidecar.logger_util import eprint, log_print


class AgentService:
    REFORGER_DIR: str = os.getenv("REFORGER_DIR") or "/reforger"
    REFORGER: str = os.getenv("REFORGER") or "/reforger/ArmaReforgerServer"
    STEAMCMD: str = os.getenv("STEAMCMD") or "/steamcmd/steamcmd.sh"
    REFORGER_APPID: str = os.getenv("REFORGER_APPID") or "1874900"
    AGENT_DEBUG: bool = int(os.getenv("AGENT_DEBUG") or "0") != 0
    MOCK_SUBPROCESS_CMD: str = (
        os.getenv("MOCK_SUBPROCESS_CMD") or "python src/sidecar/mock_subprogram.py"
    )

    def __init__(self):
        self.server_pid: int = -1
        self.server_proc: subprocess.Popen[str] | None = None
        self.profile_root: Path = Path(os.getenv("AGENT_PROFILE_ROOT") or "/home")
        self._state_path: Path | None = None
        self._launch_options: list[str] | None = None
        self._desired_running = False
        self._shutting_down = False
        self._reader_thread: Thread | None = None
        self._watcher_thread: Thread | None = None
        self._stdout_mutex: Lock = Lock()
        self._server_mutex: Lock = Lock()

        self._stdout_contents: list[str] = []
        self._stdout_wakeup: Queue[bool] = Queue()

    def start_server(self, server_launch_options: list[str]) -> dict[str, str | int]:
        state_path = self._get_state_path(server_launch_options)

        with self._server_mutex:
            return self._start_server_locked(
                server_launch_options, state_path, persist_desired_state=True
            )

    def _start_server_locked(
        self,
        server_launch_options: list[str],
        state_path: Path,
        persist_desired_state: bool,
    ) -> dict[str, str | int]:
        if self.server_proc is not None and self.server_proc.poll() is None:
            if self._launch_options == server_launch_options:
                return {"pid": self.server_pid, "status": "started"}
            raise HTTPException(400, "server already running with different options")

        if persist_desired_state:
            self._write_state(state_path, server_launch_options, True)
        self._state_path = state_path
        self._launch_options = server_launch_options.copy()
        self._desired_running = True
        if not self.AGENT_DEBUG:
            self._ensure_up_to_date()

        result = self._proc_open(server_launch_options)
        if not result:
            raise HTTPException(500, "subprocess failed to start properly")

        self.server_proc = result
        self.server_pid = result.pid

        with self._stdout_mutex:
            self._stdout_contents.clear()
        self._stdout_wakeup = Queue()

        self._start_stdout_reader()
        self._start_process_watcher(result)
        return {"pid": self.server_pid, "status": "started"}

    def _installed_build_id(self) -> str:
        manifest_path = (
            Path(self.REFORGER_DIR)
            / "steamapps"
            / f"appmanifest_{self.REFORGER_APPID}.acf"
        )
        try:
            manifest = manifest_path.read_text(encoding="utf-8")
        except OSError as e:
            raise RuntimeError(
                f"could not read installed Steam manifest '{manifest_path}': {e}"
            ) from e

        match = re.search(r'"buildid"\s+"(\d+)"', manifest)
        if not match:
            raise RuntimeError(
                f"installed Steam manifest has no BuildID: '{manifest_path}'"
            )
        return match.group(1)

    def _steamcmd_output(self, args: list[str], timeout: float) -> str:
        try:
            result = subprocess.run(
                [self.STEAMCMD, *args],
                cwd=self.REFORGER_DIR,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as e:
            raise RuntimeError(f"SteamCMD could not run: {e}") from e

        if result.returncode != 0:
            output = result.stdout[-2000:]
            raise RuntimeError(
                f"SteamCMD exited with code {result.returncode}: {output}"
            )
        return result.stdout

    def _steamcmd_build_id(self) -> str:
        output = self._steamcmd_output(
            [
                "+login",
                "anonymous",
                "+app_info_update",
                "1",
                "+app_info_print",
                self.REFORGER_APPID,
                "+quit",
            ],
            timeout=60.0,
        )
        branches_index = output.find('"branches"')
        if branches_index < 0:
            raise RuntimeError("SteamCMD app info did not include branch metadata")

        public_branch = re.search(
            r'"public"\s*\{([^}]*)\}', output[branches_index:], re.DOTALL
        )
        if public_branch is None:
            raise RuntimeError("SteamCMD app info did not include the public branch")

        build_id = re.search(r'"buildid"\s+"(\d+)"', public_branch.group(1))
        if build_id is None:
            raise RuntimeError(
                "SteamCMD public branch metadata did not include a BuildID"
            )
        return build_id.group(1)

    def _api_build_id(self) -> str:
        request = UrlRequest(
            f"https://api.steamcmd.net/v1/info/{self.REFORGER_APPID}",
            headers={"User-Agent": "ARServerController"},
        )
        with urlopen(request, timeout=5.0) as response:
            payload = json.loads(response.read().decode("utf-8"))

        if not isinstance(payload, dict):
            raise TypeError("SteamCMD API returned an invalid response")
        data = payload.get("data")
        app_data = data.get(self.REFORGER_APPID) if isinstance(data, dict) else None
        depots = app_data.get("depots") if isinstance(app_data, dict) else None
        branches = depots.get("branches") if isinstance(depots, dict) else None
        public_branch = branches.get("public") if isinstance(branches, dict) else None
        build_id = (
            public_branch.get("buildid") if isinstance(public_branch, dict) else None
        )
        if not isinstance(build_id, str) or not build_id.isdigit():
            raise ValueError("SteamCMD API response did not include the public BuildID")
        return build_id

    def _remote_build_id(self) -> str:
        try:
            return self._api_build_id()
        except (OSError, TypeError, ValueError) as api_error:
            api_error_message = str(api_error)
            log_print(
                f"SteamCMD API BuildID lookup failed ({api_error}); "
                "falling back to SteamCMD metadata"
            )

        try:
            return self._steamcmd_build_id()
        except RuntimeError as steamcmd_error:
            raise RuntimeError(
                f"SteamCMD API and metadata lookup failed: "
                f"API: {api_error_message}; SteamCMD: {steamcmd_error}"
            ) from steamcmd_error

    def _ensure_up_to_date(self) -> None:
        try:
            installed_build_id = self._installed_build_id()
            remote_build_id = self._remote_build_id()
        except RuntimeError as e:
            eprint(f"could not verify the Reforger BuildID: {e}")
            raise HTTPException(
                503, f"could not verify the Reforger BuildID: {e}"
            ) from e

        if installed_build_id == remote_build_id:
            log_print(f"Reforger is up to date (BuildID {installed_build_id})")
            return

        log_print(
            f"updating Reforger from BuildID {installed_build_id} to {remote_build_id}"
        )
        try:
            self._steamcmd_output(
                [
                    "+force_install_dir",
                    self.REFORGER_DIR,
                    "+login",
                    "anonymous",
                    "+app_update",
                    self.REFORGER_APPID,
                    "validate",
                    "+quit",
                ],
                timeout=1800.0,
            )
            updated_build_id = self._installed_build_id()
        except RuntimeError as e:
            eprint(f"Reforger update failed: {e}")
            raise HTTPException(503, f"Reforger update failed: {e}") from e

        if updated_build_id != remote_build_id:
            message = (
                f"SteamCMD update finished with BuildID {updated_build_id}, "
                f"expected {remote_build_id}"
            )
            eprint(message)
            raise HTTPException(503, message)
        log_print(f"Reforger updated to BuildID {updated_build_id}")

    def _get_state_path(self, server_launch_options: list[str]) -> Path:
        try:
            config_index = server_launch_options.index("-config")
            config_path = Path(server_launch_options[config_index + 1])
        except (ValueError, IndexError) as e:
            raise HTTPException(
                400, "launch options must include an absolute -config path"
            ) from e

        if not config_path.is_absolute():
            raise HTTPException(
                400, "launch options must include an absolute -config path"
            )

        return config_path.with_name("agent-state.json")

    def _write_state(
        self, state_path: Path, launch_options: list[str], desired_running: bool
    ) -> None:
        temporary_path = state_path.with_suffix(f"{state_path.suffix}.tmp")
        try:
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
            os.chmod(temporary_path, 0o644)
            os.replace(temporary_path, state_path)
        except OSError as e:
            raise HTTPException(
                500, f"could not persist server launch state: {e}"
            ) from e

    def load_saved_state(self) -> None:
        state_files = sorted(self.profile_root.glob("*/agent-state.json"))
        if not state_files:
            return
        if len(state_files) != 1:
            raise RuntimeError(
                f"expected one agent state file under '{self.profile_root}', "
                f"found {len(state_files)}"
            )

        state_path = state_files[0]
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise RuntimeError(
                f"could not read agent state from '{state_path}': {e}"
            ) from e

        if (
            not isinstance(state, dict)
            or not isinstance(state.get("launch_options"), list)
            or not all(isinstance(option, str) for option in state["launch_options"])
            or not isinstance(state.get("desired_running"), bool)
        ):
            raise RuntimeError(f"invalid agent state in '{state_path}'")

        launch_options = state["launch_options"]
        desired_running = state["desired_running"]
        if self._get_state_path(launch_options) != state_path:
            raise RuntimeError(
                f"agent state path does not match launch options in '{state_path}'"
            )

        try:
            os.chmod(state_path, 0o644)
        except OSError as e:
            raise RuntimeError(
                f"could not update agent state permissions at '{state_path}': {e}"
            ) from e

        with self._server_mutex:
            self._state_path = state_path
            self._launch_options = launch_options
            self._desired_running = desired_running

    def resume_server(self) -> None:
        with self._server_mutex:
            if (
                not self._desired_running
                or self._state_path is None
                or self._launch_options is None
            ):
                return

            self._start_server_locked(
                self._launch_options, self._state_path, persist_desired_state=False
            )

    def _proc_open(self, launch_options: list[str]) -> subprocess.Popen[str] | None:
        try:
            args: list[str] = (
                self.MOCK_SUBPROCESS_CMD.split()
                if self.AGENT_DEBUG
                else self.REFORGER.split()
            )
            args.extend(launch_options)

            cwd = Path(self.REFORGER_DIR)
            if not cwd.exists():
                log_print(f"directory '{cwd}' does not exists")

            proc = subprocess.Popen(
                args,
                cwd=cwd if cwd.exists() else None,
                text=True,
                bufsize=1,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

            if not proc.stdout:
                eprint("stdout pipe is None")
                proc.kill()
                proc.wait()
                return

            self.server_pid = proc.pid
            return proc

        except (OSError, subprocess.SubprocessError, Exception) as e:  # noqa: BLE001
            eprint(f"error starting server process: {e}")
            raise HTTPException(
                status_code=500, detail=f"error starting server process: {e}"
            )

    def _start_stdout_reader(self):
        assert self.server_proc is not None
        assert self.server_proc.stdout is not None

        self._reader_thread = Thread(
            target=self._read_stdout,
            args=(self.server_proc.stdout,),
            daemon=True,
            name="server-stdout-reader",
        )
        self._reader_thread.start()

    def _read_stdout(self, stdout: TextIO) -> None:
        try:
            for line in iter(stdout.readline, ""):
                if not line:
                    break

                now = int(datetime.datetime.now(datetime.UTC).timestamp())
                prefixed = f"{now!s} {line}"

                with self._stdout_mutex:
                    self._stdout_contents.append(prefixed)

                self._stdout_wakeup.put(True)

        except Exception as e:  # noqa: BLE001
            eprint(f"stdout reader error: {e}")

        finally:
            self._stdout_wakeup.put(False)

    def _start_process_watcher(self, process: subprocess.Popen[str]) -> None:
        self._watcher_thread = Thread(
            target=self._watch_server_process,
            args=(process,),
            daemon=True,
            name="server-process-watcher",
        )
        self._watcher_thread.start()

    def _watch_server_process(self, process: subprocess.Popen[str]) -> None:
        return_code = process.wait()
        with self._server_mutex:
            if self.server_proc is not process:
                return

            self.server_proc = None
            self.server_pid = -1
            should_restart_container = self._desired_running and not self._shutting_down

        if should_restart_container:
            log_print(
                f"server process exited unexpectedly with code {return_code}; "
                "requesting container restart"
            )
            self._request_container_restart()

    def _request_container_restart(self) -> None:
        os.kill(os.getpid(), signal.SIGTERM)

    def _stop_process(
        self, mark_stopped: bool, require_running: bool
    ) -> dict[str, str | int] | None:
        with self._server_mutex:
            if mark_stopped:
                self._desired_running = False
                if self._state_path is not None and self._launch_options is not None:
                    self._write_state(self._state_path, self._launch_options, False)

            if self.server_proc is None or self.server_proc.poll() is not None:
                if require_running:
                    raise HTTPException(400, "server is not running")
                return None

            pid = self.server_pid
            self.server_proc.terminate()
            try:
                self.server_proc.wait(timeout=10.0)
            except subprocess.TimeoutExpired:
                self.server_proc.kill()
                self.server_proc.wait()

        if self._reader_thread is not None and self._reader_thread.is_alive():
            self._reader_thread.join(timeout=2)

        with self._server_mutex:
            self.server_proc = None
            self.server_pid = -1
            return {"pid": pid, "status": "stopped"}

    def stop_server(self) -> dict[str, str | int]:
        result = self._stop_process(mark_stopped=True, require_running=True)
        assert result is not None
        return result

    def stop_for_shutdown(self) -> None:
        self.begin_shutdown()
        self._stop_process(mark_stopped=False, require_running=False)

    def begin_shutdown(self) -> None:
        self._shutting_down = True

    def reload_config(
        self, server_launch_options: list[str], config_path: str, config: dict[str, Any]
    ) -> dict[str, Any]:
        try:
            # prevent creating a config file if passed as relational path, ex: "config.json"
            path = Path(config_path) if Path(config_path).is_absolute() else None
            if not path:
                raise ValueError("Only absolute paths to config file are allowed")

            with open(path, "w", encoding="utf-8") as file:
                import json

                count = file.write(json.dumps(config, indent=4, skipkeys=True))
                log_print(f"written '{count}' characters to '{config_path}'")

        except FileNotFoundError as e:
            raise HTTPException(404, f"Config file not found: '{config_path}'") from e

        except OSError as e:
            raise HTTPException(500, f"Unexpected OSError: {e}") from e

        log_print(f"restarting server with options: {server_launch_options}")
        if self.server_proc is not None and self.server_proc.poll() is None:
            self.stop_server()

        return self.start_server(server_launch_options)

    async def stream_logs(
        self, limit: int = 100, follow: bool = True
    ) -> AsyncIterator[str]:
        with self._stdout_mutex:
            history = self._stdout_contents[-limit:] if limit > 0 else []
            cursor = len(self._stdout_contents)

        for alive in history:
            yield alive

        if not follow:
            return

        while True:
            try:
                # queue.get with short timeout under a thread pool to not block the loop
                alive = await asyncio.to_thread(self._stdout_wakeup.get, timeout=0.5)
            except Empty:
                # timeout -> check if process exists
                if self.server_proc is None or self.server_proc.poll() is not None:
                    break
                continue

            if not alive:
                break

            with self._stdout_mutex:
                new_lines = self._stdout_contents[cursor:]
                cursor = len(self._stdout_contents)

            for alive in new_lines:
                yield alive


_agent_service: AgentService | None = None


def _get_agent_service() -> AgentService:
    global _agent_service
    if not _agent_service:
        _agent_service = AgentService()

    return _agent_service


def make_routes() -> APIRouter:
    type AgentServiceDep = Annotated[AgentService, Depends(_get_agent_service)]
    router = APIRouter()

    @router.get("/health")
    async def healthcheck():
        return "OK"

    @router.post("/start")
    async def start_server(service: AgentServiceDep, launch_options: list[str]):
        return await asyncio.to_thread(service.start_server, launch_options)

    @router.post("/stop")
    async def stop_server(service: AgentServiceDep):
        return await asyncio.to_thread(service.stop_server)

    @router.post("/reload")
    async def reload_config(
        service: AgentServiceDep,
        launch_options: list[str],
        config_path: Annotated[str, Body()],
        config: dict[str, Any],
    ):
        return await asyncio.to_thread(
            service.reload_config, launch_options, config_path, config
        )

    @router.get("/logs/stream", response_class=EventSourceResponse)
    async def stream_logs(
        request: Request,
        service: AgentServiceDep,
        limit: int = 100,
        follow: bool = True,
    ) -> AsyncIterable[ServerSentEvent]:
        async for line in service.stream_logs(limit, follow):
            if await request.is_disconnected():
                break
            yield ServerSentEvent(raw_data=line.rstrip("\n"), event="log")

    @router.get("/status")
    async def status(service: AgentServiceDep):
        is_running = (
            service.server_proc is not None and service.server_proc.poll() is None
        )
        return {
            "running": is_running,
            "pid": service.server_pid if is_running else None,
        }

    return router


@asynccontextmanager
async def lifespan(app: FastAPI):
    service = _get_agent_service()
    service.load_saved_state()

    async def resume_server() -> None:
        try:
            await asyncio.to_thread(service.resume_server)
        except (HTTPException, RuntimeError) as e:
            eprint(f"could not resume server during sidecar startup: {e}")

    resume_task = asyncio.create_task(resume_server())
    try:
        yield
    finally:
        service.begin_shutdown()
        try:
            await resume_task
        finally:
            await asyncio.to_thread(service.stop_for_shutdown)
