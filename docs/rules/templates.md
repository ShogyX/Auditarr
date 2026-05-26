---
id: rules/templates
title: Rule templates
category: rules
tags: [rules, templates, library]
summary: Ready-to-clone rule bodies for common operator scenarios.
help_context: [rules.templates]
related: [rules/overview, rules/actions, rules/conditions, rules/client-scope]
---

# Rule templates

Templates are pre-authored rule bodies shipped by Auditarr that
operators clone into their own writable custom rules. They live in
the `rule_templates` table separately from `rules`, get seeded on
every startup from the same `BUILTIN_RULES` catalog the built-in
rules come from, and are the recommended starting point when you
want to tune a shipped rule rather than toggle the built-in.

## Templates tab

Open **Rules → Templates**. The merged Rules tab is the page's
default landing — switch to *Templates* via the tab strip. Each
row shows:

* **Priority** — the suggested priority the clone will inherit.
* **Name** — what the template targets.
* **Severity pill** — the severity the rule's `set_severity` action
  will apply when matched. Derived from the template's action body
  so it's always honest about what the rule will do.
* **Tag chips** — the canonical tag(s) the rule's `add_tag` actions
  apply (e.g. `#video`, `#container`, `#integrity`). See
  [`docs/rules/actions.md`](actions.md) for the canonical tag
  vocabulary.
* **Status badge** — surfaces whether the template is currently in
  active use. Three values:
  * **Enabled** — operator has cloned this template AND the clone
    is enabled AND the clone's body still structurally matches the
    template.
  * **Disabled** — operator cloned it but the clone is currently
    disabled.
  * **Customized** — operator cloned it and then edited the body
    beyond the customisation allow-list (see below). The clone is
    still firing on its own; the template is no longer the
    authoritative source for that rule.
* **Use template** button — creates a normal operator-owned
  `Rule` row from the template, stamps `rule.template_id` with
  the template's id, and navigates to the rule editor.

The cloned rule starts **enabled** so an operator who clicks "Use
template" gets the rule firing immediately. Toggle it off from the
Rules tab if you want to review before letting it match.

If a rule with the template's name already exists, the new rule
appends ` (copy)` / ` (copy 2)` / … to the name so a second click
on "Use template" produces a distinct row rather than a 409.

## Customisation allow-list

The Enabled / Disabled / Customized badge is driven by a
divergence check between the rule's `definition` and the
template's `definition`. The following operator edits are
**allowed** without flipping the badge to *Customized*:

* Rename the rule.
* Change a `set_severity` action's `severity` field (e.g. tune
  `warn` down to `info`).
* Change an `add_tag` action's `tag` value (e.g. swap `video` for
  a project-specific bucket).

Anything else — added/removed conditions, added/removed actions,
different action types, changed match operands — counts as
structural divergence and flips the badge.

The link between rule and template is the new `rules.template_id`
foreign key (migration 0041), so renames and copy-suffix names
don't break the relationship.

## Re-seed

The templates list is seeded on every startup. If you've manually
deleted a template row and want it back without restarting the
service, click **Re-seed** in the Templates tab header (admin
only). The seeder also sweeps stale templates whose names no
longer appear in the shipped catalog — this is what keeps the
templates count converged to the catalog size after each release.

Re-seeding does **not** touch any rules the operator has already
cloned; only the template catalog is refreshed.

## Available templates

The bundled catalog ships ~137 templates covering every Plex /
Jellyfin compatibility concern from the shipped rule catalog —
codec issues, container issues, subtitle / audio language
mismatches, HDR / Dolby Vision profile concerns, resolution
edge cases, file-integrity flags, and security checks. Open the
Templates tab to browse the live set; the in-app list is the
source of truth and stays in sync with whatever the backend has
seeded.

## Authoring templates

Templates are codebase-owned: the seed source is the
`BUILTIN_RULES` tuple in `backend/app/rules/builtin.py`. To add a
new template, add a `BuiltinRule(...)` entry to that tuple, ship
the change, and the next startup (or a click on **Re-seed**)
materialises it as both a built-in rule row and a template row.

There is no operator-side `backend/plugins/rule_templates/` drop
folder — that path existed in earlier drafts and was retired in
favour of the unified `BUILTIN_RULES` seed.
