from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def lock_node_hierarchy(db: AsyncSession, *, team_id: uuid.UUID) -> None:
    """Serialize parent validation and writes within a team for this transaction."""
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
        {"key": f"nodebyte:node-hierarchy:{team_id}"},
    )
