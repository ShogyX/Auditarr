"""v1.11 — seed daily ``evaluate_all_libraries`` schedule.

Webhook-driven targeted scans pass ``run_rules=False`` to avoid
Sonarr/Radarr Download stampedes, and no other code path drives
library-wide rule evaluation on a cadence. The result on the live
install: only the libraries an operator manually re-evaluated had
rules applied; everything else stayed at severity ``ok`` even when
multiple enabled rules should have flagged files.

This migration inserts a single ``schedules`` row pointing at the
new ``evaluate_all_libraries`` catalogue job, scheduled at
``02:00 UTC`` daily. The operator can edit, disable, or delete it
via the Automation UI — re-running this migration is a no-op
because the seed is gated on ``name`` uniqueness (which the
``schedules.name`` UNIQUE index already enforces).

Reversible: the down-migration deletes the row by name. If the
operator renamed it, the down-migration is a no-op.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0048_seed_eval_all_sched"
down_revision: str | None = "0047_playback_event_recon_fk"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


_SEED_NAME = "Evaluate rules nightly"


def upgrade() -> None:
    # ``INSERT … ON CONFLICT DO NOTHING`` keeps the migration
    # idempotent across dialects and against an operator who has
    # already created a schedule with the seed name. SQLite uses
    # ``OR IGNORE``; PostgreSQL uses ``ON CONFLICT``.
    dialect = op.get_bind().dialect.name
    cron_json = json.dumps({"hour": 2, "minute": 0})
    args_json = json.dumps({})

    if dialect == "sqlite":
        op.execute(
            sa.text(
                """
                INSERT OR IGNORE INTO schedules
                    (id, name, description, enabled, job_kind, job_args,
                     cron, timeout_seconds, created_at, updated_at)
                VALUES
                    (lower(hex(randomblob(16))), :name,
                     :description, 1, 'evaluate_all_libraries',
                     :args, :cron, 14400,
                     datetime('now'), datetime('now'))
                """
            ).bindparams(
                name=_SEED_NAME,
                description=(
                    "Daily catch-up evaluation of every enabled rule "
                    "against every file in every library. Webhook "
                    "scans skip rules to avoid stampedes; this is "
                    "the convergence pass. Operator may edit, "
                    "disable, or delete."
                ),
                args=args_json,
                cron=cron_json,
            )
        )
    else:
        op.execute(
            sa.text(
                """
                INSERT INTO schedules
                    (id, name, description, enabled, job_kind, job_args,
                     cron, timeout_seconds, created_at, updated_at)
                VALUES
                    (gen_random_uuid()::text, :name,
                     :description, true, 'evaluate_all_libraries',
                     CAST(:args AS jsonb), CAST(:cron AS jsonb), 14400,
                     now(), now())
                ON CONFLICT (name) DO NOTHING
                """
            ).bindparams(
                name=_SEED_NAME,
                description=(
                    "Daily catch-up evaluation of every enabled rule "
                    "against every file in every library. Webhook "
                    "scans skip rules to avoid stampedes; this is "
                    "the convergence pass. Operator may edit, "
                    "disable, or delete."
                ),
                args=args_json,
                cron=cron_json,
            )
        )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM schedules WHERE name = :name").bindparams(
            name=_SEED_NAME
        )
    )
