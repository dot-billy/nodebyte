"""Track collector field ownership and invalidate superseded sync previews."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010_collector_values"
down_revision = "0009_knowledge_collections"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nodes", sa.Column("collector_values", postgresql.JSONB(none_as_null=True), nullable=True))
    op.execute("UPDATE inventory_sync_runs SET status = 'expired' WHERE status = 'previewed'")


def downgrade() -> None:
    op.execute("UPDATE inventory_sync_runs SET status = 'expired' WHERE status = 'previewed'")
    op.drop_column("nodes", "collector_values")
