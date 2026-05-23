/**
 * Stage 12 audit fix (Issue 17) — Help page is now docs-only.
 *
 * The UpdaterPanel (installed/available version + apply history)
 * moved to the Changelog page so the Help page can stay focused on
 * documentation: search, category tree, page reader. No other
 * behavior changed — the docs nav, search, and page renderer are
 * unchanged.
 *
 * The previous page mixed two distinct mental models — "I need to
 * read about X" (docs) and "what version am I on" (updater) — in
 * one route. The audit flagged that as the root cause for Issue 17;
 * this split lets each surface stand on its own.
 */

import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { Card, CardBody, CardBodyFlush, CardHead } from "@/components/ui/Card";
import { DocBody } from "@/components/ui/DocBody";
import { Icon } from "@/components/ui/Icon";
import { Pill, Tag } from "@/components/ui/Pill";
import { EmptyState, ErrorState, LoadingState } from "@/components/ui/States";
import {
  useDocCategories,
  useDocPage,
  useDocSearch,
  type DocSearchHit,
  type DocSummary,
} from "@/hooks/useDocs";
import { useHelpKey } from "@/hooks/useHelpKey";
import { cn } from "@/lib/cn";

export function HelpPage() {
  useHelpKey("help.docs");

  const location = useLocation();
  const navigate = useNavigate();
  const categories = useDocCategories();

  const initialId = location.hash ? location.hash.slice(1) : null;
  const [selectedId, setSelectedId] = useState<string | null>(initialId);
  const [query, setQuery] = useState("");

  // Stage 18 — no longer auto-select the first page. When the
  // URL has no hash, render a category landing grid instead. The
  // operator chooses a page from the grid (or sidebar) to switch
  // into the 2-pane reader.

  // Update the URL hash so links to specific pages survive
  // reloads/share. Clearing the selection drops the hash —
  // react-router v6 treats ``navigate("")`` as "current URL"
  // (a no-op), so we have to construct the target explicitly
  // to actually drop the hash.
  useEffect(() => {
    if (selectedId) {
      navigate(`#${selectedId}`, { replace: true });
    } else if (location.hash) {
      navigate(
        { pathname: location.pathname, search: location.search, hash: "" },
        { replace: true },
      );
    }
  }, [selectedId, location.hash, location.pathname, location.search, navigate]);

  const isSearching = query.trim().length > 0;
  const isLanding = selectedId === null && !isSearching;
  const searchHits = useDocSearch(query);

  return (
    <>
      {/* Stage 12: title trimmed from "Help & updates" to "Help" —
          the "updates" half moved to the Changelog page. */}
      <PageHeader
        title="Help & docs"
        sub="Auditarr renders its own docs from the docs/ folder. Press ⌘/ on any page for context-aware help."
      />
      <div className="p-6 flex flex-col gap-4">
        {/* Stage 18 — search input lives above the landing/reader
            switch so it's always reachable. Typing flips the page
            into search-results mode regardless of the prior state. */}
        <div className="relative max-w-md">
          <Icon
            name="search"
            size={14}
            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search docs…"
            className={cn(
              "w-full h-9 pl-8 pr-3 text-[13px]",
              "bg-surface-2 border border-border rounded-md",
              "focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent",
              "placeholder:text-muted-2",
            )}
          />
        </div>

        {isSearching ? (
          <Card>
            <CardBodyFlush>
              <SearchResults
                isLoading={searchHits.isLoading}
                hits={searchHits.data}
                onSelect={(id) => {
                  setSelectedId(id);
                  setQuery("");
                }}
              />
            </CardBodyFlush>
          </Card>
        ) : isLanding ? (
          <CategoryLanding
            categories={categories.data}
            isLoading={categories.isLoading}
            onSelect={setSelectedId}
          />
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-[280px_minmax(0,1fr)] gap-6">
            <DocsNav
              categories={categories.data}
              isLoading={categories.isLoading}
              selectedId={selectedId}
              onSelect={setSelectedId}
              query={query}
              onQuery={setQuery}
            />
            <DocPageView pageId={selectedId} onClearSelection={() => setSelectedId(null)} />
          </div>
        )}
      </div>
    </>
  );
}

/** Stage 18 — the design's landing grid: each category becomes a
 *  card whose body lists the docs inside as click-through rows. */
function CategoryLanding({
  categories,
  isLoading,
  onSelect,
}: {
  categories: Record<string, DocSummary[]> | undefined;
  isLoading: boolean;
  onSelect: (id: string) => void;
}) {
  if (isLoading) {
    return <LoadingState label="Loading docs…" />;
  }
  if (!categories || Object.keys(categories).length === 0) {
    return (
      <EmptyState
        icon="info"
        title="No documentation"
        description="Drop Markdown files into the docs/ directory and reload."
      />
    );
  }
  const ordered = Object.keys(categories).sort((a, b) => a.localeCompare(b));
  return (
    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      {ordered.map((category) => {
        const pages = (categories[category] ?? [])
          .slice()
          .sort((a, b) => a.title.localeCompare(b.title));
        return (
          <div className="card" key={category}>
            <div className="card-h">
              <span className="ttl">{category}</span>
              <span className="sub">{pages.length} {pages.length === 1 ? "page" : "pages"}</span>
            </div>
            <div className="card-b" style={{ padding: 0 }}>
              {pages.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => onSelect(p.id)}
                  className={cn(
                    "w-full text-left px-4 py-2.5 text-[13px]",
                    "border-b border-border last:border-b-0",
                    "hover:bg-[var(--hover)] transition-colors",
                    "flex items-center justify-between gap-2",
                  )}
                >
                  <span className="truncate">{p.title}</span>
                  <Icon name="chev_right" size={12} className="text-muted-2 shrink-0" />
                </button>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function DocsNav({
  categories,
  isLoading,
  selectedId,
  onSelect,
  query,
  onQuery,
}: {
  categories: Record<string, DocSummary[]> | undefined;
  isLoading: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
  query: string;
  onQuery: (q: string) => void;
}) {
  const search = useDocSearch(query);

  return (
    <Card className="lg:sticky lg:top-6 self-start">
      <div className="px-3 pt-3 pb-2">
        <div className="relative">
          <Icon
            name="search"
            size={14}
            className="absolute left-2.5 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => onQuery(e.target.value)}
            placeholder="Search docs…"
            className={cn(
              "w-full h-8 pl-8 pr-2 text-[13px]",
              "bg-surface-2 border border-border rounded-md",
              "focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent",
              "placeholder:text-muted-2",
            )}
          />
        </div>
      </div>
      <CardBodyFlush>
        {query.trim().length > 0 ? (
          <SearchResults isLoading={search.isLoading} hits={search.data} onSelect={onSelect} />
        ) : (
          <CategoryTree
            categories={categories}
            isLoading={isLoading}
            selectedId={selectedId}
            onSelect={onSelect}
          />
        )}
      </CardBodyFlush>
    </Card>
  );
}

function CategoryTree({
  categories,
  isLoading,
  selectedId,
  onSelect,
}: {
  categories: Record<string, DocSummary[]> | undefined;
  isLoading: boolean;
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  const ordered = useMemo(
    () => (categories ? Object.keys(categories).sort((a, b) => a.localeCompare(b)) : []),
    [categories],
  );

  if (isLoading) return <LoadingState label="Loading docs…" />;
  if (!categories || ordered.length === 0) {
    return (
      <EmptyState
        icon="info"
        title="No documentation"
        description="Drop Markdown files into the docs/ directory and reload."
      />
    );
  }

  return (
    <div className="pb-2">
      {ordered.map((category) => {
        const pages = categories[category] ?? [];
        return (
          <div key={category} className="mt-1">
            <div className="px-3 py-1.5 text-[10.5px] uppercase tracking-[0.08em] text-muted-2 font-semibold">
              {category}
            </div>
            {pages
              .slice()
              .sort((a, b) => a.title.localeCompare(b.title))
              .map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => onSelect(p.id)}
                  className={cn(
                    "w-full text-left px-3 h-8 text-[12.5px] truncate flex items-center",
                    "hover:bg-[var(--hover)] transition-colors",
                    selectedId === p.id
                      ? "bg-[var(--active)] text-text font-medium"
                      : "text-text-2",
                  )}
                  title={p.title}
                >
                  {p.title}
                </button>
              ))}
          </div>
        );
      })}
    </div>
  );
}

function SearchResults({
  isLoading,
  hits,
  onSelect,
}: {
  isLoading: boolean;
  hits: DocSearchHit[] | undefined;
  onSelect: (id: string) => void;
}) {
  if (isLoading) return <LoadingState label="Searching…" />;
  if (!hits || hits.length === 0) {
    return (
      <EmptyState
        icon="search"
        title="No matches"
        description="Try a different query, or browse by category."
      />
    );
  }
  return (
    <div className="pb-2">
      {hits.map((hit) => (
        <button
          key={hit.page_id}
          type="button"
          onClick={() => onSelect(hit.page_id)}
          className={cn(
            "w-full text-left px-3 py-2.5 border-b border-border last:border-b-0",
            "hover:bg-[var(--hover)] transition-colors",
          )}
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-[12.5px] font-medium truncate">{hit.title}</span>
            <Tag>{hit.category}</Tag>
          </div>
          {/* Stage 13 audit fix (Issue 21): excerpt rendering. The
              backend search index already weights body content
              (_BODY_WEIGHT = 1.0 in backend/app/documentation/search.py)
              and the DocSearchHit type carries the surrounding text
              in ``excerpt``. The excerpt was already rendered here
              prior to Stage 13 — Stage 13 only refines the styling
              to match the audit's exact spec (text-muted-2 / mt-0.5
              / 11px) so the excerpt reads as clearly subordinate
              "supporting text" relative to the title. The functional
              fix (content-aware search WITH visible excerpt) was
              already in place. */}
          <div className="text-[11px] text-muted-2 mt-0.5 line-clamp-2">
            {hit.excerpt}
          </div>
        </button>
      ))}
    </div>
  );
}

function DocPageView({
  pageId,
  onClearSelection,
}: {
  pageId: string | null;
  onClearSelection?: () => void;
}) {
  const page = useDocPage(pageId);

  if (!pageId) {
    return (
      <Card>
        <CardBody>
          <EmptyState
            icon="info"
            title="Select a page"
            description="Pick a topic from the left, or use search."
          />
        </CardBody>
      </Card>
    );
  }
  if (page.isLoading) {
    return (
      <Card>
        <CardBody>
          <LoadingState label="Loading page…" />
        </CardBody>
      </Card>
    );
  }
  if (page.isError || !page.data) {
    return (
      <Card>
        <CardBody>
          <ErrorState
            title="Page not found"
            description={(page.error as Error | undefined)?.message}
          />
        </CardBody>
      </Card>
    );
  }

  return (
    <Card>
      <CardHead
        title={
          <span className="inline-flex items-center gap-2">
            {onClearSelection ? (
              <button
                type="button"
                onClick={onClearSelection}
                className="text-[11.5px] text-muted hover:text-text inline-flex items-center gap-1"
                title="Back to all categories"
              >
                <Icon name="chev_left" size={12} />
                Categories
              </button>
            ) : null}
            <Tag>{page.data.category}</Tag>
            <span className="truncate">{page.data.title}</span>
          </span>
        }
        actions={
          page.data.help_contexts[0] ? (
            <Pill className="font-mono">{page.data.help_contexts[0]}</Pill>
          ) : null
        }
      />
      <CardBody>
        <DocBody html={page.data.body_html} />
        {page.data.related.length > 0 ? (
          <div className="border-t border-border pt-4 mt-6 flex flex-wrap items-center gap-2">
            <span className="text-[11.5px] uppercase tracking-wide text-muted font-semibold">
              Related
            </span>
            {page.data.related.map((r) => (
              <Tag key={r}>{r}</Tag>
            ))}
          </div>
        ) : null}
      </CardBody>
    </Card>
  );
}
