---
id: rules/client-scope
title: Plex / Jellyfin rule scoping
category: rules
tags: [rules, plex, jellyfin, settings]
summary: How the rule catalog scopes built-in rules to your media-server client.
help_context: [rules.client-scope, rules.toolbar]
related: [rules/overview, rules/templates, rules/actions]
---

# Plex / Jellyfin rule scoping

Several shipped rules behave differently depending on which media
server is doing the playback. Opus audio direct-plays on Jellyfin
but is a likely transcode on Plex; ASS subtitles always transcode
on Plex but only sometimes on Jellyfin; certain Dolby Vision
profiles direct-play on one but not the other. To keep the
built-in catalog honest, those rules ship as **scoped rules** —
two rows for the same concern, each tagged with the client it
applies to — and the engine filters them at evaluation time based
on an operator-level setting.

## The toggle

The **Plex / Jellyfin / Both** segmented control on the Rules page
header drives this. Its three values:

* **Both** *(default)* — every scoped rule fires. Right answer if
  you run both Plex *and* Jellyfin against the same library: you
  see the worst-case severity across either platform.
* **Plex** — Jellyfin-only rules are skipped at evaluation time.
* **Jellyfin** — Plex-only rules are skipped at evaluation time.

Universal rules (rules with no client scope) always fire
regardless. That includes everything that isn't a client-specific
compatibility concern: missing subtitles, orphaned files,
suspicious file sizes, VirusTotal verdicts, etc.

The toggle calls the admin-only runtime settings endpoint, so the
control only appears for operators with the admin role. Non-admin
users see the Rules page without the toggle and the rule engine
keeps using whatever setting the admin selected.

## Setting key

The underlying runtime setting is `rules_client_target`:

* Type: `str`, one of `"plex"`, `"jellyfin"`, `"both"`.
* Default: `"both"`.
* Editable via `PUT /api/v1/system/runtime-settings/rules_client_target`.

Changes take effect on the next evaluation pass — the rules
engine reads the setting via `load_enabled()` every time it
evaluates a file. There is no service restart, no cache to bust;
the toggle and any subsequent "Evaluate library" / "Evaluate all
libraries" click produce results filtered against the new scope.

## The rule-level `client_scope` field

Each Rule row carries an optional `client_scope` column. The
possible values:

* `null` or `"both"` — universal. Always evaluated.
* `"plex"` — only evaluated when the operator's
  `rules_client_target` is `"plex"` or `"both"`.
* `"jellyfin"` — only evaluated when the operator's
  `rules_client_target` is `"jellyfin"` or `"both"`.

The column is also indexed (added in migration 0038) so the
engine's filter query doesn't sequential-scan when the toggle is
active.

## Operator-authored rules

Custom rules ship with `client_scope = null`, so they're always
universal. There's no UI today for setting `client_scope` on a
custom rule — it's only used by the built-in catalog. If you
duplicate a scoped built-in into a custom rule, the duplicate
inherits the scope but it's not editable from the rule editor.
File an issue if you need an operator-side path for this; the
current model assumes operator-authored rules are universal by
design.

## Templates

Templates inherit their `client_scope` from the underlying
`BUILTIN_RULES` entry when cloned via **Use template**. The
clone is otherwise a normal operator-owned rule.

## When does the toggle NOT change what you see?

Two scenarios commonly trip operators up:

1. **All your library is the same platform but the rules already
   ran under `"both"`.** Past `RuleEvaluation` rows persist. To
   refresh after toggling, click **Evaluate all libraries** on
   the Rules header. The eval pass writes new rows scoped to the
   new setting.

2. **A scoped rule keeps showing matches after you switch away
   from its client.** This is by design when a rule's
   `client_scope` is `"both"` — the toggle only filters rules
   with an exclusive client scope. Universal rules continue to
   fire regardless.
