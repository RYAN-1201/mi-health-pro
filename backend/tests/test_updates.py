from __future__ import annotations

import json
import os
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from mihp.api.app import create_app
from mihp.config import Settings
from mihp.db import Database
from mihp.services.updates import UpdateError, UpdateService, is_newer, parse_version


def _release(tag: str = "v0.3.0", status: int = 200) -> httpx.MockTransport:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        assert request.url.path == "/repos/RYAN-1201/mi-health-pro/releases/latest"
        if status != 200:
            return httpx.Response(status, json={"message": "x"})
        return httpx.Response(
            200,
            json={
                "tag_name": tag,
                "name": f"Mi Health Pro {tag}",
                "html_url": f"https://github.com/RYAN-1201/mi-health-pro/releases/tag/{tag}",
                "published_at": "2026-12-20T00:00:00Z",
                "body": "修复回填",
            },
        )

    transport = httpx.MockTransport(handler)
    transport.calls = calls  # type: ignore[attr-defined]
    return transport


def _beat(service: UpdateService, age: float = 0.0) -> None:
    service.updater_dir.mkdir(parents=True, exist_ok=True)
    beat = service.updater_dir / "heartbeat"
    beat.touch()
    stamp = time.time() - age
    os.utime(beat, (stamp, stamp))


@pytest.mark.parametrize(
    ("candidate", "current", "expected"),
    [
        ("0.3.0", "0.2.0", True),
        ("v0.10.0", "0.9.9", True),
        ("0.2.0", "0.2.0", False),
        ("0.1.9", "0.2.0", False),
        ("latest", "0.2.0", False),
    ],
)
def test_version_compare(candidate, current, expected):
    assert is_newer(candidate, current) is expected


def test_parse_version_rejects_garbage():
    assert parse_version("v1.2.3") == (1, 2, 3)
    assert parse_version("1.2") is None
    assert parse_version(None) is None


async def test_check_reports_newer_release_and_caches(settings: Settings):
    transport = _release("v0.3.0")
    service = UpdateService(settings, current="0.2.0", transport=transport)
    await service.check()
    await service.check()
    snap = service.snapshot()
    assert snap["update_available"] is True
    assert snap["latest"]["tag"] == "v0.3.0"
    assert snap["error"] is None
    assert transport.calls["n"] == 1  # cached
    await service.check(force=True)
    assert transport.calls["n"] == 2


async def test_no_release_is_not_an_error(settings: Settings):
    service = UpdateService(settings, current="0.2.0", transport=_release(status=404))
    await service.check()
    snap = service.snapshot()
    assert snap["latest"] is None and snap["error"] is None
    assert snap["update_available"] is False
    assert service._expires - time.monotonic() <= 15 * 60  # rechecked soon


async def test_upstream_failure_is_surfaced(settings: Settings):
    service = UpdateService(settings, current="0.2.0", transport=_release(status=503))
    await service.check()
    snap = service.snapshot()
    assert snap["update_available"] is False
    assert "503" in snap["error"]


async def test_disabled_check_never_calls_github(settings: Settings):
    from dataclasses import replace

    transport = _release()
    service = UpdateService(replace(settings, update_check=False), transport=transport)
    await service.check(force=True)
    assert transport.calls["n"] == 0
    assert service.snapshot()["enabled"] is False


async def test_request_upgrade_validates_and_snapshots(settings: Settings, db: Database):
    service = UpdateService(settings, current="0.2.0", transport=_release("v0.3.0"))
    await service.check()

    with pytest.raises(UpdateError, match="升级器未运行"):
        service.request_upgrade("v0.3.0")

    _beat(service, age=300)
    with pytest.raises(UpdateError, match="升级器未运行"):
        service.request_upgrade("v0.3.0")

    _beat(service)
    with pytest.raises(UpdateError, match="最新 Release"):
        service.request_upgrade("v9.9.9")

    accepted = service.request_upgrade("v0.3.0")
    request = json.loads((service.updater_dir / "request.json").read_text(encoding="utf-8"))
    assert request["tag"] == "v0.3.0"
    backups = list(service.backup_dir.glob("mihp-before-v0.3.0-*.db"))
    assert len(backups) == 1 and backups[0].name == accepted["backup"]
    restored = Database(backups[0])
    assert restored.get_sync_state("u1", "heart_rate") is None  # a valid SQLite file

    with pytest.raises(UpdateError, match="已有升级任务"):
        service.request_upgrade("v0.3.0")


async def test_request_upgrade_refuses_when_not_newer(settings: Settings, db: Database):
    service = UpdateService(settings, current="0.3.0", transport=_release("v0.3.0"))
    await service.check()
    _beat(service)
    with pytest.raises(UpdateError, match="无需升级"):
        service.request_upgrade("v0.3.0")


def test_update_routes(settings: Settings):
    app = create_app(settings)
    app.state.updates = UpdateService(settings, current="0.2.0", transport=_release("v0.3.0"))
    with TestClient(app) as client:
        payload = client.get("/api/update").json()
        assert payload["data"]["update_available"] is True
        assert payload["data"]["updater"]["available"] is False

        response = client.post("/api/update/apply", json={"tag": "v0.3.0"})
        assert response.status_code == 409

        response = client.post("/api/update/apply", json={"tag": "../../etc"})
        assert response.status_code == 422


def test_update_routes_require_auth(settings: Settings):
    from dataclasses import replace

    secured = replace(settings, require_auth=True, admin_password="pw-for-tests")
    app = create_app(secured)
    app.state.updates = UpdateService(secured, current="0.2.0", transport=_release())
    with TestClient(app) as client:
        assert client.get("/api/update").status_code == 401
        assert client.post("/api/update/apply", json={"tag": "v0.3.0"}).status_code == 401
