"""WebSocket telemetry fan-out (docs/backend_api.md §3).

Statuses are coalesced (each client gets only the latest per AGV at `telemetry_hz`), so a slow client
never builds an unbounded backlog. Events (alarms, state changes, online/offline) go through a bounded
per-client deque; the oldest are dropped first and the client is told how many were lost.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket, WebSocketDisconnect

from .registry import Registry
from .store import Store

log = logging.getLogger(__name__)

TOUCH_EVERY_TICKS = 300  # persist last_seen about every 30 s at 10 Hz


@dataclass(eq=False)
class Client:
    ws: WebSocket
    username: str
    events: deque[dict[str, Any]]
    dropped: int = 0
    status_seen: dict[int, int] = field(default_factory=dict)
    stream_seen: dict[tuple[int, str], int] = field(default_factory=dict)
    streams: set[str] = field(default_factory=set)

    def push(self, msg: dict[str, Any]) -> None:
        if len(self.events) == self.events.maxlen:
            self.dropped += 1
        self.events.append(msg)


class TelemetryHub:
    def __init__(self, registry: Registry, store: Store, hz: float, queue_len: int) -> None:
        self.registry = registry
        self.store = store
        self.period = 1.0 / hz
        self.queue_len = queue_len
        self._clients: set[Client] = set()
        self._lock = threading.Lock()
        self._task: asyncio.Task[None] | None = None

    # Thread-safe: called from Zenoh threads.
    def post(self, msg: dict[str, Any]) -> None:
        with self._lock:
            clients = list(self._clients)
        for c in clients:
            c.push(msg)

    @property
    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    async def start(self) -> None:
        self._task = asyncio.create_task(self._watch(), name="fcs-liveness")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _watch(self) -> None:
        """Online/offline detection, independent of connected clients."""
        ticks = 0
        while True:
            for agv_id, online in self.registry.tick():
                log.info("AGV %d %s", agv_id, "online" if online else "OFFLINE")
                self.store.record_link_event(agv_id, online)
                self.post({"type": "online" if online else "offline", "agv_id": agv_id})
            ticks += 1
            if ticks % TOUCH_EVERY_TICKS == 0:
                self.store.touch_agvs([i for i in self.registry.ids() if self.registry.is_online(i)])
            await asyncio.sleep(self.period)

    async def serve(self, ws: WebSocket, username: str, config: dict[str, Any]) -> None:
        client = Client(ws=ws, username=username, events=deque(maxlen=self.queue_len))
        with self._lock:
            self._clients.add(client)
        receiver = asyncio.create_task(self._receive(client))
        try:
            await ws.send_json({"type": "snapshot", "agvs": self.registry.snapshot(), "config": config})
            for agv_id, seq, _, _ in self.registry.status_since({}):
                client.status_seen[agv_id] = seq
            while not receiver.done():
                await self._flush(client)
                await asyncio.sleep(self.period)
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            receiver.cancel()
            with contextlib.suppress(asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
                await receiver
            with self._lock:
                self._clients.discard(client)

    async def _flush(self, c: Client) -> None:
        if c.dropped:
            await c.ws.send_json({"type": "dropped", "count": c.dropped})
            c.dropped = 0
        while c.events:
            await c.ws.send_json(c.events.popleft())
        for agv_id, seq, status, stale in self.registry.status_since(c.status_seen):
            c.status_seen[agv_id] = seq
            await c.ws.send_json(
                {"type": "status", "agv_id": agv_id, "stale": stale, "status": status.model_dump(mode="json")}
            )
        if c.streams:
            for agv_id, stream, seq, msg in self.registry.streams_since(c.streams, c.stream_seen):
                c.stream_seen[(agv_id, stream)] = seq
                kind, _, camera = stream.partition(":")
                out: dict[str, Any] = {"type": kind, "agv_id": agv_id, "data": msg.model_dump(mode="json")}
                if camera:
                    out["camera"] = camera
                await c.ws.send_json(out)

    async def _receive(self, c: Client) -> None:
        while True:
            msg = await c.ws.receive_json()
            if not isinstance(msg, dict):
                continue
            streams = {s for s in msg.get("streams", []) if isinstance(s, str) and ":" in s}
            if msg.get("type") == "subscribe":
                c.streams |= streams
            elif msg.get("type") == "unsubscribe":
                c.streams -= streams
