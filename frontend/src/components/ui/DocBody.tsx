import { cn } from "@/lib/cn";

interface DocBodyProps {
  html: string;
  className?: string;
}

/**
 * Render server-rendered Markdown HTML.
 *
 * The backend's Markdown renderer is configured with ``html: false``, so
 * any ``<script>`` or other raw HTML in the source is escaped before it
 * reaches the browser. We intentionally render via ``dangerouslySetInnerHTML``
 * because the alternative — re-parsing the HTML in the browser — adds bytes
 * and a second renderer for no security benefit.
 */
export function DocBody({ html, className }: DocBodyProps) {
  return (
    <div
      // Stage 26 — bumped from 13.5px / leading-relaxed to 15px /
      // 1.65 line-height so prose reads comfortably inside the
      // drawer reader. Heading + code rhythm is handled by the
      // ``.doc-body`` selectors in components.css.
      className={cn("doc-body text-[15px] text-text-2", className)}
      style={{ lineHeight: 1.65 }}
      dangerouslySetInnerHTML={{ __html: html }}
    />
  );
}
