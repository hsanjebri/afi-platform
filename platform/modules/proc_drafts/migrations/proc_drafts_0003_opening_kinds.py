"""The trust gate accepts the opening checklist and the opening minutes (#50): `ck_drafts_kind` lists four kinds.

The downgrade restores the two-kind check and deletes nothing, so it fails loudly while a draft of a new kind
exists; those rows must be removed by a person first.
"""
from alembic import op

revision = "proc_drafts_0003"
down_revision = "proc_drafts_0002"
branch_labels = None
depends_on = None

SCHEMA = "proc_drafts"

OLD_KINDS = "kind IN ('reminder_letter', 'penalty_letter')"
NEW_KINDS = "kind IN ('reminder_letter', 'penalty_letter', 'opening_checklist', 'opening_minutes')"


def upgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", NEW_KINDS, schema=SCHEMA)


def downgrade() -> None:
    op.drop_constraint("ck_drafts_kind", "drafts", schema=SCHEMA, type_="check")
    op.create_check_constraint("ck_drafts_kind", "drafts", OLD_KINDS, schema=SCHEMA)
