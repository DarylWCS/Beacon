"""The assistant's catalogue text, edited in ct-config (spec, "Catalogue"; plan Tasks 4.2-4.3).

Glossary: the existing `ai_glossary` table (the assistant already reads it; P11 adds
`aliases`). Domains: `catalog_domains` + the ordered `catalog_domain_patterns` (P12),
seeded insert-only from app/ai/seed/domains.yaml, read by scripts/ai_catalog_bootstrap.py
through GET /schema/catalog/domains. Table and column descriptions stay in
ai_catalog_tables / ai_catalog_columns; editing one sets verified so the bootstrap script
never overwrites it, and pushes it into ClickHouse as a COMMENT on the reference server.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone

import yaml
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.catalog_rules import build_search_text
from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable, AiGlossaryTerm
from app.models.schema import CatalogDomain, CatalogDomainPattern

SEED = os.path.join(os.path.dirname(os.path.dirname(__file__)), "ai", "seed", "domains.yaml")


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ domains

async def seed_domains(db: AsyncSession, path: str = SEED) -> int:
    """Insert-only: the YAML's patterns and hidden list when there are none yet, and any
    domain name not yet in catalog_domains. Never changes a row someone edited."""
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8") as fh:
        doc = yaml.safe_load(fh) or {}
    added = 0
    have = {p for p in (await db.execute(select(CatalogDomainPattern.id))).scalars()}
    if not have:
        position = 0
        for pattern, domain in doc.get("patterns", []):
            db.add(CatalogDomainPattern(position=position, pattern=pattern, domain=domain, hidden=False))
            position += 1
            added += 1
        for pattern in doc.get("hidden", []):
            db.add(CatalogDomainPattern(position=position, pattern=pattern, domain=None, hidden=True))
            position += 1
            added += 1
    names = {d for d in (await db.execute(select(CatalogDomain.name))).scalars()}
    for _p, domain in doc.get("patterns", []):
        if domain not in names:
            db.add(CatalogDomain(name=domain, verified=False))
            names.add(domain)
            added += 1
    await db.commit()
    return added


async def domains(db: AsyncSession) -> dict:
    rows = (await db.execute(select(CatalogDomainPattern).order_by(CatalogDomainPattern.position))).scalars().all()
    names = (await db.execute(select(CatalogDomain).order_by(CatalogDomain.name))).scalars().all()
    return {
        "domains": [{"name": d.name, "description": d.description, "verified": d.verified,
                     "updated_by": d.updated_by, "updated_at": d.updated_at} for d in names],
        "patterns": [{"pattern": r.pattern, "domain": r.domain} for r in rows if not r.hidden],
        "hidden": [r.pattern for r in rows if r.hidden],
    }


async def replace_domains(db: AsyncSession, body: dict, who: str) -> dict:
    """Replace the domain list, the ordered patterns and the hidden list in one go. A
    pattern naming a domain that is not in the list is refused."""
    names = {d["name"] for d in body.get("domains", [])}
    for p in body.get("patterns", []):
        if p["domain"] not in names:
            raise ValueError(f"pattern {p['pattern']!r} names domain {p['domain']!r}, which is not in the list")
    existing = {d.name: d for d in (await db.execute(select(CatalogDomain))).scalars()}
    for d in body.get("domains", []):
        row = existing.pop(d["name"], None) or CatalogDomain(name=d["name"])
        if row not in db:
            db.add(row)
        row.description, row.verified = d.get("description"), bool(d.get("verified"))
        row.updated_by, row.updated_at = who, _now()
    for gone in existing.values():
        await db.delete(gone)
    await db.execute(delete(CatalogDomainPattern))
    position = 0
    for p in body.get("patterns", []):
        db.add(CatalogDomainPattern(position=position, pattern=p["pattern"], domain=p["domain"], hidden=False))
        position += 1
    for pattern in body.get("hidden", []):
        db.add(CatalogDomainPattern(position=position, pattern=pattern, domain=None, hidden=True))
        position += 1
    await db.commit()
    return await domains(db)


# ------------------------------------------------------------------ glossary

def _term_out(t: AiGlossaryTerm) -> dict:
    return {"term": t.term, "expansion": t.expansion, "definition": t.definition,
            "see_also": t.see_also or [], "aliases": t.aliases or [], "verified": t.verified,
            "updated_by": t.updated_by, "updated_at": t.updated_at}


async def glossary(db: AsyncSession) -> list[dict]:
    rows = (await db.execute(select(AiGlossaryTerm))).scalars().all()
    return [_term_out(t) for t in sorted(rows, key=lambda t: t.term.lower())]


async def put_term(db: AsyncSession, term: str, body: dict, who: str) -> dict:
    t = await db.get(AiGlossaryTerm, term)
    if t is None:
        t = AiGlossaryTerm(term=term)
        db.add(t)
    t.expansion = body.get("expansion")
    t.definition = " ".join((body.get("definition") or "").split())
    t.see_also = list(body.get("see_also") or [])
    t.aliases = list(body.get("aliases") or [])
    t.verified = bool(body.get("verified"))
    t.updated_by = who
    t.search_text = build_search_text(term, t.expansion, t.definition, " ".join(t.aliases))
    await db.commit()
    return _term_out(t)


async def delete_term(db: AsyncSession, term: str) -> bool:
    t = await db.get(AiGlossaryTerm, term)
    if t is None:
        return False
    await db.delete(t)
    await db.commit()
    return True


# ------------------------------------------------------------------ descriptions

async def table_row(db: AsyncSession, database: str, name: str) -> AiCatalogTable | None:
    return (await db.execute(select(AiCatalogTable).where(
        AiCatalogTable.database == database, AiCatalogTable.table_name == name))).scalars().first()


async def descriptions(db: AsyncSession, database: str, name: str) -> dict:
    t = await table_row(db, database, name)
    if t is None:
        return {"catalogued": False, "description": None, "grain": None, "domain": None, "columns": []}
    cols = (await db.execute(select(AiCatalogColumn).where(AiCatalogColumn.table_id == t.id)
                             .order_by(AiCatalogColumn.ordinal))).scalars().all()
    return {"catalogued": True, "description": t.description, "grain": t.grain, "domain": t.domain,
            "verified": t.verified,
            "columns": [{"name": c.name, "type": c.ch_type, "description": c.description,
                         "verified": c.verified} for c in cols]}


async def put_descriptions(db: AsyncSession, database: str, name: str, body: dict) -> dict:
    """Write the table's description/grain/domain and the given column descriptions, each
    marked verified so ai_catalog_bootstrap.py leaves them alone."""
    t = await table_row(db, database, name)
    if t is None:
        raise LookupError(f"{database}.{name} is not in the assistant catalogue yet: run "
                          f"scripts/ai_catalog_bootstrap.py once it exists on the reference server")
    for key in ("description", "grain", "domain"):
        if key in body:
            setattr(t, key, body[key])
    t.verified = True
    t.search_text = build_search_text(t.table_name, f"{t.database}.{t.table_name}", t.description, t.grain, t.domain)
    wanted = {c["name"]: c.get("description") for c in body.get("columns", [])}
    if wanted:
        for c in (await db.execute(select(AiCatalogColumn).where(AiCatalogColumn.table_id == t.id))).scalars():
            if c.name in wanted:
                c.description = wanted[c.name]
                c.verified = True
    await db.commit()
    return await descriptions(db, database, name)


def comment_statements(database: str, name: str, kind: str, desc: dict) -> list[str]:
    """ClickHouse COMMENT statements carrying the descriptions, so SHOW CREATE, DbVisualizer
    and Power BI see them. Tables take column comments; a view or dictionary takes its own
    comment only (ClickHouse has no per-column comment on a view)."""
    def lit(s: str | None) -> str:
        return "'" + (s or "").replace("\\", "\\\\").replace("'", "\\'") + "'"
    q = f"`{database}`.`{name}`"
    out = []
    if kind in ("table", "view", "materialized_view") and desc.get("description") is not None:
        out.append(f"ALTER TABLE {q} MODIFY COMMENT {lit(desc['description'])}")
    if kind == "table":
        for c in desc.get("columns", []):
            if c.get("description"):
                out.append(f"ALTER TABLE {q} COMMENT COLUMN `{c['name']}` {lit(c['description'])}")
    return out


async def export(db: AsyncSession, fmt: str = "json") -> dict | str:
    tables = (await db.execute(select(AiCatalogTable).where(AiCatalogTable.hidden.is_(False))
                               .order_by(AiCatalogTable.database, AiCatalogTable.table_name))).scalars().all()
    cols = {}
    for c in (await db.execute(select(AiCatalogColumn).order_by(AiCatalogColumn.ordinal))).scalars():
        cols.setdefault(c.table_id, []).append(c)
    data = {
        "objects": [{"object": f"{t.database}.{t.table_name}", "kind": t.kind, "domain": t.domain,
                     "description": t.description, "grain": t.grain, "verified": t.verified,
                     "columns": [{"name": c.name, "type": c.ch_type, "role": c.role, "description": c.description}
                                 for c in cols.get(t.id, [])]} for t in tables],
        "glossary": await glossary(db),
        "domains": await domains(db),
    }
    if fmt != "markdown":
        return data
    lines = ["# Control Tower data catalogue", ""]
    lines += ["## Glossary", ""] + [f"- **{g['term']}**" + (f" ({g['expansion']})" if g["expansion"] else "")
                                     + f": {g['definition']}" for g in data["glossary"]] + [""]
    lines += ["## Domains", ""] + [f"- **{d['name']}**: {d['description'] or ''}" for d in data["domains"]["domains"]] + [""]
    lines += ["## Objects", ""]
    for o in data["objects"]:
        lines += [f"### {o['object']}", "", f"{o['description'] or '(no description)'}"
                  + (f" Grain: {o['grain']}." if o["grain"] else ""), ""]
        described = [c for c in o["columns"] if c["description"]]
        if described:
            lines += [f"- `{c['name']}` ({c['type']}): {c['description']}" for c in described] + [""]
    return "\n".join(lines)
