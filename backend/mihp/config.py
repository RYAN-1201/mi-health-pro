"""Runtime configuration.

Everything comes from environment variables so the same image can run as api,
worker or cli without editing files. Secrets never live in the repository.
"""

from __future__ import annotations

import contextlib
import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

TRUE = {"1", "true", "yes", "on"}


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in TRUE


def _int(name: str, default: int, *, minimum: int | None = None, maximum: int | None = None) -> int:
    raw = os.environ.get(name)
    value = default
    if raw is not None and raw.strip():
        try:
            value = int(raw.strip())
        except ValueError:
            value = default
    if minimum is not None:
        value = max(minimum, value)
    if maximum is not None:
        value = min(maximum, value)
    return value


def _list(name: str, default: str = "") -> list[str]:
    raw = os.environ.get(name, default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    db_path: Path
    region: str
    timezone: str

    host: str
    port: int
    log_level: str

    # Xiaomi credential storage. If the env var is absent a key file is created
    # in the data dir with 0600 so a bare `docker compose up` still works.
    master_key: str | None

    # Sync policy
    backfill_days: int
    chunk_days: int
    sync_interval_minutes: int
    min_interval_minutes: int
    retry_attempts: int
    rate_per_minute: int
    http_timeout_seconds: float
    max_pages: int
    worker_poll_seconds: int

    # Freshness
    stale_minutes: int

    # Access control
    require_auth: bool
    allowed_hosts: list[str]
    cors_origins: list[str]
    frontend_dist: Path | None

    # OAuth 2.1 for MCP clients that cannot send a custom header.
    admin_password: str | None = None
    public_url: str | None = None

    xiaomi_user_agent: str = field(default="")

    # Release check against GitHub. Only the version number is compared; no
    # health data or identifiers leave the machine.
    update_check: bool = True
    update_repo: str = "RYAN-1201/mi-health-pro"

    @classmethod
    def from_env(cls, **overrides: object) -> Settings:
        data_dir = Path(os.environ.get("MIHP_DATA_DIR", "./data")).expanduser()
        db_path = Path(os.environ.get("MIHP_DB_PATH", str(data_dir / "mihp.db"))).expanduser()

        frontend_raw = os.environ.get("MIHP_FRONTEND_DIST", "")
        frontend_dist = Path(frontend_raw).expanduser() if frontend_raw else None

        values: dict[str, object] = {
            "data_dir": data_dir,
            "db_path": db_path,
            "region": os.environ.get("MIHP_REGION", "cn").strip() or "cn",
            "timezone": os.environ.get("MIHP_TZ", "Asia/Shanghai"),
            "host": os.environ.get("MIHP_HOST", "0.0.0.0"),
            "port": _int("MIHP_PORT", 8000, minimum=1, maximum=65535),
            "log_level": os.environ.get("MIHP_LOG_LEVEL", "INFO").upper(),
            "master_key": os.environ.get("MIHP_MASTER_KEY") or None,
            "backfill_days": _int("MIHP_BACKFILL_DAYS", 90, minimum=1, maximum=3650),
            "chunk_days": _int("MIHP_CHUNK_DAYS", 7, minimum=1, maximum=60),
            "sync_interval_minutes": _int("MIHP_SYNC_INTERVAL_MINUTES", 5, minimum=1, maximum=1440),
            "min_interval_minutes": _int("MIHP_MIN_INTERVAL_MINUTES", 5, minimum=1, maximum=1440),
            "retry_attempts": _int("MIHP_RETRY_ATTEMPTS", 3, minimum=1, maximum=10),
            "rate_per_minute": _int("MIHP_RATE_PER_MINUTE", 30, minimum=1, maximum=600),
            "http_timeout_seconds": float(os.environ.get("MIHP_HTTP_TIMEOUT_SECONDS", "30") or 30),
            "max_pages": _int("MIHP_MAX_PAGES", 200, minimum=1, maximum=5000),
            "worker_poll_seconds": _int("MIHP_WORKER_POLL_SECONDS", 20, minimum=2, maximum=600),
            "stale_minutes": _int("MIHP_STALE_MINUTES", 30, minimum=1, maximum=10080),
            "require_auth": _bool("MIHP_REQUIRE_AUTH", False),
            "allowed_hosts": _list("MIHP_ALLOWED_HOSTS", ""),
            "cors_origins": _list("MIHP_CORS_ORIGINS", ""),
            "frontend_dist": frontend_dist,
            "admin_password": os.environ.get("MIHP_ADMIN_PASSWORD") or None,
            "public_url": (os.environ.get("MIHP_PUBLIC_URL") or "").rstrip("/") or None,
            "update_check": _bool("MIHP_UPDATE_CHECK", True),
            "update_repo": (os.environ.get("MIHP_UPDATE_REPO") or "").strip()
            or "RYAN-1201/mi-health-pro",
            # 浏览器 UA 与 Cookie 登录来源一致，避免暴露 python-httpx 指纹
            "xiaomi_user_agent": os.environ.get(
                "MIHP_USER_AGENT",
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            ),
        }
        values.update(overrides)
        return cls(**values)  # type: ignore[arg-type]

    # --- derived values -------------------------------------------------

    @property
    def effective_interval_minutes(self) -> int:
        """Configured cadence, floored so the cloud is never hammered."""
        return max(self.min_interval_minutes, self.sync_interval_minutes)

    def ensure_dirs(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def resolve_master_key(self) -> str:
        """Return the Fernet key, creating one on first run if not provided.

        A generated key is written to the data volume so credentials survive a
        container restart. It is deliberately separate from the SQLite file.
        """
        if self.master_key:
            return self.master_key
        self.ensure_dirs()
        key_file = self.data_dir / "master.key"
        if key_file.exists():
            value = key_file.read_text(encoding="utf-8").strip()
            if value:
                return value
        from cryptography.fernet import Fernet

        value = Fernet.generate_key().decode()
        key_file.write_text(value, encoding="utf-8")
        with contextlib.suppress(OSError):  # windows / weird filesystems
            key_file.chmod(0o600)
        return value

    @property
    def allowed_host_list(self) -> list[str]:
        if self.allowed_hosts:
            return self.allowed_hosts
        # Container deployments are reached through a proxy / service name, so a
        # bare loopback list would reject them. CORS and API keys still apply.
        return ["*"]

    @property
    def admin_password_file(self) -> Path:
        return self.data_dir / "admin-password.txt"

    def resolve_admin_password(self) -> str:
        """Web login password. Generated on first run when not provided.

        Written to the data volume (0600) so a headless deployment can retrieve
        it with `docker compose exec api cat /data/admin-password.txt` instead of
        keeping it in shell history.
        """
        if self.admin_password:
            return self.admin_password
        self.ensure_dirs()
        path = self.admin_password_file
        if path.exists():
            value = path.read_text(encoding="utf-8").strip()
            if value:
                return value
        value = secrets.token_urlsafe(18)
        path.write_text(value + "\n", encoding="utf-8")
        with contextlib.suppress(OSError):
            path.chmod(0o600)
        return value
