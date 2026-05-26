"""Realtime WebSocket connection manager.

Acts as the bridge between the in-process :class:`EventBus` and connected
browser clients. Subscribers can be tagged with topic filters; a message is
fanned out to every connection whose filter matches.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterable
from typing import Any
from uuid import uuid4

from fastapi import WebSocket
from starlette.websockets import WebSocketState

from app.core.logging import get_logger
from app.events.bus import (
    EVENTS_BROADCAST_CHANNEL,
    PROCESS_ID,
    EventBus,
    get_event_bus,
)
from app.events.types import DomainEvent

log = get_logger("auditarr.ws", category="api")


class WebSocketConnection:
    """A single connected client."""

    def __init__(self, ws: WebSocket, topics: set[str]) -> None:
        self.id = uuid4().hex
        self.ws = ws
        self.topics = topics

    def matches(self, event_name: str) -> bool:
        if not self.topics or "*" in self.topics:
            return True
        # Topic filters are prefix-matches: "media." matches "media.added".
        return any(event_name == t or event_name.startswith(t) for t in self.topics)

    async def send(self, message: dict[str, Any]) -> None:
        if self.ws.application_state != WebSocketState.CONNECTED:
            return
        await self.ws.send_json(message)


class WebSocketManager:
    """Tracks connections and bridges domain events to clients."""

    def __init__(self, event_bus: EventBus) -> None:
        self._connections: dict[str, WebSocketConnection] = {}
        self._lock = asyncio.Lock()
        self._bus = event_bus
        self._unsubscribe: Any = None
        self._redis_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = self._bus.subscribe(
                EventBus.WILDCARD, self._on_event
            )
            log.info("ws.bus_bridge_started")
        if self._redis_task is None:
            self._redis_task = asyncio.create_task(
                self._listen_redis(),
                name="ws-redis-bridge",
            )
            log.info("ws.redis_bridge_started")

    async def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._redis_task is not None:
            self._redis_task.cancel()
            try:
                await self._redis_task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._redis_task = None
        async with self._lock:
            for conn in list(self._connections.values()):
                try:
                    await conn.ws.close()
                except Exception:  # noqa: BLE001
                    pass
            self._connections.clear()

    async def _listen_redis(self) -> None:
        """Forward events published by OTHER processes (the worker)
        into connected WS clients. Self-originated messages are
        filtered by the per-process ``PROCESS_ID`` marker so the
        API doesn't double-deliver events it already fanned out via
        the in-process bus.

        v1.11 — reconnect loop. The previous shape ran a single
        ``pubsub.listen()`` and exited the task on any failure.
        That meant a Redis failover, a TCP RST after a NAT idle
        timeout, or even a transient socket error left the
        WebSocket bridge silently dead for the rest of the worker's
        lifetime — operators saw scan progress freeze on the dash
        with no way to recover short of restarting the API. The
        loop below catches transport-level failures, applies a
        bounded exponential backoff (capped at 30s with light
        jitter), and re-subscribes. ``CancelledError`` still exits
        cleanly so lifespan shutdown isn't blocked.
        """
        import random

        from app.storage.cache import get_redis

        backoff_seconds = 1.0
        max_backoff_seconds = 30.0
        while True:
            try:
                client = get_redis().client
                pubsub = client.pubsub()
                await pubsub.subscribe(EVENTS_BROADCAST_CHANNEL)
                # Reset backoff once a subscription succeeds so the
                # next disconnect starts the ramp from 1s again.
                backoff_seconds = 1.0
                try:
                    async for raw in pubsub.listen():
                        if raw.get("type") != "message":
                            continue
                        try:
                            data = json.loads(raw["data"])
                        except (ValueError, TypeError):
                            continue
                        if data.get("pid") == PROCESS_ID:
                            # Own publish — already delivered locally.
                            continue
                        name = data.get("name")
                        if not isinstance(name, str):
                            continue
                        message = {
                            "type": "event",
                            "name": name,
                            "source": data.get("source", "remote"),
                            "payload": data.get("payload") or {},
                            "occurred_at": data.get("occurred_at"),
                            "event_id": data.get("event_id"),
                        }
                        async with self._lock:
                            targets = [
                                c for c in self._connections.values() if c.matches(name)
                            ]
                        for c in targets:
                            try:
                                await c.send(message)
                            except Exception as exc:  # noqa: BLE001
                                log.warning(
                                    "ws.redis_bridge_send_failed",
                                    id=c.id,
                                    error=str(exc),
                                )
                finally:
                    try:
                        await pubsub.unsubscribe(EVENTS_BROADCAST_CHANNEL)
                        await pubsub.aclose()
                    except Exception:  # noqa: BLE001
                        pass
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001
                # Transport-level failure (Redis restart, network
                # blip, etc.) — sleep and try to re-subscribe.
                jitter = random.uniform(0, backoff_seconds * 0.2)
                wait_for = min(
                    backoff_seconds + jitter, max_backoff_seconds
                )
                log.warning(
                    "ws.redis_bridge_disconnected",
                    error=str(exc),
                    retry_in_seconds=round(wait_for, 2),
                )
                try:
                    await asyncio.sleep(wait_for)
                except asyncio.CancelledError:
                    return
                backoff_seconds = min(
                    backoff_seconds * 2, max_backoff_seconds
                )

    async def connect(
        self, websocket: WebSocket, topics: Iterable[str] | None = None
    ) -> WebSocketConnection:
        await websocket.accept()
        conn = WebSocketConnection(websocket, set(topics or ()))
        async with self._lock:
            self._connections[conn.id] = conn
        log.debug("ws.connected", id=conn.id, topics=list(conn.topics))
        return conn

    async def disconnect(self, conn: WebSocketConnection) -> None:
        async with self._lock:
            self._connections.pop(conn.id, None)
        log.debug("ws.disconnected", id=conn.id)

    async def broadcast(self, message: dict[str, Any]) -> None:
        async with self._lock:
            targets = list(self._connections.values())
        for c in targets:
            try:
                await c.send(message)
            except Exception as exc:  # noqa: BLE001
                log.warning("ws.send_failed", id=c.id, error=str(exc))

    @property
    def connection_count(self) -> int:
        return len(self._connections)

    async def _on_event(self, event: DomainEvent) -> None:
        message = {
            "type": "event",
            "name": event.name,
            "source": event.source,
            "payload": event.payload,
            "occurred_at": event.occurred_at.isoformat(),
            "event_id": event.event_id,
        }
        async with self._lock:
            targets = [c for c in self._connections.values() if c.matches(event.name)]
        for c in targets:
            try:
                await c.send(message)
            except Exception as exc:  # noqa: BLE001
                log.warning("ws.bridge_send_failed", id=c.id, error=str(exc))


_manager: WebSocketManager | None = None


def get_ws_manager() -> WebSocketManager:
    """Return the process-wide websocket manager."""
    global _manager
    if _manager is None:
        _manager = WebSocketManager(get_event_bus())
    return _manager
