"""A slow ClickHouse must not hold ct-api's startup (app.main._bounded_startup_step)."""
import asyncio
import logging
import time

import pytest

from app.main import _bounded_startup_step


@pytest.mark.asyncio
async def test_a_step_that_runs_out_of_time_is_skipped(caplog):
    caplog.set_level(logging.WARNING, logger="ct_api")
    started = time.monotonic()
    ok = await _bounded_startup_step("slow step", asyncio.to_thread(time.sleep, 2), timeout_s=0.1)
    assert ok is False
    assert time.monotonic() - started < 1
    assert "slow step did not finish within 0s" in caplog.text


@pytest.mark.asyncio
async def test_a_failing_step_is_logged_not_raised(caplog):
    async def boom():
        raise RuntimeError("no server")
    assert await _bounded_startup_step("bad step", boom(), timeout_s=1) is False
    assert "bad step failed (non-fatal)" in caplog.text


@pytest.mark.asyncio
async def test_a_quick_step_succeeds():
    async def fine():
        return 1
    assert await _bounded_startup_step("quick step", fine(), timeout_s=1) is True
