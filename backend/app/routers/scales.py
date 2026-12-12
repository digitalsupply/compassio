import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.models import ScaleDef
from app.scales import scale_order
from app.scales.service import sync_scales
from app.schemas import ScaleDefOut
from app.security import require_admin

router = APIRouter()


@router.get("", response_model=list[ScaleDefOut])
async def list_scales(
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin),
):
    result = await db.execute(select(ScaleDef))
    scales = sorted(result.scalars().all(), key=lambda s: scale_order(s.scale_id))
    return [
        ScaleDefOut(
            scale_id=s.scale_id,
            name=s.payload.get("name", s.scale_id),
            audience=s.payload.get("audience", []),
            version=s.version,
            loaded_at=s.loaded_at,
            item_count=len(s.payload.get("items", [])),
        )
        for s in scales
    ]


@router.post("/sync")
async def sync_builtin_scales(
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin),
):
    """Insert bundled scales missing from the database (idempotent).

    Useful after a deployment, a database restore, or when a scale JSON was
    added while the process was already running. Existing rows are untouched.
    """
    added = await sync_scales(db)
    result = await db.execute(select(ScaleDef))
    return {"added": added, "total": len(result.scalars().all())}


@router.post("/{scale_id}/reload")
async def reload_scale(
    scale_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    admin=Depends(require_admin),
):
    try:
        payload = json.loads(await file.read())
    except Exception:
        raise HTTPException(status_code=400, detail="JSON 解析失败")

    if payload.get("id") != scale_id:
        raise HTTPException(status_code=400, detail="文件中的 scale_id 与路径不一致")

    result = await db.execute(select(ScaleDef).where(ScaleDef.scale_id == scale_id))
    scale = result.scalar_one_or_none()
    if scale is None:
        raise HTTPException(status_code=404, detail="量表不存在")

    scale.payload = payload
    scale.version = payload.get("version", scale.version)
    await db.commit()
    return {"scale_id": scale_id, "version": scale.version}
