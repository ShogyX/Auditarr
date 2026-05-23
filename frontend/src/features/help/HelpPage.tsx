/**
 * Stage 26 — Help & docs.
 *
 * Card-only landing: every category renders as a card in a 3-column
 * responsive grid (3 → 2 → 1 at the standard breakpoints), and the
 * card body lists the pages inside as clickable rows. Picking a row
 * opens the page in a slide-in Drawer; there is no 2-pane reader
 * mode any more. Search ranks against title / category / summary /
 * body via the existing backend ``/docs/search`` endpoint.
 *
 * Quick-start categories ("getting-started", "overview") float to
 * the front so introductory material is the first thing operators
 * see.
 */

import { useEffect, useMemo, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { PageHeader } from "@/components/shell/PageHeader";
import { Drawer, DrawerBody, DrawerHead } from "@/components/ui/Drawer";
import { Card, CardBody } from "@/components/ui/Card";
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

/** Categories Auditarr ships docs for. The order here is the order
 *  cards render in. Quick-start material first; reference deep
 *  end last. Categories not listed here fall in alphabetically
 *  after the explicit list. */
const CATEGORY_ORDER: string[] = [
  "getting-started",
  "overview",
  "general",
  "guide",
  "dashboard",
  "files",
  "rules",
  "automation",
  "optimization",
  "integrations",
  "notifications",
  "playback",
  "plugins",
  "settings",
  "account",
  "security",
  "system",
  "updater",
  "reference",
];

/** Pages whose IDs match these patterns sort to the top of their
 *  category. Quick-start / intro material first. */
const INTRO_PAGE_HINTS = [
  /\/installation$/i,
  /\/first-scan$/i,
  /\/quick.*start/i,
  /\/getting-started/i,
  /\/overview$/i,
  /\/introduction/i,
];

function categoryRank(name: string): number {
  const idx = CATEGORY_ORDER.indexOf(name.toLowerCase());
  return idx === -1 ? 999 : idx;
}

function pageRank(p: DocSummary): number {
  for (let i = 0; i < INTRO_PAGE_HINTS.length; i += 1) {
    const re = INTRO_PAGE_HINTS[i];
    if (re && re.test(p.id)) return i;
  }
  return INTRO_PAGE_HINTS.length;
}

function categoryLabel(name: string): string {
  return name
    .split(/[-_]/)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function HelpPage() {
  useHelpKey("help.docs");

  const location = useLocation();
  const navigate = useNavigate();
  const categories = useDocCategories();

  const initialId = location.hash ? location.hash.slice(1) : null;
  const [selectedId, setSelectedId] = useState<string | null>(initialId);
  const [query, setQuery] = useState("");
  const searchHits = useDocSearch(query);

  // Mirror the selection in the URL hash so deep-links survive a
  // reload + share-link out of the drawer reader.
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

  return (
    <>
      <PageHeader
        title="Help & docs"
        sub="Auditarr renders its own docs from the docs/ folder. Press ⌘/ on any page for context-aware help."
      />
      <div className="p-6 flex flex-col gap-5">
        <div className="relative max-w-lg">
          <Icon
            name="search"
            size={15}
            className="absolute left-3 top-1/2 -translate-y-1/2 text-muted pointer-events-none"
          />
          <input
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search docs — title, category, or content…"
            className={cn(
              "w-full h-10 pl-9 pr-3 text-[14px]",
              "bg-surface-2 border border-border rounded-md",
              "focus:outline-none focus:border-border-strong focus:ring-2 focus:ring-accent",
              "placeholder:text-muted-2",
            )}
            aria-label="Search docs"
          />
        </div>

        {isSearching ? (
          <Card>
            <CardBody style={{ padding: 0 }}>
              <SearchResults
                isLoading={searchHits.isLoading}
                hits={searchHits.data}
                onSelect={(id) => {
                  setSelectedId(id);
                  setQuery("");
                }}
              />
            </CardBody>
          </Card>
        ) : (
          <CategoryLanding
            categories={categories.data}
            isLoading={categories.isLoading}
            onSelect={setSelectedId}
          />
        )}
      </div>

      <Drawer
        open={selectedId !== null}
        onOpenChange={(open) => {
          if (!open) setSelectedId(null);
        }}
        ariaLabel="Documentation page"
      >
        <DocPageDrawer pageId={selectedId} onClose={() => setSelectedId(null)} />
      </Drawer>
    </>
  );
}

function CategoryLanding({
  categories,
  isLoading,
  onSelect,
}: {
  categories: Record<string, DocSummary[]> | undefined;
  isLoading: boolean;
  onSelect: (id: string) => void;
}) {
  // Hooks must run on every render; gate the result, not the call.
  const ordered = useMemo(() => {
    if (!categories) return [] as string[];
    return Object.keys(categories).slice().sort((a, b) => {
      const ra = categoryRank(a);
      const rb = categoryRank(b);
      if (ra !== rb) return ra - rb;
      return a.localeCompare(b);
    });
  }, [categories]);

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
    <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
      {ordered.map((category) => {
        const pages = (categories[category] ?? [])
          .slice()
          .sort((a, b) => {
            const ra = pageRank(a);
            const rb = pageRank(b);
            if (ra !== rb) return ra - rb;
            return a.title.localeCompare(b.title);
          });
        return (
          <div className="card" key={category}>
            <div className="card-h">
              <span className="ttl text-[15px]">{categoryLabel(category)}</span>
              <span className="sub">
                {pages.length} {pages.length === 1 ? "page" : "pages"}
              </span>
            </div>
            <div className="card-b" style={{ padding: 0 }}>
              {pages.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => onSelect(p.id)}
                  className={cn(
                    "w-full text-left px-4 py-3 text-[14px]",
                    "border-b border-border last:border-b-0",
                    "hover:bg-[var(--hover)] transition-colors",
                    "flex items-center justify-between gap-2",
                  )}
                >
                  <span className="truncate">{p.title}</span>
                  <Icon name="chev_right" size={13} className="text-muted-2 shrink-0" />
                </button>
              ))}
            </div>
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
    <ul style={{ listStyle: "none", margin: 0, padding: 0 }}>
      {hits.map((hit) => (
        <li key={hit.page_id}>
          <button
            type="button"
            onClick={() => onSelect(hit.page_id)}
            className={cn(
              "w-full text-left px-4 py-3 border-b border-border last:border-b-0",
              "hover:bg-[var(--hover)] transition-colors",
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="text-[14px] font-medium truncate">
                {hit.title}
              </span>
              <Tag>{hit.category}</Tag>
            </div>
            <div className="text-[12px] text-muted-2 mt-1 line-clamp-2">
              {hit.excerpt}
            </div>
          </button>
        </li>
      ))}
    </ul>
  );
}

function DocPageDrawer({
  pageId,
  onClose,
}: {
  pageId: string | null;
  onClose: () => void;
}) {
  const page = useDocPage(pageId);

  if (!pageId) {
    // Drawer closed; render nothing. Radix unmounts on close so this
    // is mostly belt-and-suspenders.
    return null;
  }
  if (page.isLoading) {
    return (
      <>
        <DrawerHead title="Loading…" onClose={onClose} />
        <DrawerBody>
          <LoadingState label="Loading page…" />
        </DrawerBody>
      </>
    );
  }
  if (page.isError || !page.data) {
    return (
      <>
        <DrawerHead title="Page not found" onClose={onClose} />
        <DrawerBody>
          <ErrorState
            title="Page not found"
            description={(page.error as Error | undefined)?.message}
          />
        </DrawerBody>
      </>
    );
  }

  return (
    <>
      <DrawerHead
        title={
          <span className="inline-flex items-center gap-2 min-w-0">
            <Tag>{page.data.category}</Tag>
            <span className="truncate">{page.data.title}</span>
          </span>
        }
        subtitle={
          page.data.help_contexts[0] ? (
            <Pill className="font-mono">{page.data.help_contexts[0]}</Pill>
          ) : null
        }
        onClose={onClose}
      />
      <DrawerBody>
        {/* Stage 26 — DocBody renders with .docbody-prose; CSS in
            components.css bumps font size + line-height there
            (see Stage 26 commit). */}
        <DocBody html={page.data.body_html} />
        {page.data.related.length > 0 ? (
          <div className="border-t border-border pt-4 mt-6 flex flex-wrap items-center gap-2">
            <span className="text-[12px] uppercase tracking-wide text-muted font-semibold">
              Related
            </span>
            {page.data.related.map((r) => (
              <Tag key={r}>{r}</Tag>
            ))}
          </div>
        ) : null}
      </DrawerBody>
    </>
  );
}
