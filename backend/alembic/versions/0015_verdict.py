"""Typed eligibility results, user answers, corrigendum provenance; assumed company facts go back for confirmation.

Revision ID: 0015_verdict
Revises: 0013_model_index_parity
"""
from alembic import op

revision = "0015_verdict"
down_revision = "0013_model_index_parity"
branch_labels = None
depends_on = None

STATEMENTS = (
    "ALTER TABLE compliance_results ADD COLUMN IF NOT EXISTS details_jsonb JSONB NULL",
    "ALTER TABLE compliance_results ADD COLUMN IF NOT EXISTS user_answer_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS page_number INTEGER NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS citation_status VARCHAR(16) NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS field_key VARCHAR(48) NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS old_value_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS new_value_jsonb JSONB NULL",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS status VARCHAR(16) NOT NULL DEFAULT 'pending'",
    "ALTER TABLE corrigendum_changes ADD COLUMN IF NOT EXISTS applied_at TIMESTAMP NULL",
    # Works and certificates that were filled from a document with an assumed year or expiry go back to the user to confirm.
    "UPDATE company_facts SET valid_until = NULL WHERE source_type = 'document_ai_extracted' "
    "AND valid_until::date = DATE '2028-03-31'",
    "UPDATE company_facts SET verification_status = 'needs_confirmation' WHERE source_type = 'document_ai_extracted' "
    "AND verification_status = 'verified' AND fact_category IN ('project', 'certification')",
)
COLUMNS = {
    "compliance_results": ("details_jsonb", "user_answer_jsonb"),
    "corrigendum_changes": ("page_number", "citation_status", "field_key", "old_value_jsonb", "new_value_jsonb", "status", "applied_at"),
}


def upgrade() -> None:
    for stmt in STATEMENTS:
        op.execute(stmt)


def downgrade() -> None:
    # The confirmation flags stay: they mark values that were assumed, and undoing them would hide that again.
    for table, columns in COLUMNS.items():
        for column in columns:
            op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS {column}")
