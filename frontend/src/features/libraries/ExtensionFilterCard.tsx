/**
 * v1.11 — Libraries page → Extension filter card.
 *
 * Surfaces every extension the static classifier knows plus any
 * operator-defined overrides. Each row shows:
 *
 *   - The extension (`.mkv`, `.srt`, etc.)
 *   - Its default category (media / subtitle / image / metadata / junk / unknown)
 *   - A "Probed" badge — green when the scanner will run ffprobe
 *     on that extension, muted otherwise (so the operator can see
 *     "what ffprobe scans vs what's counted but skipped")
 *   - Two actions: probe override (force / skip / auto) and
 *     disposition (auto / ignore / stats_only / malicious / accepted)
 *
 * The "auto" probe value clears the override so the scanner falls
 * back to the static classifier ("probe iff category == media").
 */

import { useMemo, useState } from "react";

import { Card, CardBody, CardHead } from "@/components/ui/Card";
import { Icon } from "@/components/ui/Icon";
import { Pill } from "@/components/ui/Pill";
import { EmptyState, LoadingState } from "@/components/ui/States";
import {
  useClassifierExtensions,
  useDeleteExtensionRule,
  useUpsertExtensionRule,
  type ClassifierExtensionRow,
} from "@/hooks/useExtensionRules";

const CATEGORY_ORDER = [
  "media",
  "subtitle",
  "image",
  "metadata",
  "junk",
  "unknown",
];

const CATEGORY_LABEL: Record<string, string> = {
  media: "Media",
  subtitle: "Subtitles",
  image: "Images",
  metadata: "Metadata",
  junk: "Junk",
  unknown: "Unknown / custom",
};

const CATEGORY_HINT: Record<string, string> = {
  media: "Video + audio containers. ffprobe runs by default.",
  subtitle: "Sidecar subtitle formats. Indexed; ffprobe skipped.",
  image: "Artwork / posters / thumbnails. Indexed; ffprobe skipped.",
  metadata: "NFO / XML / JSON sidecars. Indexed; ffprobe skipped.",
  junk: "Apple-Double, Thumbs.db, partial downloads. Indexed but ignored by rules.",
  unknown:
    "Extensions the static classifier doesn't recognise. Only show up here once you've created an override.",
};

export function ExtensionFilterCard() {
  const data = useClassifierExtensions();
  const upsert = useUpsertExtensionRule();
  const del = useDeleteExtensionRule();

  // Filter chip state — toggles narrow the visible category groups.
  const [activeCategories, setActiveCategories] = useState<Set<string>>(
    new Set(CATEGORY_ORDER),
  );

  const groups = useMemo(() => {
    const byCat = new Map<string, ClassifierExtensionRow[]>();
    for (const g of data.data?.groups ?? []) {
      byCat.set(g.category, g.extensions);
    }
    return CATEGORY_ORDER.map((cat) => ({
      category: cat,
      extensions: byCat.get(cat) ?? [],
    }));
  }, [data.data]);

  function toggleCategory(cat: string) {
    setActiveCategories((prev) => {
      const next = new Set(prev);
      if (next.has(cat)) next.delete(cat);
      else next.add(cat);
      // Empty set is unfriendly — re-select everything if user
      // toggled off the last one.
      if (next.size === 0) return new Set(CATEGORY_ORDER);
      return next;
    });
  }

  function handleProbeChange(
    row: ClassifierExtensionRow,
    next: "auto" | "force" | "skip",
  ) {
    if (next === "auto") {
      // No existing override — nothing to do; both ``auto`` cases
      // are idempotent.
      if (!row.rule_id && !row.user_probe_override) return;
      // Existing row — clear the override via the sentinel string.
      upsert.mutate({
        extension: row.extension,
        ruleId: row.rule_id,
        probeOverride: "clear",
      });
      return;
    }
    upsert.mutate({
      extension: row.extension,
      ruleId: row.rule_id,
      probeOverride: next,
    });
  }

  function handleDispositionChange(
    row: ClassifierExtensionRow,
    next: string,
  ) {
    if (next === "auto") {
      if (!row.rule_id) return;
      // The PATCH API doesn't let us "clear" the disposition (NOT NULL
      // on the model). So "auto" is implemented by deleting the row
      // when nothing else is customised; otherwise just relax it.
      if (!row.user_probe_override && !row.user_category_override) {
        del.mutate(row.rule_id);
      } else {
        upsert.mutate({
          extension: row.extension,
          ruleId: row.rule_id,
          disposition: "stats_only",
        });
      }
      return;
    }
    upsert.mutate({
      extension: row.extension,
      ruleId: row.rule_id,
      disposition: next,
    });
  }

  function handleCategoryChange(
    row: ClassifierExtensionRow,
    next: "auto" | "subtitle" | "image" | "metadata" | "junk",
  ) {
    if (next === "auto") {
      // No remaining override → delete the row so the static
      // classifier takes over again.
      if (
        row.rule_id &&
        !row.user_probe_override &&
        (row.user_disposition === "stats_only" || row.user_disposition === null)
      ) {
        del.mutate(row.rule_id);
        return;
      }
      if (!row.rule_id) return;
      upsert.mutate({
        extension: row.extension,
        ruleId: row.rule_id,
        categoryOverride: "clear",
      });
      return;
    }
    upsert.mutate({
      extension: row.extension,
      ruleId: row.rule_id,
      categoryOverride: next,
    });
  }

  function handleAddExtension(
    category: "subtitle" | "image" | "metadata" | "junk",
    rawExt: string,
  ) {
    const ext = rawExt.trim().replace(/^\./, "").toLowerCase();
    if (!ext) return;
    upsert.mutate({
      extension: ext,
      ruleId: null,
      categoryOverride: category,
    });
  }

  return (
    <Card>
      <CardHead
        title="Extension filter"
        subtitle="Per-file-type scanner policy"
      />
      <CardBody>
        <p className="text-[13px] text-muted mb-3">
          Every extension the classifier knows about. Adjust whether
          ffprobe scans it (probe) and how the rule engine treats
          matching files (disposition). Probe = <em>auto</em> uses the
          default behaviour (probe only{" "}
          <span className="font-medium">Media</span> extensions).
        </p>

        <div className="flex flex-wrap gap-2 mb-4">
          {CATEGORY_ORDER.map((cat) => {
            const active = activeCategories.has(cat);
            return (
              <button
                key={cat}
                type="button"
                className={`pill ${active ? "" : "pill-muted"}`}
                onClick={() => toggleCategory(cat)}
                title={CATEGORY_HINT[cat]}
                style={{
                  cursor: "pointer",
                  opacity: active ? 1 : 0.55,
                }}
              >
                {CATEGORY_LABEL[cat]}
              </button>
            );
          })}
        </div>

        {data.isLoading ? (
          <LoadingState label="Loading classifier…" />
        ) : data.isError ? (
          <EmptyState
            title="Couldn't load extensions"
            description={(data.error as Error | undefined)?.message}
          />
        ) : (
          <div className="flex flex-col gap-4">
            {groups.map((group) =>
              activeCategories.has(group.category) ? (
                <ExtensionGroup
                  key={group.category}
                  category={group.category}
                  extensions={group.extensions}
                  pending={upsert.isPending || del.isPending}
                  onProbe={handleProbeChange}
                  onDisposition={handleDispositionChange}
                  onCategory={handleCategoryChange}
                  onAddExtension={handleAddExtension}
                />
              ) : null,
            )}
          </div>
        )}
      </CardBody>
    </Card>
  );
}

function ExtensionGroup({
  category,
  extensions,
  pending,
  onProbe,
  onDisposition,
  onCategory,
  onAddExtension,
}: {
  category: string;
  extensions: ClassifierExtensionRow[];
  pending: boolean;
  onProbe: (
    row: ClassifierExtensionRow,
    next: "auto" | "force" | "skip",
  ) => void;
  onDisposition: (row: ClassifierExtensionRow, next: string) => void;
  onCategory: (
    row: ClassifierExtensionRow,
    next: "auto" | "subtitle" | "image" | "metadata" | "junk",
  ) => void;
  onAddExtension: (
    category: "subtitle" | "image" | "metadata" | "junk",
    raw: string,
  ) => void;
}) {
  const probedCount = extensions.filter((e) => e.effective_probed).length;
  // Only categories where the API accepts a category_override can take
  // a user-added extension; media + unknown stay read-only.
  const canAdd =
    category === "subtitle" ||
    category === "image" ||
    category === "metadata" ||
    category === "junk";
  return (
    <section>
      <header className="flex items-center justify-between mb-2">
        <h4 className="text-[13px] font-medium flex items-center gap-2">
          {CATEGORY_LABEL[category]}
          <span className="text-[11px] text-muted-2 font-mono">
            {extensions.length} ext · {probedCount} probed
          </span>
        </h4>
        <span className="text-[11px] text-muted">
          {CATEGORY_HINT[category]}
        </span>
      </header>
      {extensions.length === 0 ? (
        <p className="text-[12px] text-muted-2">No extensions in this bucket.</p>
      ) : (
        <div
          className="flex flex-wrap gap-1.5"
          data-category={category}
          data-testid={`ext-group-${category}`}
        >
          {extensions.map((row) => (
            <ExtensionChip
              key={row.extension}
              row={row}
              pending={pending}
              onProbe={onProbe}
              onDisposition={onDisposition}
              onCategory={onCategory}
            />
          ))}
        </div>
      )}
      {canAdd ? (
        <AddExtensionForm
          category={category as "subtitle" | "image" | "metadata" | "junk"}
          pending={pending}
          onAdd={onAddExtension}
        />
      ) : null}
    </section>
  );
}

function AddExtensionForm({
  category,
  pending,
  onAdd,
}: {
  category: "subtitle" | "image" | "metadata" | "junk";
  pending: boolean;
  onAdd: (
    category: "subtitle" | "image" | "metadata" | "junk",
    raw: string,
  ) => void;
}) {
  const [value, setValue] = useState("");
  return (
    <form
      className="ext-add-row"
      onSubmit={(e) => {
        e.preventDefault();
        if (!value.trim()) return;
        onAdd(category, value);
        setValue("");
      }}
      data-testid={`ext-add-${category}`}
    >
      <input
        type="text"
        className="input"
        placeholder={`Add extension to ${CATEGORY_LABEL[category]} (e.g. .ttml)`}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        disabled={pending}
        spellCheck={false}
        autoComplete="off"
        maxLength={32}
      />
      <button
        type="submit"
        className="btn btn-ghost btn-sm"
        disabled={pending || !value.trim()}
      >
        <Icon name="plus" size={12} />
        <span className="ml-1">Add</span>
      </button>
    </form>
  );
}

function ExtensionChip({
  row,
  pending,
  onProbe,
  onDisposition,
  onCategory,
}: {
  row: ClassifierExtensionRow;
  pending: boolean;
  onProbe: (
    row: ClassifierExtensionRow,
    next: "auto" | "force" | "skip",
  ) => void;
  onDisposition: (row: ClassifierExtensionRow, next: string) => void;
  onCategory: (
    row: ClassifierExtensionRow,
    next: "auto" | "subtitle" | "image" | "metadata" | "junk",
  ) => void;
}) {
  const [open, setOpen] = useState(false);
  const probedVisual = row.effective_probed;
  const customised =
    row.rule_id !== null &&
    (row.user_probe_override !== null ||
      row.user_disposition !== null ||
      row.user_category_override !== null);

  return (
    <div
      className="ext-chip"
      data-customised={customised ? "true" : undefined}
      data-probed={probedVisual ? "true" : "false"}
    >
      <button
        type="button"
        className="ext-chip-btn"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        title={
          customised
            ? `Override: probe=${row.user_probe_override ?? "auto"} · category=${row.user_category_override ?? "auto"} · disposition=${row.user_disposition ?? "auto"}`
            : `Default: ${row.default_category} · ${row.default_probed ? "probed" : "not probed"}`
        }
      >
        <Icon
          name={probedVisual ? "check" : "minus"}
          size={11}
        />
        <span className="mono">.{row.extension}</span>
        {customised ? <span className="ext-chip-dot" /> : null}
      </button>
      {open ? (
        <div className="ext-chip-pop">
          <div className="ext-chip-row">
            <span className="ext-chip-label">ffprobe</span>
            <select
              className="select"
              disabled={pending}
              value={row.user_probe_override ?? "auto"}
              onChange={(e) =>
                onProbe(
                  row,
                  e.target.value as "auto" | "force" | "skip",
                )
              }
            >
              <option value="auto">auto ({row.default_probed ? "scan" : "skip"})</option>
              <option value="force">force scan</option>
              <option value="skip">force skip</option>
            </select>
          </div>
          <div className="ext-chip-row">
            <span className="ext-chip-label">category</span>
            <select
              className="select"
              disabled={pending || row.default_category === "media"}
              value={row.user_category_override ?? "auto"}
              onChange={(e) =>
                onCategory(
                  row,
                  e.target.value as
                    | "auto"
                    | "subtitle"
                    | "image"
                    | "metadata"
                    | "junk",
                )
              }
              title={
                row.default_category === "media"
                  ? "Media-classified extensions can't be re-categorised — would skip ffprobe."
                  : undefined
              }
            >
              <option value="auto">auto ({row.default_category})</option>
              <option value="subtitle">subtitle</option>
              <option value="image">image</option>
              <option value="metadata">metadata</option>
              <option value="junk">junk</option>
            </select>
          </div>
          <div className="ext-chip-row">
            <span className="ext-chip-label">disposition</span>
            <select
              className="select"
              disabled={pending}
              value={row.user_disposition ?? "auto"}
              onChange={(e) => onDisposition(row, e.target.value)}
            >
              <option value="auto">auto</option>
              <option value="stats_only">stats_only</option>
              <option value="ignore">ignore</option>
              <option value="accepted">accepted</option>
              <option value="malicious">malicious</option>
            </select>
          </div>
          <Pill>
            {row.effective_category}
            {row.user_category_override ? " (override)" : ""}
          </Pill>
        </div>
      ) : null}
    </div>
  );
}
