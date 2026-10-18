"""Server-sent events from an async generator of agent Events.

The same framing as POST /assistant/stream (atlas_assistant_stream.py, which keeps its
own copy for now): `event:`/`data:` frames, a comment heartbeat every 15 s so an idle
proxy does not drop the connection, `X-Accel-Buffering: no` so nginx does not buffer
the whole response, and the producer cancelled when the client goes away.
"""
from __future__ import annotations

import asyncio
import json
from typing import AsyncIterator, Callable

from fastapi.responses import StreamingResponse

HEARTBEAT_S = 15


def frame(event_type: str, data: dict) -> str:
    return f"event: {event_type}\ndata: {json.dumps(data, default=str)}\n\n"


def sse_response(make_events: Callable[[], AsyncIterator]) -> StreamingResponse:
    """`make_events()` returns the async iterator of Events to stream."""
    async def body() -> AsyncIterator[str]:
        queue: asyncio.Queue = asyncio.Queue()

        async def produce():
            try:
                async for event in make_events():
                    await queue.put(frame(event.type, event.data))
            except Exception as e:                  # never leave the stream hanging
                await queue.put(frame("error", {"kind": "internal", "message": str(e)}))
                await queue.put(frame("done", {}))
            finally:
                await queue.put(None)

        task = asyncio.create_task(produce())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                yield item
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(body(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "Connection": "keep-alive",
                                      "X-Accel-Buffering": "no"})
