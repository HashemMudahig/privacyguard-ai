"""extend run, evidence, and task metadata

Revision ID: 3a7c9e1d4b20
Revises: 2091eaa64392
Create Date: 2026-11-29 13:25:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "3a7c9e1d4b20"
down_revision: Union[str, Sequence[str], None] = "2091eaa64392"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema with backward-compatible nullable metadata columns."""
    op.add_column("audit_runs", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("audit_runs", sa.Column("summary", sa.Text(), nullable=True))
    op.add_column("audit_runs", sa.Column("error_message", sa.Text(), nullable=True))
    op.add_column("audit_runs", sa.Column("findings_json", sa.Text(), nullable=True))

    op.add_column("evidence_records", sa.Column("evidence_id", sa.String(length=128), nullable=True))
    op.add_column("evidence_records", sa.Column("evidence_type", sa.String(length=64), nullable=True))
    op.add_column("evidence_records", sa.Column("location", sa.String(length=512), nullable=True))
    op.add_column("evidence_records", sa.Column("confidence", sa.Float(), nullable=True))
    op.add_column("evidence_records", sa.Column("is_direct", sa.Boolean(), nullable=True))
    op.add_column("evidence_records", sa.Column("observed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("evidence_records", sa.Column("provenance_json", sa.Text(), nullable=True))

    op.add_column("audit_tasks", sa.Column("step_no", sa.Integer(), nullable=True))
    op.add_column("audit_tasks", sa.Column("phase", sa.String(length=32), nullable=True))
    op.add_column("audit_tasks", sa.Column("system_id", sa.String(length=64), nullable=True))
    op.add_column("audit_tasks", sa.Column("resource_id", sa.String(length=128), nullable=True))
    op.add_column("audit_tasks", sa.Column("operation", sa.String(length=64), nullable=True))
    op.add_column("audit_tasks", sa.Column("observed_state", sa.String(length=32), nullable=True))
    op.add_column("audit_tasks", sa.Column("evidence_id", sa.String(length=128), nullable=True))
    op.add_column("audit_tasks", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("audit_tasks", sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema by removing added metadata columns."""
    op.drop_column("audit_tasks", "completed_at")
    op.drop_column("audit_tasks", "description")
    op.drop_column("audit_tasks", "evidence_id")
    op.drop_column("audit_tasks", "observed_state")
    op.drop_column("audit_tasks", "operation")
    op.drop_column("audit_tasks", "resource_id")
    op.drop_column("audit_tasks", "system_id")
    op.drop_column("audit_tasks", "phase")
    op.drop_column("audit_tasks", "step_no")

    op.drop_column("evidence_records", "provenance_json")
    op.drop_column("evidence_records", "observed_at")
    op.drop_column("evidence_records", "is_direct")
    op.drop_column("evidence_records", "confidence")
    op.drop_column("evidence_records", "location")
    op.drop_column("evidence_records", "evidence_type")
    op.drop_column("evidence_records", "evidence_id")

    op.drop_column("audit_runs", "findings_json")
    op.drop_column("audit_runs", "error_message")
    op.drop_column("audit_runs", "summary")
    op.drop_column("audit_runs", "started_at")
