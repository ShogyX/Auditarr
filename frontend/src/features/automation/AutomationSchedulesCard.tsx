/**
 * Stage 5 / Stage 34 — Automation schedules card.
 *
 * Stage 34 rewrites the inner body as a proper cron table with
 * six dedicated columns:
 *   JOB | CRON | LAST RUN | NEXT RUN | STATUS | (actions)
 *
 * Matches the spec's "JOB / CRON / LAST RUN / NEXT RUN / STATUS /
 * Run now per row" layout. The actions column hosts Run / Edit /
 * Toggle / Delete buttons (Run now stays prominent).
 *
 * Four-way state branch (loading / error / empty / data) is
 * preserved from the original card; only the data branch
 * changed shape.
 */

import type { CSSProperties, ReactNode } from "react";

import { Card, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { useConfirm } from "@/components/ui/ConfirmDialog";
import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import {
  EmptyState,
  ErrorState,
  LoadingState,
} from "@/components/ui/States";
import type {
  Schedule,
  useDeleteSchedule,
  useRunSchedule,
  useSchedules,
  useUpdateSchedule,
} from "@/hooks/useAutomation";

import { formatCron, statusClass } from "./automationShared";

export interface AutomationSchedulesCardProps {
  schedules: ReturnType<typeof useSchedules>;
  update: ReturnType<typeof useUpdateSchedule>;
  remove: ReturnType<typeof useDeleteSchedule>;
  run: ReturnType<typeof useRunSchedule>;
  onEdit: (scheduleId: string) => void;
}

export function AutomationSchedulesCard({
  schedules,
  update,
  remove,
  run,
  onEdit,
}: AutomationSchedulesCardProps) {
  const confirm = useConfirm();
  return (
    <Card>
      <CardHead
        title="Schedules"
        subtitle={
          schedules.data ? `${schedules.data.length} configured` : undefined
        }
      />
      <CardBodyFlush>
        {schedules.isLoading ? (
          <div className="px-4 py-6">
            <LoadingState label="Loading…" />
          </div>
        ) : schedules.isError ? (
          <div className="px-4 py-6">
            <ErrorState
              title="Failed to load schedules"
              description={(schedules.error as Error)?.message}
            />
          </div>
        ) : !schedules.data || schedules.data.length === 0 ? (
          <div className="px-4 py-6">
            <EmptyState
              icon="clock"
              title="No schedules yet"
              description="Create a schedule to run scans, healthchecks, or rule evaluations on a cadence."
            />
          </div>
        ) : (
          <ScheduleTable
            rows={schedules.data}
            onToggle={(s) =>
              update.mutate({ id: s.id, patch: { enabled: !s.enabled } })
            }
            onRun={(s) => run.mutate(s.id)}
            onEdit={(s) => onEdit(s.id)}
            onDelete={async (s) => {
              if (
                await confirm({
                  title: `Delete schedule "${s.name}"?`,
                  confirmLabel: "Delete",
                })
              ) {
                remove.mutate(s.id);
              }
            }}
          />
        )}
      </CardBodyFlush>
    </Card>
  );
}

function ScheduleTable({
  rows,
  onRun,
  onEdit,
  onToggle,
  onDelete,
}: {
  rows: Schedule[];
  onRun: (s: Schedule) => void;
  onEdit: (s: Schedule) => void;
  onToggle: (s: Schedule) => void;
  onDelete: (s: Schedule) => void;
}) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table
        style={{
          width: "100%",
          borderCollapse: "collapse",
          tableLayout: "fixed",
          minWidth: 880,
        }}
      >
        <colgroup>
          <col style={{ width: "26%" }} />
          <col style={{ width: 160 }} />
          <col style={{ width: 170 }} />
          <col style={{ width: 170 }} />
          <col style={{ width: 130 }} />
          <col style={{ width: 240 }} />
        </colgroup>
        <thead>
          <tr style={{ background: "var(--surface-2)" }}>
            <Th>Job</Th>
            <Th>Cron</Th>
            <Th>Last run</Th>
            <Th>Next run</Th>
            <Th>Status</Th>
            <Th style={{ textAlign: "right" }}>Actions</Th>
          </tr>
        </thead>
        <tbody>
          {rows.map((s) => (
            <ScheduleRow
              key={s.id}
              s={s}
              onRun={() => onRun(s)}
              onEdit={() => onEdit(s)}
              onToggle={() => onToggle(s)}
              onDelete={() => onDelete(s)}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Th({
  children,
  style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <th
      style={{
        textAlign: "left",
        padding: "10px 12px",
        fontSize: 11,
        fontWeight: 600,
        textTransform: "uppercase",
        letterSpacing: "0.06em",
        color: "var(--muted-2)",
        borderBottom: "1px solid var(--border)",
        ...style,
      }}
    >
      {children}
    </th>
  );
}

function Td({
  children,
  style,
}: {
  children: ReactNode;
  style?: CSSProperties;
}) {
  return (
    <td
      style={{
        padding: "12px",
        fontSize: 13,
        borderBottom: "1px solid var(--border)",
        verticalAlign: "middle",
        ...style,
      }}
    >
      {children}
    </td>
  );
}

function ScheduleRow({
  s,
  onRun,
  onEdit,
  onToggle,
  onDelete,
}: {
  s: Schedule;
  onRun: () => void;
  onEdit: () => void;
  onToggle: () => void;
  onDelete: () => void;
}) {
  return (
    <tr>
      <Td>
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <span
            className="truncate"
            style={{ fontSize: 14, fontWeight: 500 }}
            title={s.name}
          >
            {s.name}
          </span>
          <Tag>{s.job_kind}</Tag>
        </div>
      </Td>
      <Td>
        <span
          style={{
            fontFamily: "var(--font-mono)",
            fontSize: 12.5,
            color: "var(--text-2)",
          }}
          title={JSON.stringify(s.cron)}
        >
          {formatCron(s.cron)}
        </span>
      </Td>
      <Td>
        <span style={{ color: "var(--muted)" }}>
          {s.last_run_at ? new Date(s.last_run_at).toLocaleString() : "—"}
        </span>
      </Td>
      <Td>
        <span style={{ color: "var(--muted)" }}>
          {s.next_run_at ? new Date(s.next_run_at).toLocaleString() : "—"}
        </span>
      </Td>
      <Td>
        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {s.enabled ? <Pill sev="ok">Active</Pill> : <Pill>Paused</Pill>}
          {s.last_status ? (
            <Pill className={statusClass(s.last_status)}>{s.last_status}</Pill>
          ) : null}
        </div>
      </Td>
      <Td style={{ textAlign: "right" }}>
        <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <button
            type="button"
            onClick={onRun}
            className="btn btn-ghost btn-sm"
            title="Run now"
            aria-label={`Run ${s.name} now`}
          >
            <Icon name="play" size={12} />
            <span>Run now</span>
          </button>
          <button
            type="button"
            onClick={onEdit}
            className="btn btn-ghost btn-sm"
            title="Edit schedule"
            aria-label={`Edit ${s.name}`}
          >
            <Icon name="edit" size={12} />
          </button>
          <button
            type="button"
            onClick={onToggle}
            className="btn btn-ghost btn-sm"
            title={s.enabled ? "Pause this schedule" : "Activate this schedule"}
            aria-label={
              s.enabled ? `Pause ${s.name}` : `Activate ${s.name}`
            }
          >
            <Icon name={s.enabled ? "pause" : "play"} size={12} />
          </button>
          <button
            type="button"
            onClick={onDelete}
            className="btn btn-ghost btn-sm btn-danger"
            title="Delete schedule"
            aria-label={`Delete ${s.name}`}
          >
            <Icon name="trash" size={12} />
          </button>
        </div>
      </Td>
    </tr>
  );
}
