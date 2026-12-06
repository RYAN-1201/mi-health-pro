"""ASGI entry point: ``uvicorn mihp.main:app``."""

from __future__ import annotations

from .api.app import create_app
from .config import Settings

settings = Settings.from_env()
app = create_app(settings)


def main() -> None:  # pragma: no cover - wiring
    import uvicorn

    uvicorn.run(
        "mihp.main:app",
        host=settings.host,
        port=settings.port,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":  # pragma: no cover
    main()
