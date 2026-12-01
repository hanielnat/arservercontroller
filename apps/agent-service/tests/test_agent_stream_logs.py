import asyncio
import datetime
import io

import pytest
from sidecar.agent import AgentService

MESSAGE = "SERVER  player connected 127.0.0.1(playerId=1)\n"


def test_reader_prefixes_history_and_queue_with_timestamp() -> None:
    service = AgentService()
    ts = int(datetime.datetime.now(datetime.UTC).timestamp())

    service._read_stdout(io.StringIO(MESSAGE))

    assert len(service._stdout_contents) == 1
    ts_str, _, parsed = service._stdout_contents[0].partition(" ")
    assert int(ts_str) == pytest.approx(ts, abs=1)
    assert parsed == MESSAGE

    # wake up signal was emmited, then the EOF sentinel
    assert service._stdout_wakeup.get_nowait() is True
    assert service._stdout_wakeup.get_nowait() is False


async def test_stream_logs_yields_each_line_once() -> None:
    service = AgentService()

    service._read_stdout(io.StringIO(MESSAGE))

    lines = [line async for line in service.stream_logs(limit=100, follow=True)]

    assert len(lines) == 1
    ts_str, _, parsed = lines[0].partition(" ")
    assert int(ts_str) > 0
    assert parsed == MESSAGE


async def test_stream_logs_does_not_duplicate_lines_already_in_history() -> None:
    service = AgentService()

    # simulate lines that arrived before any client connected.
    service._read_stdout(io.StringIO(MESSAGE))

    # discard wakeups
    service._stdout_wakeup = type(service._stdout_wakeup)()

    lines = [line async for line in service.stream_logs(limit=100, follow=True)]

    assert len(lines) == 1
    assert lines[0].endswith(MESSAGE)


async def test_stream_logs_follow_yields_new_lines() -> None:
    service = AgentService()
    service._stdout_contents.append("0 already-there")
    service._stdout_wakeup = type(service._stdout_wakeup)()

    # simulate a new line arriving while the client is following.
    async def feed() -> None:
        await asyncio.sleep(0.05)
        with service._stdout_mutex:
            service._stdout_contents.append("0 new-line")

        service._stdout_wakeup.put(True)
        service._stdout_wakeup.put(False)

    task = asyncio.create_task(feed())
    lines = [line async for line in service.stream_logs(limit=0, follow=True)]
    await task

    assert lines == ["0 new-line"]
