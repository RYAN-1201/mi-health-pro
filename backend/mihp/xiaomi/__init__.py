"""Xiaomi Mi Fitness (China) adapter package.

This is the only package allowed to talk to Xiaomi. Every other module works
against the local database.
"""

from .client import MiAuthenticationError, MiCloudClient, MiCloudError, MiRateLimitError
from .mapping import map_records

__all__ = [
    "MiAuthenticationError",
    "MiCloudClient",
    "MiCloudError",
    "MiRateLimitError",
    "map_records",
]
