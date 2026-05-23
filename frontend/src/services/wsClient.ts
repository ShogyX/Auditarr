/** Reconnecting WebSocket client bridging backend domain events to UI. */

import { useAuthStore } from "@/stores/authStore";

export interface WsEvent {
  type: "event";
  name: string;
  source: string;
  payload: Record<string, unknown>;
  occurred_at: string;
  event_id: string;
}

type Handler = (event: WsEvent) => void;

export interface WebSocketClientOptions {
  url?: string;
  topics?: string[];
  reconnectDelayMs?: number;
}

export class WebSocketClient {
  private socket: WebSocket | null = null;
  private handlers: Set<Handler> = new Set();
  private url: string;
  private topics: string[];
  private reconnectDelay: number;
  private shouldReconnect = true;
  private reconnectTimer: number | null = null;
  // Stage 23 (audit fix) — exponential backoff for reconnects so a
  // backend outage doesn't produce a connection storm.
  private reconnectAttempt = 0;
  private static readonly MAX_BACKOFF_MS = 30_000;
  // Stage 23 (audit fix) — close the live socket on token refresh so
  // the upgrade auth re-runs with the new access token. Without this
  // the socket holds the old token until the backend happens to drop
  // it, which for long-lived connections can be never.
  private tokenUnsub: (() => void) | null = null;
  private lastAccessToken: string | null = null;

  constructor(opts: WebSocketClientOptions = {}) {
    this.topics = opts.topics ?? [];
    this.reconnectDelay = opts.reconnectDelayMs ?? 2000;
    this.url = opts.url ?? "";
  }

  private deriveUrl(): string {
    // Stage 14: include the current access token so the backend can
    // enforce auth on the upgrade. We pull it fresh on each connect
    // attempt so a token refresh (via apiClient.refreshTokens) propagates
    // automatically — old sockets close on 401-equivalent and the
    // reconnect loop picks up the new token.
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const params = new URLSearchParams();
    const tokens = useAuthStore.getState().tokens;
    if (tokens?.accessToken) params.set("token", tokens.accessToken);
    if (this.topics.length) params.set("topics", this.topics.join(","));
    const qs = params.toString();
    return `${proto}//${location.host}/api/v1/ws${qs ? `?${qs}` : ""}`;
  }

  connect(): void {
    this.shouldReconnect = true;
    if (this.socket && this.socket.readyState <= WebSocket.OPEN) return;
    // Re-derive on every connect so refreshed tokens take effect.
    const url = this.url || this.deriveUrl();
    this.lastAccessToken =
      useAuthStore.getState().tokens?.accessToken ?? null;
    this.socket = new WebSocket(url);

    // Stage 23 — once the first OPEN event lands, reset the
    // backoff counter so a brief outage doesn't penalise the next
    // legitimate reconnect.
    this.socket.addEventListener("open", () => {
      this.reconnectAttempt = 0;
    });

    this.socket.addEventListener("message", (e) => {
      try {
        const data = JSON.parse(e.data) as WsEvent;
        if (data?.type === "event") {
          this.handlers.forEach((h) => h(data));
        }
      } catch {
        // ignore malformed frames
      }
    });

    this.socket.addEventListener("close", () => {
      this.socket = null;
      if (this.shouldReconnect) {
        // Exponential backoff capped at 30s. ``reconnectAttempt``
        // increments each time we re-enter the loop; it resets on
        // a successful open.
        const delay = Math.min(
          this.reconnectDelay * 2 ** this.reconnectAttempt,
          WebSocketClient.MAX_BACKOFF_MS,
        );
        this.reconnectAttempt += 1;
        this.reconnectTimer = window.setTimeout(() => this.connect(), delay);
      }
    });

    // Subscribe to auth-store changes once so a token refresh forces
    // the live socket to close and the reconnect loop picks the new
    // token up.
    if (this.tokenUnsub === null) {
      this.tokenUnsub = useAuthStore.subscribe((s) => {
        const next = s.tokens?.accessToken ?? null;
        if (next !== this.lastAccessToken && this.socket) {
          this.lastAccessToken = next;
          // Close the live socket; the ``close`` handler above will
          // reconnect with the new token.
          this.socket.close();
        }
      });
    }
  }

  disconnect(): void {
    this.shouldReconnect = false;
    if (this.reconnectTimer) window.clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
    if (this.tokenUnsub) {
      this.tokenUnsub();
      this.tokenUnsub = null;
    }
    this.reconnectAttempt = 0;
    this.socket?.close();
    this.socket = null;
  }

  subscribe(handler: Handler): () => void {
    this.handlers.add(handler);
    return () => this.handlers.delete(handler);
  }
}
