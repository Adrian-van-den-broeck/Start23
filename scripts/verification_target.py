"""Target guard for verification scripts that write to a hosted Supabase project.

The start23-dev project (isfumhgqphieoayqahjv) serves production, so scripts that
create users, write fixtures or delete accounts must never run against it. A
script may write only to the dedicated test project named in
START23_VERIFY_PROJECT_REF, and only when its configured Supabase URL is exactly
that project's URL. Call require_test_project before the script's first write.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

PRODUCTION_PROJECT_REFS = frozenset({"isfumhgqphieoayqahjv"})
TARGET_ENV = "START23_VERIFY_PROJECT_REF"
_PROJECT_REF = re.compile(r"[a-z0-9]{20}")


class TargetRefusedError(RuntimeError):
    """Raised before any write when the target is not the dedicated test project."""


def require_test_project(supabase_url: str) -> str:
    """Return the Supabase URL of the dedicated test project, or refuse."""
    parts = urlsplit(supabase_url.strip())
    host = parts.hostname or ""
    ref = host.removesuffix(".supabase.co")
    if (
        parts.scheme != "https"
        or not host.endswith(".supabase.co")
        or not _PROJECT_REF.fullmatch(ref)
        or parts.port is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise TargetRefusedError(
            "the configured Supabase URL is not a plain https://<ref>.supabase.co URL"
        )
    if ref in PRODUCTION_PROJECT_REFS:
        raise TargetRefusedError(
            f"refusing to write to Supabase project {ref}: it serves production"
        )
    expected = os.environ.get(TARGET_ENV, "").strip()
    if not expected:
        raise TargetRefusedError(
            f"set {TARGET_ENV} to the dedicated test project ref before running"
        )
    if ref != expected:
        raise TargetRefusedError(
            f"configured Supabase project {ref} does not match {TARGET_ENV}"
        )
    return f"https://{ref}.supabase.co"
