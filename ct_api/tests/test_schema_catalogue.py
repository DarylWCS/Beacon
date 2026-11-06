"""Schema manager Phase 4: catalogue text in ct_config (plan Tasks 4.2-4.3) and the
bootstrap helpers that need no ClickHouse."""
import pytest

from app.models.ai_catalog import AiCatalogColumn, AiCatalogTable, AiGlossaryTerm
from app.models.schema import SchemaObject
from app.schema import catalogue
from app.schema.bootstrap import Bootstrap, random_password, user_statements
from app.schema.snapshot import idempotent

H = {"X-CT-User": "Daryl"}

YAML = """patterns:
  - ["*booking*", inbound]
  - ["*task*", labour]
  - ["item_*", master]
hidden:
  - "events"
"""


async def test_seed_domains_is_insert_only(db_session, tmp_path):
    path = tmp_path / "domains.yaml"
    path.write_text(YAML)
    assert await catalogue.seed_domains(db_session, str(path)) == 7      # 4 patterns+hidden, 3 domains
    d = await catalogue.domains(db_session)
    assert [p["pattern"] for p in d["patterns"]] == ["*booking*", "*task*", "item_*"]   # order kept
    assert d["hidden"] == ["events"] and {x["name"] for x in d["domains"]} == {"inbound", "labour", "master"}
    path.write_text(YAML.replace('["*task*", labour]', '["*task*", work]'))
    await catalogue.seed_domains(db_session, str(path))
    d = await catalogue.domains(db_session)
    assert d["patterns"][1]["domain"] == "labour"          # an existing list is never rewritten
    assert "work" in {x["name"] for x in d["domains"]}      # a new domain name is added


async def test_domains_api_replace_and_validate(client, db_session, tmp_path):
    path = tmp_path / "domains.yaml"
    path.write_text(YAML)
    await catalogue.seed_domains(db_session, str(path))
    body = {"domains": [{"name": "labour", "description": "People and work", "verified": True}],
            "patterns": [{"pattern": "*task*", "domain": "labour"}], "hidden": ["events", "old_*"]}
    r = await client.put("/api/v1/schema/catalog/domains", json=body, headers=H)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["domains"][0]["description"] == "People and work" and d["domains"][0]["updated_by"] == "Daryl"
    assert d["hidden"] == ["events", "old_*"]
    bad = {**body, "patterns": [{"pattern": "*x*", "domain": "nowhere"}]}
    assert (await client.put("/api/v1/schema/catalog/domains", json=bad, headers=H)).status_code == 422


async def test_glossary_term_edit(client, db_session):
    db_session.add(AiGlossaryTerm(term="DC", expansion="Distribution centre", definition="a facility",
                                  see_also=[], verified=False, search_text="dc"))
    await db_session.commit()
    body = {"expansion": "Distribution centre (a facility)", "definition": "A manager's word  for a facility.",
            "see_also": ["facl"], "aliases": ["distribution centre", "site"], "verified": True}
    r = await client.put("/api/v1/schema/catalog/glossary/DC", json=body, headers=H)
    assert r.status_code == 200, r.text
    t = await db_session.get(AiGlossaryTerm, "DC")
    assert t.verified and t.aliases == ["distribution centre", "site"] and t.updated_by == "Daryl"
    assert t.definition == "A manager's word for a facility." and "site" in t.search_text
    from app.ai.prompt import render_glossary
    assert "Also called: distribution centre, site." in render_glossary([t])
    assert (await client.delete("/api/v1/schema/catalog/glossary/DC")).status_code == 204
    assert (await client.delete("/api/v1/schema/catalog/glossary/DC")).status_code == 404


async def test_descriptions_and_comments(client, db_session):
    db_session.add(SchemaObject(id="table:ct_plan.budget_values", database="ct_plan", name="budget_values",
                                kind="table", layer="plan", origin="hand", depends_on=[]))
    t = AiCatalogTable(id="t1", database="ct_plan", table_name="budget_values", kind="table", search_text="")
    db_session.add(t)
    db_session.add(AiCatalogColumn(id="c1", table_id="t1", name="budget_value", ch_type="Decimal(18, 4)", ordinal=8,
                                   search_text=""))
    await db_session.commit()
    body = {"description": "Budgets keyed in by the customer", "grain": "one row per budget",
            "columns": [{"name": "budget_value", "description": "the keyed amount, in the activity's unit"}]}
    r = await client.put("/api/v1/schema/objects/table:ct_plan.budget_values/description", json=body)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["verified"] and out["columns"][0]["verified"]
    assert out["comment"] == {"applied": 0, "error": None}          # no reference target in this test
    stmts = catalogue.comment_statements("ct_plan", "budget_values", "table", out)
    assert stmts == ["ALTER TABLE `ct_plan`.`budget_values` MODIFY COMMENT 'Budgets keyed in by the customer'",
                     "ALTER TABLE `ct_plan`.`budget_values` COMMENT COLUMN `budget_value` "
                     "'the keyed amount, in the activity\\'s unit'"]
    detail = (await client.get("/api/v1/schema/objects/table:ct_plan.budget_values")).json()
    assert detail["catalogue"]["description"] == "Budgets keyed in by the customer"
    exp = (await client.get("/api/v1/schema/catalog/export", params={"format": "markdown"})).text
    assert "### ct_plan.budget_values" in exp and "`budget_value`" in exp


async def test_description_needs_a_catalogue_row(client, db_session):
    db_session.add(SchemaObject(id="view:ct_reporting.dv_new", database="ct_reporting", name="dv_new",
                                kind="view", layer="reporting", origin="hand", depends_on=[]))
    await db_session.commit()
    r = await client.put("/api/v1/schema/objects/view:ct_reporting.dv_new/description", json={"description": "x"})
    assert r.status_code == 422 and "ai_catalog_bootstrap" in r.text


def test_user_password_from_env(monkeypatch):
    text = ("-- object: ct_ai\n-- kind: user\n-- password_env: CT_TEST_PW\n\n"
            "CREATE USER IF NOT EXISTS ct_ai IDENTIFIED WITH sha256_password BY '{password}';\n")
    monkeypatch.setenv("CT_TEST_PW", "s3cret")
    stmts, note = user_statements(text)
    assert stmts == ["CREATE USER IF NOT EXISTS ct_ai IDENTIFIED WITH sha256_password BY 's3cret'",
                     "ALTER USER `ct_ai` IDENTIFIED WITH sha256_password BY 's3cret'"] and note is None
    monkeypatch.delenv("CT_TEST_PW")
    stmts, note = user_statements(text)
    assert "{password}" not in stmts[0] and "random password" in note
    assert len(stmts) == 1          # an existing user's unknown password is left alone


def test_random_password_meets_the_cloud_policy():
    for _ in range(500):
        p = random_password()
        assert any(c.isupper() for c in p) and any(c.islower() for c in p)
        assert any(c.isdigit() for c in p) and any(c in "!#%*+-_" for c in p)
        assert "'" not in p and "{" not in p and len(p) >= 32


class _Ref:
    def __init__(self, rows=None, error=None):
        self.rows, self.error = rows, error

    def query(self, _sql):
        if self.error:
            raise RuntimeError(self.error)
        return self.rows


async def test_bootstrap_stops_without_the_reference():
    b = Bootstrap(None, None, None, {}, None, ref_error="Clickhouse-Cloud: Code: 194. Authentication failed")
    assert await b._reference_tables() is None
    assert not b.status["reference"]["ok"] and "Authentication failed" in b.status["reference"]["detail"]

    b = Bootstrap(None, None, None, {}, _Ref(error="Code: 210. Connection refused\nmore"))
    assert await b._reference_tables() is None
    assert "Connection refused" in b.status["reference"]["detail"] and "more" not in b.status["reference"]["detail"]

    b = Bootstrap(None, None, None, {}, _Ref(rows=[("ct_metric", "agg_x", "MergeTree", "CREATE TABLE ct_metric.agg_x")]))
    assert await b._reference_tables() == {"ct_metric.agg_x": "CREATE TABLE ct_metric.agg_x"}
    assert b.status["reference"]["ok"]


@pytest.mark.parametrize("sql,want", [
    ("CREATE VIEW a.b AS SELECT 1", "CREATE OR REPLACE VIEW a.b AS SELECT 1"),
    ("CREATE TABLE a.b (x UInt8) ENGINE = MergeTree ORDER BY x", "CREATE TABLE IF NOT EXISTS a.b (x UInt8) ENGINE = MergeTree ORDER BY x"),
    ("CREATE MATERIALIZED VIEW a.m TO a.b AS SELECT 1", "CREATE MATERIALIZED VIEW IF NOT EXISTS a.m TO a.b AS SELECT 1"),
    ("CREATE DICTIONARY a.d (k UInt8) PRIMARY KEY k", "CREATE OR REPLACE DICTIONARY a.d (k UInt8) PRIMARY KEY k"),
    ("CREATE TABLE IF NOT EXISTS a.b (x UInt8)", "CREATE TABLE IF NOT EXISTS a.b (x UInt8)"),
])
def test_idempotent(sql, want):
    assert idempotent(sql) == want
