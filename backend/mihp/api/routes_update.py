"""Version check and one-click upgrade hand-off."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from ..services.updates import TAG_PATTERN, UpdateError, UpdateService
from .deps import Principal, current_principal

router = APIRouter(prefix="/api/update", tags=["update"])


class UpgradeRequest(BaseModel):
    tag: str = Field(pattern=TAG_PATTERN.pattern)


def _service(request: Request) -> UpdateService:
    return request.app.state.updates


def _envelope(data: dict) -> dict:
    return {"status": "ok", "data": data, "meta": {"source": "github_release"}}


@router.get("")
async def update_status(
    request: Request, principal: Principal = Depends(current_principal)
) -> dict:
    principal.require("read")
    service = _service(request)
    await service.check()
    return _envelope(service.snapshot())


@router.post("/check")
async def force_check(
    request: Request, principal: Principal = Depends(current_principal)
) -> dict:
    principal.require("admin")
    service = _service(request)
    await service.check(force=True)
    return _envelope(service.snapshot())


@router.post("/apply")
def apply_upgrade(
    payload: UpgradeRequest,
    request: Request,
    principal: Principal = Depends(current_principal),
) -> dict:
    principal.require("admin")
    service = _service(request)
    try:
        accepted = service.request_upgrade(payload.tag)
    except UpdateError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
    return _envelope({"accepted": accepted, **service.snapshot()})
