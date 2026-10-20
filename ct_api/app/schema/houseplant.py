"""Run Houseplant against a target, and read its ledger (plan Task 2.1).

Houseplant 0.2.5 runs as a subprocess from its own virtualenv (P1), with cwd = the
clickhouse/ folder (its migrations are ch/migrations/ under it) and a clean environment
holding only the target's connection: never ct-api's own CLICKHOUSE_* values, and never
a .env (Houseplant loads one from its cwd).

What the source showed (plan, "Houseplant 0.2.5, read from the source"), and how it is
handled here:
  * Several failures exit 0 (version not found, missing `table`, empty migration,
    already applied). Success is judged by the ledger, read before and after.
  * `migrate:up VERSION` applies only that version.
  * `migrate:down` always rolls back the latest active version, and skips one with an
    empty `down`; so the caller checks the version is the latest and has a `down`.
  * Tracebacks may print locals (the password): _TYPER_STANDARD_TRACEBACK=1, and the
    password is scrubbed from the captured output anyway.
  * `db:schema:load` marks every file applied, so it is never used: the baseline row is
    inserted directly (P-deviation, Phase 2).
"""
from __future__ import annotations

import asyncio
import json
import os
import shlex
from dataclasses import dataclass
from typing import Callable

from app.schema import migration_file
from app.schema.registry import schema_root

# A command line, or a JSON list of arguments, so tests can run a stand-in.
HOUSEPLANT = os.getenv("CT_HOUSEPLANT_BIN", "/opt/houseplant/bin/houseplant")
TIMEOUT_S = int(os.getenv("CT_SCHEMA_APPLY_TIMEOUT_S", "1800"))
LEDGER_DB = "ct_admin"
BASELINE_VERSION = "20261019000000"
BASELINE_NAME = "baseline"
LEDGER_SQL = f"SELECT version, active FROM {LEDGER_DB}.schema_migrations FINAL ORDER BY version"


class HouseplantError(Exception):
    """A run that did not do what was asked. `output` is what Houseplant printed."""

    def __init__(self, message: str, output: str = ""):
        super().__init__(message)
        self.output = output


def native_env(params: dict, environment: str) -> dict[str, str]:
    """Houseplant's environment for a target, from its clickhouse_connect params.
    Houseplant speaks the native protocol: 9440 when secure (CLICKHOUSE_SECURE forces it,
    ClickHouse Cloud's port), else 9000."""
    secure = bool(params.get("secure"))
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": os.environ.get("HOME", "/tmp"),
        "CLICKHOUSE_HOST": str(params.get("host", "")),
        "CLICKHOUSE_PORT": "9440" if secure else "9000",
        "CLICKHOUSE_USER": str(params.get("username", "")),
        "CLICKHOUSE_PASSWORD": str(params.get("password", "")),
        "CLICKHOUSE_DB": LEDGER_DB,
        "CLICKHOUSE_SECURE": "true" if secure else "false",
        "CLICKHOUSE_VERIFY": "true" if secure else "false",
        "HOUSEPLANT_ENV": environment,
        "_TYPER_STANDARD_TRACEBACK": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
        "NO_COLOR": "1",
        "TERM": "dumb",
    }
    if os.name == "nt" and "SYSTEMROOT" in os.environ:      # host-mode dev and tests on Windows
        env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]
    return env


def command() -> list[str]:
    raw = os.getenv("CT_HOUSEPLANT_BIN", HOUSEPLANT).strip()
    return json.loads(raw) if raw.startswith("[") else shlex.split(raw)


def scrub(text: str, secret: str) -> str:
    return text.replace(secret, "********") if secret else text


async def run(params: dict, environment: str, args: list[str],
              say: Callable[[str], None] = lambda _: None, root: str | None = None) -> tuple[int, str]:
    """Run `houseplant <args>`; returns (exit code, scrubbed output). Never raises on a
    non-zero exit -- the caller decides from the ledger."""
    root = root or schema_root()
    if os.path.exists(os.path.join(root, ".env")):
        raise HouseplantError(f"{root}/.env exists; Houseplant would load it. Remove it.")
    env = native_env(params, environment)
    proc = await asyncio.create_subprocess_exec(
        *command(), *args,
        cwd=root, env=env,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    lines: list[str] = []

    async def pump():
        assert proc.stdout is not None
        async for raw in proc.stdout:
            line = scrub(raw.decode("utf-8", "replace").rstrip(), env["CLICKHOUSE_PASSWORD"])
            lines.append(line)
            if line.strip():
                say(line)
    try:
        await asyncio.wait_for(asyncio.gather(pump(), proc.wait()), TIMEOUT_S)
    except TimeoutError:
        proc.kill()
        lines.append(f"(stopped after {TIMEOUT_S}s)")
        return -1, "\n".join(lines)
    return proc.returncode or 0, "\n".join(lines)


# ------------------------------------------------------------------ ledger

def ledger(ch) -> list[tuple[str, int]] | None:
    """[(version, active)] or None when the target has no ledger yet."""
    try:
        return [(str(v), int(a)) for v, a in ch.query(LEDGER_SQL)]
    except Exception as e:  # noqa: BLE001
        if "UNKNOWN_TABLE" in str(e) or "UNKNOWN_DATABASE" in str(e) or "doesn't exist" in str(e) \
                or "does not exist" in str(e):
            return None
        raise


def active_versions(rows: list[tuple[str, int]] | None) -> list[str]:
    return sorted(v for v, a in (rows or []) if a)


@dataclass
class Outcome:
    ok: bool
    output: str
    error: str | None
    ledger: list[tuple[str, int]] | None


async def init(ch, params: dict, environment: str, say=lambda _: None, root: str | None = None) -> Outcome:
    """Create ct_admin and the ledger, then mark the baseline (existing objects are
    version 0) when the ledger is empty. Safe to repeat."""
    await asyncio.to_thread(ch.command, f"CREATE DATABASE IF NOT EXISTS {LEDGER_DB}")
    code, out = await run(params, environment, ["init"], say, root)
    rows = await asyncio.to_thread(ledger, ch)
    if rows is None:
        return Outcome(False, out, f"houseplant init exited {code} and left no ledger", None)
    ensure_baseline_file(root)
    if not rows:
        await asyncio.to_thread(
            ch.command,
            f"INSERT INTO {LEDGER_DB}.schema_migrations (version, active) VALUES ('{BASELINE_VERSION}', 1)")
        say(f"marked the baseline {BASELINE_VERSION} applied: the objects already here are version 0")
        rows = await asyncio.to_thread(ledger, ch)
    return Outcome(True, out, None, rows)


def ensure_baseline_file(root: str | None = None) -> None:
    """The baseline migration: no SQL, only a ledger row meaning 'everything that existed
    when the target was first managed'. Written once, committed with the rest."""
    if BASELINE_VERSION in migration_file.list_files(root):
        return
    migration_file.write(BASELINE_VERSION, BASELINE_NAME, f"{LEDGER_DB}.schema_migrations",
                         migration_file.Sections(up={"development": "SELECT 1"},
                                                 down={"development": "SELECT 1"}), root)


async def apply_up(ch, params: dict, environment: str, version: str, say=lambda _: None,
                   root: str | None = None) -> Outcome:
    before = await asyncio.to_thread(ledger, ch)
    if before is None:
        return Outcome(False, "", "this target has no ledger; initialise it first", None)
    if version in active_versions(before):
        return Outcome(False, "", f"{version} is already applied here", before)
    code, out = await run(params, environment, ["migrate:up", version], say, root)
    after = await asyncio.to_thread(ledger, ch)
    if version in active_versions(after):
        return Outcome(True, out, None, after)
    last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "")
    return Outcome(False, out, f"Houseplant exited {code} and {version} is not in the ledger: {last[:400]}", after)


async def apply_down(ch, params: dict, environment: str, version: str, file_text: str | None,
                     say=lambda _: None, root: str | None = None) -> Outcome:
    before = await asyncio.to_thread(ledger, ch)
    active = active_versions(before)
    if version not in active:
        return Outcome(False, "", f"{version} is not applied here", before)
    if active[-1] != version:
        return Outcome(False, "", f"{version} is not the latest migration here ({active[-1]} is); "
                                  "Houseplant only rolls back the latest -- make a new change instead", before)
    if version == BASELINE_VERSION:
        return Outcome(False, "", "the baseline cannot be rolled back", before)
    if not file_text or not migration_file.statements(file_text, environment, "down"):
        return Outcome(False, "", f"{version} has no `down` for {environment}", before)
    code, out = await run(params, environment, ["migrate:down"], say, root)
    after = await asyncio.to_thread(ledger, ch)
    if version not in active_versions(after) and set(active_versions(after)) == set(active) - {version}:
        return Outcome(True, out, None, after)
    last = next((ln for ln in reversed(out.splitlines()) if ln.strip()), "")
    return Outcome(False, out, f"Houseplant exited {code}; the ledger does not show {version} rolled back: {last[:400]}", after)
