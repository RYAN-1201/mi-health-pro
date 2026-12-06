"""Diagnostics endpoints: parser health and offline re-parsing."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from ..db import Database
from ..services.diagnostics import Diagnostics
from ..services.sync import DATA_TYPES
from .deps import Principal, current_principal, get_db

router = APIRouter(prefix="/api/diagnostics", tags=["diagnostics"])


class ReparseRequest(BaseModel):
    data_type: str


def _service(request: Request, db: Database) -> Diagnostics:
    return Diagnostics(db, request.app.state.settings)


@router.get("")
def overview(
    request: Request,
    db: Database = Depends(get_db),
    principal: Principal = Depends(current_principal),
) -> dict:
    principal.require("read")
    creds = request.app.state.auth.stored_credentials()
    if creds is None:
        return {
            "status": "ok",
            "data": {"user_id": None, "types": [], "warnings": [], "sample_size": 0},
            "meta": {"note": "尚未登录，无法诊断"},
        }
    service = _service(request, db)
    return {"status": "ok", "data": service.overview(creds["user_id"]), "meta": {"source": "local_db"}}


@router.post("/reparse")
def reparse(
    body: ReparseRequest,
    request: Request,
    db: Database = Depends(get_db),
    principal: Principal = Depends(current_principal),
) -> dict:
    principal.require("admin")
    if body.data_type not in DATA_TYPES:
        raise HTTPException(status_code=422, detail=f"unknown data type: {body.data_type}")
    creds = request.app.state.auth.stored_credentials()
    if creds is None:
        raise HTTPException(status_code=409, detail="尚未登录小米账号")
    service = _service(request, db)
    result = service.reparse(body.data_type, creds["user_id"])
    return {
        "status": "ok",
        "data": result,
        "meta": {"note": "仅重跑本地映射，不重新请求小米云端"},
    }
