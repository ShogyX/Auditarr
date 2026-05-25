"""v1.10 — ``rules.template_id`` foreign key to ``rule_templates``.

When an operator clicks "Use template" in the Rules page, the resulting
``Rule`` row is now stamped with the source template's id. The
Templates tab uses this link to render an Enabled / Disabled /
Customized badge per template:

* No matching Rule row    → no badge (template hasn't been used).
* Rule exists & structure unchanged → Enabled / Disabled (from
  ``rule.enabled``).
* Rule exists & structure diverged → Customized (operator edited the
  body beyond the allow-list of name / set_severity.severity /
  add_tag.tag value).

Schema:

* ``template_id`` — nullable ``String(36)`` foreign key referencing
  ``rule_templates(id)`` with ``ON DELETE SET NULL`` so a re-seed that
  retires a template doesn't cascade-delete operator rules built from
  it (a divergent rule still has operator-visible value even after the
  source template disappears).
* Default ``NULL`` — every existing rule keeps working unchanged. The
  endpoint backfill is intentional: we don't try to retroactively
  match historical rules to templates by name; the badge surfaces only
  for rules created via the new "Use template" path going forward.
* Indexed because the Templates tab queries ``SELECT … FROM rules
  WHERE template_id = ?`` once per template render.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


revision: str = "0041_rule_template_id"
down_revision: str | None = "0040_scanner_full_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "rules",
        sa.Column("template_id", sa.String(length=36), nullable=True),
    )
    op.create_index(
        "ix_rules_template_id", "rules", ["template_id"]
    )
    # Foreign key constraint added in batch mode so SQLite (used by
    # the test suite) handles the ALTER cleanly. ON DELETE SET NULL
    # so a template retirement doesn't take operator-owned rules with it.
    with op.batch_alter_table("rules") as batch:
        batch.create_foreign_key(
            "fk_rules_template_id_rule_templates",
            "rule_templates",
            ["template_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("rules") as batch:
        batch.drop_constraint(
            "fk_rules_template_id_rule_templates", type_="foreignkey"
        )
    op.drop_index("ix_rules_template_id", table_name="rules")
    op.drop_column("rules", "template_id")
