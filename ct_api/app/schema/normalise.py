"""Normalise `SHOW CREATE` text before hashing it (plan P7).

ClickHouse Cloud and a plain server describe the same object differently: Cloud writes
`SharedReplacingMergeTree('/clickhouse/tables/{uuid}/{shard}', '{replica}', v)` where the
container writes `ReplacingMergeTree(v)`, a view stores the name of whoever created it as
its definer, and a table may carry a UUID. None of that is a design difference, so it is
taken out before the hash. Everything else -- columns, keys, TTL, settings other than the
default granularity, the view's SELECT -- counts.
"""
from __future__ import annotations

import hashlib
import re

_UUID = re.compile(r"\s+UUID\s+'[0-9a-fA-F-]{36}'")
_SHARED = re.compile(
    r"\b(?:Shared|Replicated)(\w*MergeTree)\(\s*'[^']*'\s*,\s*'[^']*'\s*(?:,\s*)?")
_EMPTY_ENGINE_ARGS = re.compile(r"\b(\w*MergeTree)\(\s*\)")
_SETTINGS = re.compile(r"\bSETTINGS\s+(.+?)(?=\s+COMMENT\s+'|\s*$)", re.DOTALL)
_DEFINER = re.compile(r"\bDEFINER\s*=\s*(`?)([\w.-]+)\1")
_SPACE = re.compile(r"\s+")

DEFAULT_SETTINGS = {"index_granularity = 8192"}

# Part of every hash. Bump it when normalise_ddl or the introspected text changes shape:
# a stored hash of another format is then taken afresh instead of reported as drift.
HASH_FORMAT = "2"


def _settings(match: re.Match) -> str:
    items = [s.strip() for s in match.group(1).split(",")]
    kept = [s for s in items if _SPACE.sub(" ", s) not in DEFAULT_SETTINGS]
    return f"SETTINGS {', '.join(kept)}" if kept else ""


def normalise_ddl(text: str, current_user: str | None = None) -> str:
    """The text to hash. `current_user` is the user the target was read as: a view whose
    definer is that user was created with `DEFINER = CURRENT_USER`, so it is written back
    that way and the same file applied as `default` on Cloud and as `ct` in the container
    hashes the same."""
    s = _UUID.sub("", text)
    s = _SHARED.sub(r"\1(", s)
    s = _EMPTY_ENGINE_ARGS.sub(r"\1", s)
    if current_user:
        s = _DEFINER.sub(lambda m: "DEFINER = CURRENT_USER" if m.group(2) == current_user
                         else m.group(0), s)
    s = _SPACE.sub(" ", s).strip()
    # Only the engine's SETTINGS: a view's SELECT may end with query settings of its own.
    at = s.rfind(" ENGINE = ")
    if at >= 0:
        query_at = s.find(" AS SELECT ", at)
        query_at = len(s) if query_at < 0 else query_at
        s = s[:at] + _SETTINGS.sub(_settings, s[at:query_at]) + s[query_at:]
    return _SPACE.sub(" ", s).strip().rstrip(";").strip()


def ddl_hash(text: str, current_user: str | None = None) -> str:
    digest = hashlib.sha256(normalise_ddl(text, current_user).encode()).hexdigest()[:16]
    return f"{HASH_FORMAT}:{digest}"


def current_format(digest: str | None) -> bool:
    return bool(digest) and digest.startswith(f"{HASH_FORMAT}:")
