import asyncio
import json
import subprocess
from unittest.mock import Mock, call

import pytest
from fastapi import FastAPI, HTTPException
from sidecar.agent import AgentService, lifespan


def test_reload_starts_without_stopping_missing_process(tmp_path, mocker):
    service = AgentService()
    config_path = tmp_path / "config.json"
    start_server = mocker.patch.object(
        service, "start_server", return_value={"pid": 123, "status": "started"}
    )
    stop_server = mocker.patch.object(service, "stop_server")

    result = service.reload_config(["-config"], str(config_path), {"name": "new"})

    assert result == {"pid": 123, "status": "started"}
    assert config_path.read_text(encoding="utf-8") == '{\n    "name": "new"\n}'
    stop_server.assert_not_called()
    start_server.assert_called_once_with(["-config"])


def test_reload_stops_running_process_before_starting(tmp_path, mocker):
    service = AgentService()
    service.server_proc = Mock()
    service.server_proc.poll.return_value = None
    start_server = mocker.patch.object(
        service, "start_server", return_value={"pid": 456, "status": "started"}
    )
    stop_server = mocker.patch.object(service, "stop_server")

    result = service.reload_config(
        ["-config"], str(tmp_path / "config.json"), {"name": "new"}
    )

    assert result == {"pid": 456, "status": "started"}
    stop_server.assert_called_once_with()
    start_server.assert_called_once_with(["-config"])


def test_start_persists_launch_options_and_is_idempotent(tmp_path, mocker):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    service = AgentService()
    process = Mock(pid=123)
    process.poll.return_value = None
    open_process = mocker.patch.object(service, "_proc_open", return_value=process)
    mocker.patch.object(service, "_start_stdout_reader")
    mocker.patch.object(service, "_start_process_watcher")
    mocker.patch.object(service, "_ensure_up_to_date")

    started = service.start_server(options)
    started_again = service.start_server(options)

    assert started == {"pid": 123, "status": "started"}
    assert started_again == started
    assert json.loads((profile / "agent-state.json").read_text(encoding="utf-8")) == {
        "launch_options": options,
        "desired_running": True,
    }
    assert (profile / "agent-state.json").stat().st_mode & 0o777 == 0o644
    open_process.assert_called_once_with(options)


def test_resume_server_starts_saved_launch_options(tmp_path, mocker):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    state_path = profile / "agent-state.json"
    state_path.write_text(
        json.dumps({"launch_options": options, "desired_running": True}),
        encoding="utf-8",
    )
    state_path.chmod(0o600)
    service = AgentService()
    service.profile_root = tmp_path
    process = Mock(pid=456)
    process.poll.return_value = None
    open_process = mocker.patch.object(service, "_proc_open", return_value=process)
    mocker.patch.object(service, "_start_stdout_reader")
    mocker.patch.object(service, "_start_process_watcher")
    mocker.patch.object(service, "_ensure_up_to_date")

    service.load_saved_state()
    service.resume_server()

    open_process.assert_called_once_with(options)
    assert service.server_pid == 456
    assert state_path.stat().st_mode & 0o777 == 0o644


def test_resume_server_respects_persisted_stopped_state(tmp_path, mocker):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    (profile / "agent-state.json").write_text(
        json.dumps({"launch_options": options, "desired_running": False}),
        encoding="utf-8",
    )
    service = AgentService()
    service.profile_root = tmp_path
    service.load_saved_state()
    open_process = mocker.patch.object(service, "_proc_open")

    service.resume_server()

    open_process.assert_not_called()


async def test_lifespan_resumes_saved_state_and_preserves_it_on_shutdown(
    tmp_path, mocker
):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    state_path = profile / "agent-state.json"
    state_path.write_text(
        json.dumps({"launch_options": options, "desired_running": True}),
        encoding="utf-8",
    )
    service = AgentService()
    service.profile_root = tmp_path
    process = Mock(pid=456)
    process.poll.return_value = None
    mocker.patch("sidecar.agent._agent_service", service)
    mocker.patch.object(service, "_proc_open", return_value=process)
    mocker.patch.object(service, "_start_stdout_reader")
    mocker.patch.object(service, "_start_process_watcher")
    mocker.patch.object(service, "_ensure_up_to_date")

    async with lifespan(FastAPI()):
        await asyncio.sleep(0.05)
        assert service.server_proc is process

    assert service.server_proc is None
    assert json.loads(state_path.read_text(encoding="utf-8"))["desired_running"] is True


def test_explicit_stop_clears_desired_running_but_shutdown_preserves_it(
    tmp_path, mocker
):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    state_path = profile / "agent-state.json"
    service = AgentService()
    process = Mock(pid=789)
    process.poll.return_value = None
    open_process = mocker.patch.object(service, "_proc_open", return_value=process)
    mocker.patch.object(service, "_start_stdout_reader")
    mocker.patch.object(service, "_start_process_watcher")
    mocker.patch.object(service, "_ensure_up_to_date")

    service.start_server(options)
    service.stop_for_shutdown()
    shutdown_state = json.loads(state_path.read_text(encoding="utf-8"))
    assert shutdown_state["desired_running"] is True

    process = Mock(pid=790)
    process.poll.return_value = None
    open_process.return_value = process
    service.start_server(options)
    service.stop_server()

    stopped_state = json.loads(state_path.read_text(encoding="utf-8"))
    assert stopped_state["desired_running"] is False


def test_stop_server_escalates_when_graceful_exit_times_out():
    service = AgentService()
    process = Mock(pid=123)
    process.poll.return_value = None
    process.wait.side_effect = [
        subprocess.TimeoutExpired(cmd="server", timeout=10.0),
        0,
    ]
    service.server_proc = process
    service.server_pid = process.pid

    result = service.stop_server()

    assert result == {"pid": 123, "status": "stopped"}
    process.terminate.assert_called_once_with()
    process.wait.assert_has_calls([call(timeout=10.0), call()])
    process.kill.assert_called_once_with()


def test_unexpected_process_exit_requests_container_restart(mocker):
    service = AgentService()
    process = Mock()
    process.wait.return_value = 1
    service.server_proc = process
    service._desired_running = True
    restart_container = mocker.patch.object(service, "_request_container_restart")

    service._watch_server_process(process)

    assert service.server_proc is None
    assert service.server_pid == -1
    restart_container.assert_called_once_with()


def test_expected_process_exit_does_not_request_container_restart(mocker):
    service = AgentService()
    process = Mock()
    process.wait.return_value = 0
    service.server_proc = process
    service._desired_running = False
    restart_container = mocker.patch.object(service, "_request_container_restart")

    service._watch_server_process(process)

    restart_container.assert_not_called()


def test_api_build_id_reads_public_branch(mocker):
    service = AgentService()
    response = Mock()
    response.read.return_value = json.dumps(
        {
            "data": {
                "1874900": {"depots": {"branches": {"public": {"buildid": "12345"}}}}
            }
        }
    ).encode()
    urlopen = mocker.patch("sidecar.agent.urlopen")
    urlopen.return_value.__enter__.return_value = response

    assert service._api_build_id() == "12345"


def test_remote_build_id_falls_back_to_steamcmd(mocker):
    service = AgentService()
    mocker.patch.object(service, "_api_build_id", side_effect=OSError("offline"))
    steamcmd_lookup = mocker.patch.object(
        service, "_steamcmd_build_id", return_value="98765"
    )

    assert service._remote_build_id() == "98765"
    steamcmd_lookup.assert_called_once_with()


def test_remote_build_id_reports_failure_if_both_sources_fail(mocker):
    service = AgentService()
    mocker.patch.object(service, "_api_build_id", side_effect=OSError("api offline"))
    mocker.patch.object(
        service, "_steamcmd_build_id", side_effect=RuntimeError("steamcmd offline")
    )

    with pytest.raises(
        RuntimeError,
        match="API: api offline; SteamCMD: steamcmd offline",
    ):
        service._remote_build_id()


def test_steamcmd_build_id_parses_public_branch(mocker):
    service = AgentService()
    mocker.patch.object(
        service,
        "_steamcmd_output",
        return_value=(
            '"depots"\n'
            "{\n"
            '    "branches"\n'
            "    {\n"
            '        "public"\n'
            "        {\n"
            '            "timeupdated" "123"\n'
            '            "buildid" "98765"\n'
            "        }\n"
            "    }\n"
            "}\n"
        ),
    )

    assert service._steamcmd_build_id() == "98765"


def test_ensure_up_to_date_skips_steamcmd_when_build_ids_match(mocker):
    service = AgentService()
    mocker.patch.object(service, "_installed_build_id", return_value="12345")
    mocker.patch.object(service, "_remote_build_id", return_value="12345")
    steamcmd = mocker.patch.object(service, "_steamcmd_output")

    service._ensure_up_to_date()

    steamcmd.assert_not_called()


def test_ensure_up_to_date_updates_mismatch_and_verifies_installed_id(mocker):
    service = AgentService()
    service.REFORGER_DIR = "/reforger"
    installed_build_ids = iter(["12345", "98765"])
    mocker.patch.object(
        service, "_installed_build_id", side_effect=lambda: next(installed_build_ids)
    )
    mocker.patch.object(service, "_remote_build_id", return_value="98765")
    steamcmd = mocker.patch.object(service, "_steamcmd_output", return_value="")

    service._ensure_up_to_date()

    steamcmd.assert_called_once_with(
        [
            "+force_install_dir",
            "/reforger",
            "+login",
            "anonymous",
            "+app_update",
            "1874900",
            "validate",
            "+quit",
        ],
        timeout=1800.0,
    )


def test_ensure_up_to_date_leaves_server_stopped_if_update_fails(mocker):
    service = AgentService()
    mocker.patch.object(service, "_installed_build_id", return_value="12345")
    mocker.patch.object(service, "_remote_build_id", return_value="98765")
    mocker.patch.object(
        service, "_steamcmd_output", side_effect=RuntimeError("download failed")
    )

    with pytest.raises(HTTPException) as error:
        service._ensure_up_to_date()

    assert error.value.status_code == 503


def test_start_does_not_launch_when_build_id_lookup_fails(tmp_path, mocker):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    service = AgentService()
    service.AGENT_DEBUG = False
    mocker.patch.object(service, "_installed_build_id", return_value="12345")
    mocker.patch.object(
        service, "_remote_build_id", side_effect=RuntimeError("both sources failed")
    )
    open_process = mocker.patch.object(service, "_proc_open")

    with pytest.raises(HTTPException) as error:
        service.start_server(options)

    assert error.value.status_code == 503
    open_process.assert_not_called()
    assert (
        json.loads((profile / "agent-state.json").read_text(encoding="utf-8"))[
            "desired_running"
        ]
        is True
    )


def test_start_checks_build_id_before_launching(tmp_path, mocker):
    profile = tmp_path / "server"
    profile.mkdir()
    options = ["-config", str(profile / "config.json")]
    service = AgentService()
    service.AGENT_DEBUG = False
    events = []
    process = Mock(pid=456)
    process.poll.return_value = None
    mocker.patch.object(
        service, "_ensure_up_to_date", side_effect=lambda: events.append("update")
    )
    mocker.patch.object(
        service,
        "_proc_open",
        side_effect=lambda _options: events.append("launch") or process,
    )
    mocker.patch.object(service, "_start_stdout_reader")
    mocker.patch.object(service, "_start_process_watcher")

    service.start_server(options)

    assert events == ["update", "launch"]
