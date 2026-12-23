import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.workers import ingest, tasks


def test_startup_enqueues_check():
    with patch.object(tasks.refresh_jobs_task, "delay") as delay:
        tasks.check_index_on_startup(sender=object())
        delay.assert_called_once_with(only_if_stale=True)


@pytest.mark.parametrize("locked,recent,startup,refresh", [
    (True, False, True, True),
    (True, True, True, False),
    (True, True, False, True),
    (False, False, True, False),
])
def test_refresh_gate(monkeypatch, locked, recent, startup, refresh):
    engine = MagicMock()
    engine.dispose = AsyncMock()
    conn = AsyncMock()
    engine.connect.return_value.__aenter__.return_value = conn
    conn.execution_options.return_value = conn
    conn.scalar.side_effect = [locked, recent]
    run = AsyncMock(return_value={"new": 1})
    monkeypatch.setattr(ingest, "make_worker_sessionmaker", lambda: (engine, object()))
    monkeypatch.setattr(ingest, "_refresh", run)
    asyncio.run(ingest.refresh_jobs(only_if_stale=startup))
    assert run.await_count == int(refresh)
    assert conn.execute.await_count == int(locked)
    engine.dispose.assert_awaited_once()
