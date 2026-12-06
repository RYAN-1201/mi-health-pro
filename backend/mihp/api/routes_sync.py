"""Sync control endpoints.

Triggering a sync only enqueues jobs; the worker does the work. This keeps the
HTTP request fast and guarantees the API never blocks on the cloud.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..db import Database
from ..services.sync import DATA_TYPES, SyncEngine
from ..xiaomi.auth import AuthManager
from .deps import Principal, current_principal, get_auth, get_db, get_engine

router = APIRouter(prefix="/api/sync", tags=["sync"])


class SyncRequest(BaseModel):
    data_types: list[str] | None = Field(default=None, description="默认全部类型")
    mode: str = Field(default="incremental", pattern="^(incremental|backfill|full)$")
    start_date: str | None = None
    end_date: str | None = None


@router.post("")
def trigger(
    body: SyncRequest,
    engine: SyncEngine = Depends(get_engine),
    principal: Principal = Depends(current_principal),
    auth: AuthManager = Depends(get_auth),
) -> dict:
    principal.require("sync")
    creds = auth.stored_credentials()
    if creds is None:
        raise HTTPException(status_code=409, detail="尚未登录小米账号")
    try:
        job_ids = engine.enqueue(
            creds["user_id"],
            body.data_types,
            mode=body.mode,
            start_date=body.start_date,
            end_date=body.end_date,
            priority=10,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "status": "ok",
        "data": {
            "enqueued": job_ids,
            "data_types": body.data_types or list(DATA_TYPES),
            "mode": body.mode,
        },
        "meta": {"note": "任务已入队，实际同步由 worker 执行"},
    }


@router.get("/jobs")
def jobs(
    limit: int = 50,
    db: Database = Depends(get_db),
    _: Any = Depends(current_principal),
) -> dict:
    return {"status": "ok", "data": {"jobs": db.list_jobs(limit=max(1, min(limit, 200)))}}


@router.get("/jobs/{job_id}")
def job(
    job_id: str,
    db: Database = Depends(get_db),
    _: Any = Depends(current_principal),
) -> dict:
    detail = db.job_detail(job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="job not found")
    return {"status": "ok", "data": detail}


@router.post("/jobs/{job_id}/retry")
def retry(
    job_id: str,
    db: Database = Depends(get_db),
    principal: Principal = Depends(current_principal),
) -> dict:
    principal.require("sync")
    detail = db.job_detail(job_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="job not found")
    if detail["status"] == "running":
        raise HTTPException(status_code=409, detail="任务正在运行")
    for chunk in detail.get("chunks", []):
        if chunk["status"] in ("failed", "running"):
            db.reset_chunk(job_id, int(chunk["seq"]))
    db.requeue_job(job_id, None, bump_priority=10)
    return {"status": "ok", "data": {"job_id": job_id, "status": "pending"}}


@router.post("/retry-failed")
def retry_failed(
    db: Database = Depends(get_db),
    principal: Principal = Depends(current_principal),
) -> dict:
    principal.require("sync")
    retried: list[str] = []
    for job in db.list_jobs(limit=200):
        if job["status"] in ("error", "blocked"):
            for chunk in db.job_detail(job["id"]).get("chunks", []):
                if chunk["status"] == "failed":
                    db.reset_chunk(job["id"], int(chunk["seq"]))
            db.requeue_job(job["id"], None, bump_priority=20)
            retried.append(job["id"])
    return {"status": "ok", "data": {"retried": retried}}
