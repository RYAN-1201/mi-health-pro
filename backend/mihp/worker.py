"""Worker process entry point: ``python -m mihp.worker``."""

from __future__ import annotations

import asyncio
import logging

from .config import Settings
from .services.scheduler import main_async

if __name__ == "__main__":  # pragma: no cover
    logging.basicConfig(
        level=Settings.from_env().log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    asyncio.run(main_async(Settings.from_env()))
