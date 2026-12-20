"""Release check and hand-off to the optional host-side updater.

The API never touches Docker. It only:

* asks GitHub for the latest release of the configured repository and compares
  version numbers;
* when asked to upgrade, snapshots the SQLite database and drops a request file
  into ``<data>/updater/``.

The ``updater`` compose service (opt-in profile) watches that directory, builds
the requested tag from the official source archive and restarts api + worker.
It publishes a heartbeat and a status file back into the same directory.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import sqlite3
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from .. import __version__
from ..config import Settings

logger = logging.getLogger(__name__)

CHECK_TTL_SECONDS = 6 * 3600
ERROR_TTL_SECONDS = 15 * 60
HEARTBEAT_FRESH_SECONDS = 60
KEEP_BACKUPS = 3
NOTES_LIMIT = 4000

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
TAG_PATTERN = re.compile(r"^v\d+\.\d+\.\d+$")


class UpdateError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def parse_version(text: str | None) -> tuple[int, int, int] | None:
    match = _VERSION.match((text or "").strip())
    if not match:
        return None
    return int(match[1]), int(match[2]), int(match[3])


def is_newer(candidate: str | None, current: str) -> bool:
    new, cur = parse_version(candidate), parse_version(current)
    return bool(new and cur and new > cur)


def _now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


class UpdateService:
    def __init__(
        self,
        settings: Settings,
        *,
        current: str = __version__,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self.settings = settings
        self.current = current
        self._transport = transport
        self._lock = asyncio.Lock()
        self._latest: dict[str, Any] | None = None
        self._error: str | None = None
        self._checked_at: str | None = None
        self._expires = 0.0

    # --- paths -------------------------------------------------------------

    @property
    def updater_dir(self) -> Path:
        return self.settings.data_dir / "updater"

    @property
    def backup_dir(self) -> Path:
        return self.settings.data_dir / "backups"

    # --- release check -----------------------------------------------------

    async def check(self, force: bool = False) -> None:
        if not self.settings.update_check:
            return
        async with self._lock:
            if not force and time.monotonic() < self._expires:
                return
            try:
                self._latest = await self._fetch_latest()
                self._error = None
                # A repo without a release yet is likely to publish one soon.
                ttl = CHECK_TTL_SECONDS if self._latest else ERROR_TTL_SECONDS
            except Exception as exc:  # noqa: BLE001 - surface, never crash the request
                logger.warning("Update check failed: %s", exc)
                self._error = str(exc) or type(exc).__name__
                ttl = ERROR_TTL_SECONDS
            self._checked_at = _now_iso()
            self._expires = time.monotonic() + ttl

    async def _fetch_latest(self) -> dict[str, Any] | None:
        url = f"https://api.github.com/repos/{self.settings.update_repo}/releases/latest"
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"mi-health-pro/{self.current}",
        }
        async with httpx.AsyncClient(
            transport=self._transport, timeout=10.0, follow_redirects=True
        ) as client:
            response = await client.get(url, headers=headers)
        if response.status_code == 404:
            return None  # repository has no published release yet
        if response.status_code != 200:
            raise RuntimeError(f"GitHub 返回 HTTP {response.status_code}")
        payload = response.json()
        tag = str(payload.get("tag_name") or "")
        if not TAG_PATTERN.match(tag):
            raise RuntimeError(f"最新 Release 的 tag 不是 vX.Y.Z 格式：{tag or '空'}")
        notes = str(payload.get("body") or "")
        return {
            "tag": tag,
            "version": tag[1:],
            "name": payload.get("name") or tag,
            "url": payload.get("html_url"),
            "published_at": payload.get("published_at"),
            "notes": notes[:NOTES_LIMIT],
        }

    # --- updater side-channel -----------------------------------------------

    def updater_state(self) -> dict[str, Any]:
        heartbeat = self.updater_dir / "heartbeat"
        try:
            age = time.time() - heartbeat.stat().st_mtime
        except OSError:
            age = None
        status: dict[str, Any] = {}
        with contextlib.suppress(OSError, ValueError):
            status = json.loads((self.updater_dir / "status.json").read_text(encoding="utf-8"))
        return {
            "available": age is not None and age < HEARTBEAT_FRESH_SECONDS,
            "pending": (self.updater_dir / "request.json").exists(),
            "state": status.get("state") or "idle",
            "tag": status.get("tag") or None,
            "message": status.get("message") or None,
            "updated_at": status.get("updated_at") or None,
        }

    def snapshot(self) -> dict[str, Any]:
        latest = self._latest
        return {
            "enabled": self.settings.update_check,
            "repo": self.settings.update_repo,
            "current": self.current,
            "latest": latest,
            "update_available": bool(latest and is_newer(latest["version"], self.current)),
            "checked_at": self._checked_at,
            "error": self._error,
            "updater": self.updater_state(),
        }

    def request_upgrade(self, tag: str) -> dict[str, Any]:
        latest = self._latest
        if not latest or latest["tag"] != tag:
            raise UpdateError(409, "只能升级到最新 Release，请先检查更新")
        if not is_newer(tag, self.current):
            raise UpdateError(409, f"当前已是 {self.current}，无需升级")
        state = self.updater_state()
        if not state["available"]:
            raise UpdateError(409, "升级器未运行，请按手动步骤升级")
        if state["pending"] or state["state"] == "running":
            raise UpdateError(409, "已有升级任务在进行")

        backup = self._backup_database(tag)
        self.updater_dir.mkdir(parents=True, exist_ok=True)
        request = {"tag": tag, "requested_at": _now_iso(), "backup": backup.name}
        tmp = self.updater_dir / "request.json.tmp"
        tmp.write_text(json.dumps(request), encoding="utf-8")
        tmp.replace(self.updater_dir / "request.json")
        logger.info("Upgrade to %s requested; database snapshot at %s", tag, backup)
        return {**request, "backup_path": str(backup)}

    def _backup_database(self, tag: str) -> Path:
        """Online-consistent copy via the SQLite backup API (safe under WAL)."""
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        target = self.backup_dir / f"mihp-before-{tag}-{stamp}.db"
        source = sqlite3.connect(self.settings.db_path)
        try:
            dest = sqlite3.connect(target)
            try:
                source.backup(dest)
            finally:
                dest.close()
        finally:
            source.close()
        with contextlib.suppress(OSError):
            target.chmod(0o600)
        old = sorted(self.backup_dir.glob("mihp-before-*.db"), key=lambda p: p.stat().st_mtime)
        for stale in old[:-KEEP_BACKUPS]:
            with contextlib.suppress(OSError):
                stale.unlink()
        return target
