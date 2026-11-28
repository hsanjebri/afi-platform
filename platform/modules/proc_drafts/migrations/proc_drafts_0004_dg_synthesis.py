"""The trust gate accepts the Director General synthesis: `ck_drafts_kind` lists five kinds.

The downgrade restores the four-kind check and deletes nothing, so it fails loudly while a synthesis draft
exists; those rows must be removed by a person first.
"""
from alembic import op

revision = "proc_drafts_0004"
down_revision = "proc_drafts_0003"
branch_labels = None
depends_on = None

SCHEMA = "proc_drafts"

OLD_KINDS = "kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes')"
NEW_KINDS = ("kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes', "
             "'dg_synthesis')")


def upgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", NEW_KINDS, schema=SCHEMA)


def downgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", OLD_KINDS, schema=SCHEMA)
