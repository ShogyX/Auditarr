/**
 * ProactivePanel — Settings tab for the v1.10 OperatorContext.
 *
 * Backend exposes ``GET /rules/operator-context`` + ``PATCH
 * /rules/operator-context`` (admin-only). This panel surfaces:
 *
 *   • Server specs the operator must self-report: max_upload_mbps,
 *     transcoder hardware (string), transcoder hardware model
 *     (free text), concurrent users avg.
 *   • Auto-approval policy: opt-in toggle, routing target enum
 *     (in_process / plex / tdarr / jellyfin), max concurrent items.
 *   • AI customization: system prompt and extra context.
 *
 * The proactive engine reads these on every tick; the AI
 * suggestion service injects them into the LLM prompt.
 */
import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { apiClient } from "@/services/apiClient";
import { toast } from "@/lib/toast";

interface OperatorContext {
  max_upload_mbps: number | null;
  transcoder_hw: string | null;
  transcoder_hw_model: string | null;
  concurrent_users_avg: number | null;
  auto_approve_suggestions: boolean;
  auto_approve_routing_target: string;
  auto_approve_max_concurrent_items: number;
  ai_system_prompt: string | null;
  ai_extra_context: string | null;
  known_clients: unknown[];
  last_analyzed_at: string | null;
}

type Patch = Partial<OperatorContext>;

const TRANSCODER_HW_OPTIONS = [
  { value: "", label: "(none — CPU only)" },
  { value: "igpu", label: "Intel iGPU (Quick Sync)" },
  { value: "intel-quicksync", label: "Intel Quick Sync (discrete)" },
  { value: "nvidia", label: "NVIDIA NVENC" },
  { value: "amd", label: "AMD VCN" },
  { value: "apple", label: "Apple VideoToolbox" },
];

const ROUTING_TARGETS = [
  { value: "in_process", label: "In-process (Auditarr ffmpeg)" },
  { value: "plex", label: "Plex Optimizer" },
  { value: "tdarr", label: "Tdarr" },
  { value: "jellyfin", label: "Jellyfin" },
];

export function ProactivePanel() {
  const queryClient = useQueryClient();
  const query = useQuery({
    queryKey: ["operator-context"],
    queryFn: () => apiClient.get<OperatorContext>("/rules/operator-context"),
    staleTime: 30_000,
  });

  const [draft, setDraft] = useState<Patch>({});

  // Seed draft from server response on first successful load.
  useEffect(() => {
    if (query.data && Object.keys(draft).length === 0) {
      setDraft({});
    }
  }, [query.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const patchMutation = useMutation({
    mutationFn: (body: Patch) =>
      apiClient.patch<OperatorContext>("/rules/operator-context", body),
    onSuccess: () => {
      toast("Operator context saved.", "ok");
      setDraft({});
      queryClient.invalidateQueries({ queryKey: ["operator-context"] });
    },
    onError: (err: Error) => {
      toast(`Save failed: ${err.message}`, "error");
    },
  });

  const data = query.data;
  const dirty = Object.keys(draft).length > 0;

  if (query.isLoading) {
    return (
      <div className="card">
        <div className="card-b" style={{ color: "var(--muted)" }}>
          Loading operator context…
        </div>
      </div>
    );
  }

  if (query.isError) {
    return (
      <div className="card">
        <div
          className="card-b"
          style={{ color: "var(--sev-error)", fontSize: 13 }}
        >
          Failed to load operator context:{" "}
          {(query.error as Error).message}
        </div>
      </div>
    );
  }
  if (!data) return null;

  function effective<K extends keyof OperatorContext>(key: K): OperatorContext[K] {
    return (draft[key] !== undefined ? draft[key] : data![key]) as OperatorContext[K];
  }

  function set<K extends keyof OperatorContext>(
    key: K,
    value: OperatorContext[K],
  ) {
    setDraft((prev) => {
      const next = { ...prev, [key]: value };
      // ``undefined`` clears the pending change.
      if (value === data![key]) delete next[key];
      return next;
    });
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="card">
        <header className="card-h">
          <div>
            <div className="ttl">Server specs</div>
            <div className="sub">
              The proactive engine reads these on every tick so suggestions
              are calibrated to your hardware and bandwidth.
            </div>
          </div>
        </header>
        <div className="card-b" style={{ display: "grid", gap: 16 }}>
          <SettingRow
            label="Max upload (Mbps)"
            hint="Auditarr flags files exceeding 80% of this ceiling."
          >
            <input
              type="number"
              min={1}
              max={100_000}
              className="input"
              style={{ maxWidth: 200 }}
              value={effective("max_upload_mbps") ?? ""}
              onChange={(e) =>
                set(
                  "max_upload_mbps",
                  e.target.value === ""
                    ? null
                    : Math.max(1, Number(e.target.value)),
                )
              }
            />
          </SettingRow>
          <SettingRow
            label="Transcoder hardware"
            hint="What's available for accelerated transcoding."
          >
            <select
              className="input"
              style={{ maxWidth: 320 }}
              value={effective("transcoder_hw") ?? ""}
              onChange={(e) =>
                set("transcoder_hw", e.target.value || null)
              }
            >
              {TRANSCODER_HW_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </SettingRow>
          <SettingRow
            label="Hardware model"
            hint='Free-text (e.g. "RTX 3060", "Apple M2 Pro").'
          >
            <input
              type="text"
              className="input"
              style={{ maxWidth: 320 }}
              value={effective("transcoder_hw_model") ?? ""}
              onChange={(e) =>
                set("transcoder_hw_model", e.target.value || null)
              }
            />
          </SettingRow>
          <SettingRow
            label="Concurrent users (avg)"
            hint="Used by the proactive engine to weigh suggestions."
          >
            <input
              type="number"
              min={1}
              max={1000}
              className="input"
              style={{ maxWidth: 160 }}
              value={effective("concurrent_users_avg") ?? ""}
              onChange={(e) =>
                set(
                  "concurrent_users_avg",
                  e.target.value === ""
                    ? null
                    : Math.max(1, Number(e.target.value)),
                )
              }
            />
          </SettingRow>
        </div>
      </section>

      <section className="card">
        <header className="card-h">
          <div>
            <div className="ttl">Auto-approval policy</div>
            <div className="sub">
              Opt in to let the engine deploy look-ahead suggestions
              automatically — capped by the concurrent-items ceiling.
            </div>
          </div>
        </header>
        <div className="card-b" style={{ display: "grid", gap: 16 }}>
          <SettingRow
            label="Auto-approve eligible suggestions"
            hint="Currently only the TV look-ahead heuristic emits eligible suggestions."
          >
            <Toggle
              on={effective("auto_approve_suggestions") ?? false}
              onChange={(v) => set("auto_approve_suggestions", v)}
            />
          </SettingRow>
          <SettingRow
            label="Routing target"
            hint="Where auto-deployed rules send their work."
          >
            <select
              className="input"
              style={{ maxWidth: 320 }}
              value={effective("auto_approve_routing_target") ?? "in_process"}
              onChange={(e) =>
                set("auto_approve_routing_target", e.target.value)
              }
            >
              {ROUTING_TARGETS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </SettingRow>
          <SettingRow
            label="Max concurrent items"
            hint="Once this many auto-deployed rules are live, the engine waits."
          >
            <input
              type="number"
              min={1}
              max={50}
              className="input"
              style={{ maxWidth: 120 }}
              value={effective("auto_approve_max_concurrent_items") ?? 2}
              onChange={(e) =>
                set(
                  "auto_approve_max_concurrent_items",
                  Math.max(1, Number(e.target.value || 2)),
                )
              }
            />
          </SettingRow>
        </div>
      </section>

      <section className="card">
        <header className="card-h">
          <div>
            <div className="ttl">AI customization</div>
            <div className="sub">
              Operator-supplied prompt + context the AI suggestion service
              appends to the safety prompt on every call.
            </div>
          </div>
        </header>
        <div className="card-b" style={{ display: "grid", gap: 16 }}>
          <SettingRow
            label="System prompt"
            hint="Appended after the safety constraints. Max 8 KB."
          >
            <textarea
              className="input"
              rows={4}
              value={effective("ai_system_prompt") ?? ""}
              onChange={(e) =>
                set("ai_system_prompt", e.target.value || null)
              }
              placeholder='e.g. "Prefer set_severity + add_tag over destructive actions. My remote viewers are bandwidth-constrained."'
            />
          </SettingRow>
          <SettingRow
            label="Extra context"
            hint="Free-form notes the LLM ingests as part of the user payload."
          >
            <textarea
              className="input"
              rows={3}
              value={effective("ai_extra_context") ?? ""}
              onChange={(e) =>
                set("ai_extra_context", e.target.value || null)
              }
              placeholder='e.g. "Operator runs a remote-watching family of 5; uplink is 100 Mbps."'
            />
          </SettingRow>
          <div style={{ fontSize: 12, color: "var(--muted)" }}>
            {data.known_clients?.length
              ? `${data.known_clients.length} client${data.known_clients.length === 1 ? "" : "s"} tracked`
              : "No clients tracked yet"}
            {data.last_analyzed_at
              ? ` · last analyzed ${new Date(data.last_analyzed_at).toLocaleString()}`
              : ""}
          </div>
        </div>
      </section>

      <div
        style={{
          position: "sticky",
          bottom: 0,
          padding: "12px 16px",
          background: "var(--surface)",
          border: "1px solid var(--border)",
          borderRadius: "var(--radius)",
          display: "flex",
          justifyContent: "flex-end",
          gap: 8,
        }}
      >
        <button
          type="button"
          className="btn btn-ghost"
          disabled={!dirty || patchMutation.isPending}
          onClick={() => setDraft({})}
        >
          Revert
        </button>
        <button
          type="button"
          className="btn btn-primary"
          disabled={!dirty || patchMutation.isPending}
          onClick={() => patchMutation.mutate(draft)}
        >
          {patchMutation.isPending ? "Saving…" : "Save"}
        </button>
      </div>
    </div>
  );
}

function SettingRow({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div
      style={{
        display: "grid",
        gridTemplateColumns: "260px 1fr",
        gap: 24,
        alignItems: "start",
      }}
    >
      <div>
        <div style={{ fontSize: 13, fontWeight: 500 }}>{label}</div>
        {hint ? (
          <div
            style={{
              fontSize: 12,
              color: "var(--muted)",
              marginTop: 4,
              lineHeight: 1.4,
            }}
          >
            {hint}
          </div>
        ) : null}
      </div>
      <div>{children}</div>
    </div>
  );
}

function Toggle({
  on,
  onChange,
}: {
  on: boolean;
  onChange: (v: boolean) => void;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={on}
      onClick={() => onChange(!on)}
      style={{
        width: 40,
        height: 22,
        borderRadius: 99,
        background: on ? "var(--accent)" : "var(--surface-sunk)",
        border: `1px solid ${on ? "var(--accent)" : "var(--border)"}`,
        position: "relative",
        cursor: "pointer",
        transition: "background 0.12s ease",
        padding: 0,
      }}
    >
      <span
        style={{
          position: "absolute",
          top: 2,
          left: on ? 20 : 2,
          width: 16,
          height: 16,
          background: on ? "var(--accent-fg)" : "var(--text)",
          borderRadius: 99,
          transition: "left 0.12s ease",
        }}
      />
    </button>
  );
}
