"""Indexes for the columns that a file's or a condition's rows are looked up and deleted by.

Revision ID: 0023_lookup_indexes
Revises: 0022_alert_uses
"""
from alembic import op

revision = "0023_lookup_indexes"
down_revision = "0022_alert_uses"
branch_labels = None
depends_on = None

INDEXES = {
    "ix_knowledge_chunks_doc": "knowledge_chunks (doc_id)",
    "ix_tender_requirements_doc": "tender_requirements (source_doc_id)",
    "ix_compliance_results_requirement": "compliance_results (requirement_id)",
}


def upgrade() -> None:
    for name, on in INDEXES.items():
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {on}")


def downgrade() -> None:
    for name in INDEXES:
        op.execute(f"DROP INDEX IF EXISTS {name}")
