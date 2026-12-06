import asyncio
from unittest.mock import patch

import pytest

from app.core import preview_scheduling as policy
from app.core.config import SESSION_COOKIE


def _scope(path="/api/documents/a/sheets/0", method="GET", session=True):
    headers = [(b"cookie", f"{SESSION_COOKIE}=synthetic".encode())] if session else []
    return {"type": "http", "method": method, "path": path, "headers": headers}


def test_sheet_and_blob_reads_share_cpu_until_ready_even_on_network_delay():
    async def scenario():
        entered = [asyncio.Event(), asyncio.Event()]
        begin_response = [asyncio.Event(), asyncio.Event()]
        sending = [asyncio.Event(), asyncio.Event()]
        network_ready = asyncio.Event()

        async def read(scope, receive, send):
            index = 0 if scope["path"].endswith("0") else 1
            entered[index].set()
            await begin_response[index].wait()
            await send({"type": "http.response.start", "status": 200})

        async def request(index, path):
            async def send(message):
                sending[index].set()
                await network_ready.wait()
            await policy.DocumentReadActivity(read)(_scope(path), None, send)

        tasks = [asyncio.create_task(request(0, "/api/documents/a/sheets/0")),
                 asyncio.create_task(request(1, "/api/documents/b/blob/originalBase64"))]
        try:
            await asyncio.gather(*(event.wait() for event in entered))
            begin_response[0].set()
            await sending[0].wait()
            with patch.object(policy.time, "monotonic", side_effect=range(200)), patch.object(policy._idle, "wait") as wait:
                assert list(policy.share_cpu_with_previews(range(64))) == list(range(64))
                assert wait.call_count > 0
            begin_response[1].set()
            await sending[1].wait()
            assert policy._idle.is_set()
            with patch.object(policy._idle, "wait") as wait:
                assert list(policy.share_cpu_with_previews(range(64))) == list(range(64))
                wait.assert_not_called()
        finally:
            for event in begin_response:
                event.set()
            network_ready.set()
            await asyncio.gather(*tasks)
        assert policy._readers == 0
    asyncio.run(scenario())


@pytest.mark.parametrize("error", [ValueError, asyncio.CancelledError])
def test_failure_or_cancellation_releases_reader(error):
    async def read(scope, receive, send):
        assert not policy._idle.is_set()
        raise error()
    with pytest.raises(error):
        asyncio.run(policy.DocumentReadActivity(read)(_scope(), None, None))
    assert policy._idle.is_set() and policy._readers == 0


@pytest.mark.parametrize("scope", [_scope(session=False), _scope(method="PATCH"), _scope(path="/api/jobs/active")])
def test_unrelated_or_anonymous_requests_do_not_affect_scans(scope):
    async def read(scope, receive, send):
        assert policy._idle.is_set() and policy._readers == 0
    asyncio.run(policy.DocumentReadActivity(read)(scope, None, None))
