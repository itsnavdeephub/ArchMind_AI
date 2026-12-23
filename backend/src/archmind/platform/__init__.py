"""Platform services: auth, durable SQLite DB, rate limiting, privacy, and version comparison."""

from archmind.platform.auth import (
    SESSION_COOKIE_NAME,
    hash_password,
    hash_token,
    is_session_expired,
    new_session_token,
    normalize_email,
    verify_password,
)
from archmind.platform.compare import compare_versions
from archmind.platform.db import PlatformDB, blur_coords
from archmind.platform.rate_limit import SlidingWindowRateLimiter, build_default_limiters

__all__ = [
    "PlatformDB",
    "SESSION_COOKIE_NAME",
    "SlidingWindowRateLimiter",
    "blur_coords",
    "build_default_limiters",
    "compare_versions",
    "hash_password",
    "hash_token",
    "is_session_expired",
    "new_session_token",
    "normalize_email",
    "verify_password",
]
