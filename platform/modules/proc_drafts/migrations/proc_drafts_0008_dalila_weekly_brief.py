"""The trust gate accepts the Dalila Monday brief (#40): `ck_drafts_kind` lists nine kinds.

The downgrade restores the eight-kind check and deletes nothing, so it fails loudly while a dalila_weekly_brief
draft exists; those rows must be removed by a person first.
"""
from alembic import op

revision = "proc_drafts_0008"
down_revision = "proc_drafts_0007"
branch_labels = None
depends_on = None

SCHEMA = "proc_drafts"

OLD_KINDS = ("kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes', "
             "'dg_synthesis', 'preparation_checklist', 'weekly_brief', 'formal_notice')")
NEW_KINDS = ("kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes', "
             "'dg_synthesis', 'preparation_checklist', 'weekly_brief', 'formal_notice', 'dalila_weekly_brief')")


def upgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", NEW_KINDS, schema=SCHEMA)


def downgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", OLD_KINDS, schema=SCHEMA)
