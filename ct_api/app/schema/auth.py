"""Who is acting on a schema change, until ct-api has sign-in (plan P5).

ct-config asks for a name once and sends it as `X-CT-User`. `schema_admin` (spec D5) is
the list in CT_SCHEMA_ADMINS (comma-separated names, `*` = everyone, the default while
the team is two people): an admin may approve their own change, anyone else needs a
second person. Replace this file when real authentication lands.
"""
from __future__ import annotations

import os

from fastapi import Header, HTTPException


def actor(x_ct_user: str | None = Header(default=None)) -> str:
    name = (x_ct_user or "").strip()
    if not name:
        raise HTTPException(400, "say who you are: ct-config sends your name as X-CT-User")
    return name[:100]


def admins() -> set[str] | None:
    """None means everyone is an admin."""
    raw = os.getenv("CT_SCHEMA_ADMINS", "*").strip()
    if raw == "*":
        return None
    return {a.strip().lower() for a in raw.split(",") if a.strip()}


def can_approve(who: str, author: str | None) -> tuple[bool, str | None]:
    if author and who.lower() != author.lower():
        return True, None
    a = admins()
    if a is None or who.lower() in a:
        return True, None
    return False, "a second person must approve this change (you wrote it and are not a schema admin)"
