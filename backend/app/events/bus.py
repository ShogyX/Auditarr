"""Async in-process event bus.

Subscribers are isolated: a failing handler never blocks others, and exceptions
are logged and emitted as a ``plugin.error`` event for observability.

Future stages may bridge this bus to Redis pubsub for multi-worker fan-out;
the public interface stays the same.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import uuid
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

from app.core.logging import get_logger
from app.events.types import DomainEvent, EventName

log = get_logger("auditarr.events", category="events")

Handler = Callable[[DomainEvent], Awaitable[None] | None]

# Cross-process WS fan-out channel. The worker process emits events
# (scan.progress, scan.started, media.*, etc.) into its own in-process
# bus; without a redis bridge those events never reach the API process
# where the WebSocketManager fans them out to browser clients. Every
# publish() also pushes a small JSON envelope to this channel so the
# WS manager (subscribed in main.py via WebSocketManager.start) can
# forward worker-originated events to connected sockets.
EVENTS_BROADCAST_CHANNEL = "auditarr.events.broadcast"

# Only events whose name starts with one of these prefixes get the
# cross-process Redis fan-out. The worker fires many internal events
# during a scan (e.g. ``rule.evaluated``, ``housekeeping.*``) that
# the frontend has no use for; broadcasting them all turned a 7-second
# AnimeMovies scan into a 49-second one. Restrict to the topics the
# UI actually subscribes to (see ``useWebSocketEvents``).
_BROADCAST_PREFIXES: tuple[str, ...] = (
    "scan.",
    "media.",
    "integration.",
    "optimization.",
    "playback.",
    "rule.suggested",
    "vt.",
)


def _should_broadcast(name: str) -> bool:
    return any(name.startswith(p) for p in _BROADCAST_PREFIXES)

# Per-process marker so the redis listener can drop messages this
# process itself published — otherwise the API would deliver every
# event twice (once via the local bus, once after the redis round-
# trip). PID alone isn't enough because a forked worker shares it
# with the parent for a brief window; the random suffix makes it
# unique.
PROCESS_ID = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"


async def _publish_to_redis(event: DomainEvent) -> None:
    """Best-effort cross-process fan-out. Silent on failure — events
    are still delivered to local subscribers, and the WS manager is
    the only consumer that cares about remote events."""
    try:
        from app.storage.cache import get_redis

        client = get_redis().client
        msg = json.dumps(
            {
                "pid": PROCESS_ID,
                "name": event.name,
                "source": event.source,
                "payload": event.payload,
                "occurred_at": event.occurred_at.isoformat(),
                "event_id": event.event_id,
            }
        )
        await client.publish(EVENTS_BROADCAST_CHANNEL, msg)
    except Exception as exc:  # noqa: BLE001 — redis is an optional fan-out
        log.debug("event.redis_publish_skipped", error=str(exc))


class EventBus:
    """In-process publish / subscribe bus."""

    WILDCARD = "*"

    def __init__(self) -> None:
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self._lock = asyncio.Lock()

    # ── Subscribe ──────────────────────────────────────────────
    def subscribe(self, name: EventName | str, handler: Handler) -> Callable[[], None]:
        """Register *handler* for *name* (or ``"*"`` for all events).

        Returns an unsubscribe function.
        """
        self._subs[name].append(handler)

        def _unsubscribe() -> None:
            try:
                self._subs[name].remove(handler)
            except ValueError:
                pass  # handler already removed by a concurrent unsubscribe

        return _unsubscribe

    # ── Publish ────────────────────────────────────────────────
    async def publish(self, event: DomainEvent) -> None:
        """Dispatch *event* to all matching subscribers concurrently.

        After local dispatch we fire-and-forget a Redis publish so
        other processes (notably the API's WebSocketManager) can
        observe events emitted by the worker. The Redis publish is
        scheduled, not awaited, so a slow / unreachable Redis
        never blocks the caller.
        """
        handlers = [*self._subs.get(event.name, ()), *self._subs.get(self.WILDCARD, ())]
        if handlers:
            log.debug(
                "event.publish",
                event_name=event.name,
                source=event.source,
                subscribers=len(handlers),
            )
            await asyncio.gather(
                *(self._invoke(h, event) for h in handlers), return_exceptions=False
            )
        else:
            log.debug("event.no_subscribers", event_name=event.name)

        # Cross-process fan-out, but only for the prefix set the UI
        # subscribes to (see ``_BROADCAST_PREFIXES``). Skipping
        # bus-internal events keeps a scan's per-file ``media.*``
        # emits cheap; the create_task scheduling overhead alone
        # adds up at ~200+ files per scan.
        if _should_broadcast(event.name):
            try:
                asyncio.create_task(_publish_to_redis(event))
            except RuntimeError:
                # No running loop (rare — e.g. inside synchronous test
                # code) — fall back to a direct await.
                await _publish_to_redis(event)

    async def emit(
        self,
        name: EventName,
        payload: dict[str, Any] | None = None,
        *,
        source: str = "core",
        correlation_id: str | None = None,
    ) -> DomainEvent:
        """Convenience wrapper that builds and publishes a :class:`DomainEvent`."""
        event = DomainEvent(
            name=name,
            payload=payload or {},
            source=source,
            correlation_id=correlation_id,
        )
        await self.publish(event)
        return event

    # ── Internals ──────────────────────────────────────────────
    async def _invoke(self, handler: Handler, event: DomainEvent) -> None:
        try:
            result = handler(event)
            if inspect.isawaitable(result):
                await result
        except Exception as exc:  # noqa: BLE001 — bus must isolate failures
            log.error(
                "event.handler_failed",
                event_name=event.name,
                handler=getattr(handler, "__qualname__", repr(handler)),
                error=str(exc),
                exc_info=True,
            )

    def clear(self) -> None:
        self._subs.clear()


_bus: EventBus | None = None


def get_event_bus() -> EventBus:
    """Return the process-wide event bus singleton."""
    global _bus
    if _bus is None:
        _bus = EventBus()
    return _bus
