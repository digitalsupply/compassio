"""Scale catalogue synchronisation.

The database, not the filesystem, is what students actually see. Bundled JSON
files are inserted at startup, and this module also exposes an idempotent sync
that an administrator can trigger after a deployment or a database restore.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ScaleDef

logger = logging.getLogger("compassio.scales")

DATA_DIR = Path(__file__).parent / "data"


def load_scale_payloads() -> list[dict]:
    """Load every bundled scale JSON in filename order."""
    payloads: list[dict] = []
    for path in sorted(DATA_DIR.glob("*.json")):
        with open(path, "r", encoding="utf-8") as handle:
            payloads.append(json.load(handle))
    return payloads


async def sync_scales(db: AsyncSession) -> list[str]:
    """Insert any bundled scale whose id is missing. Returns the added ids.

    Existing rows are never overwritten: an administrator may have replaced a
    payload, and historical assessments point at the stored definition.
    """
    existing = {
        scale_id
        for (scale_id,) in (await db.execute(select(ScaleDef.scale_id))).all()
    }
    added: list[str] = []
    for payload in load_scale_payloads():
        scale_id = payload["id"]
        if scale_id in existing:
            continue
        db.add(
            ScaleDef(
                scale_id=scale_id,
                version=payload.get("version", "1.0"),
                payload=payload,
            )
        )
        added.append(scale_id)
    if added:
        await db.commit()
        logger.info("scale sync added=%s", ",".join(added))
    return added
