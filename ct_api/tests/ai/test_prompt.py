"""The system prompt.

Byte-stability is the point: the prompt cache is a prefix match, so anything that moves
between turns costs a full re-read. The 120-table fixture is deliberate -- testing the
size ceiling against today's 33 tables would prove nothing about the end state.
"""
from types import SimpleNamespace

from app.ai.prompt import (
    CatalogCache, _round_count, render_board_context, render_hot_catalog,
    render_table_index,
)


def tbl(db, name, domain="labour", grain="latest row per key", rows=1000,
        view=None, hidden=False):
    return SimpleNamespace(database=db, table_name=name, domain=domain, grain=grain,
                           row_count=rows, preferred_view=view, hidden=hidden)


def metric(i, formula="a", unit=""):
    return SimpleNamespace(id=i, formula=formula, unit=unit)


def measure(i, type="COUNT", sources=None, filter=""):
    return SimpleNamespace(id=i, type=type,
                           event_sources=sources or [{"event_type": "Perform a Pick", "field": ""}],
                           filter=filter)


def term(t, expansion=None, definition="A thing.", verified=True):
    return SimpleNamespace(term=t, expansion=expansion, definition=definition,
                           verified=verified)


def example(q, sql):
    return SimpleNamespace(question=q, sql=sql)


def render(tables=None, metrics=None, measures=None, glossary=None, examples=None):
    return render_hot_catalog(
        tables=tables if tables is not None else [tbl("ct_master", "v_scwt_task")],
        metrics=metrics or [metric("picks")],
        measures=measures or [measure("pick_count")],
        glossary=glossary or [term("PR", "Planned Receipt")],
        examples=examples or [example("How many tasks?", "SELECT count() FROM ct_master.v_scwt_task")],
    )


def many_tables(n=120):
    domains = ["inbound", "outbound", "inventory", "master", "labour", "transport"]
    return [tbl("ct_master", f"scwt_table_{i:03d}", domain=domains[i % len(domains)],
                grain="latest row per primary key", rows=100_000 + i)
            for i in range(n)]


# ------------------------------------------------------------------ stability

def test_rendering_twice_is_byte_identical():
    assert render() == render()


def test_input_order_does_not_change_the_output():
    a = [tbl("ct_master", "aaa"), tbl("ct_master", "bbb"), tbl("ct", "ccc", "outbound")]
    assert render(tables=a) == render(tables=list(reversed(a)))


def test_metric_and_glossary_order_does_not_change_the_output():
    ms = [metric("zulu"), metric("alpha")]
    gs = [term("Zulu"), term("Alpha")]
    assert render(metrics=ms, glossary=gs) == render(metrics=list(reversed(ms)),
                                                     glossary=list(reversed(gs)))


def test_a_small_row_count_change_does_not_move_the_bytes():
    """A live table taking inserts must not invalidate the cache on every message."""
    before = render(tables=[tbl("ct_master", "v_scwt_task", rows=221_851)])
    after = render(tables=[tbl("ct_master", "v_scwt_task", rows=221_999)])
    assert before == after


def test_a_large_row_count_change_does_move_the_bytes():
    """Rounding must not be so coarse that real growth becomes invisible."""
    assert (render(tables=[tbl("ct_master", "t", rows=1_000)])
            != render(tables=[tbl("ct_master", "t", rows=900_000)]))


def test_no_timestamp_leaks_into_the_prompt():
    import re
    assert not re.search(r"\d{4}-\d{2}-\d{2}T\d{2}:", render())


# ------------------------------------------------------------------ content

def test_index_is_grouped_by_domain():
    out = render_table_index([tbl("ct_master", "a", "labour"),
                              tbl("ct", "b", "outbound")])
    assert "### labour" in out and "### outbound" in out


def test_index_names_the_view_to_read():
    out = render_table_index([tbl("ct_master", "scwt_task_current",
                                  view="ct_master.v_scwt_task")])
    assert "read ct_master.v_scwt_task" in out


def test_hidden_tables_never_appear():
    out = render_table_index([tbl("ct_master", "good"), tbl("ct_events", "events", hidden=True)])
    assert "good" in out and "events" not in out


def test_an_empty_table_is_labelled_rather_than_shown_as_zero():
    assert "empty" in render_table_index([tbl("ct_events", "pick_raw", rows=0)])


def test_unverified_glossary_terms_are_marked():
    out = render(glossary=[term("wave", "Release wave", verified=False)])
    assert "[unverified]" in out


def test_conventions_cover_the_traps_that_produce_wrong_answers():
    out = render()
    assert "FINAL" in out
    assert "cast" in out
    assert "clock time" in out


def test_behaviour_rules_are_present():
    out = render()
    assert "Never say a card was added unless the tool returned a card id" in out
    assert "Zero rows is not a business result" in out


def test_measure_filter_is_shown():
    out = render(measures=[measure("dc1", filter="warehouse = 'DC1'")])
    assert "where warehouse = 'DC1'" in out


# ------------------------------------------------------------------ size

def test_the_index_stays_affordable_at_120_tables():
    """~4 chars per token. The index is the one part that grows with the warehouse."""
    index = render_table_index(many_tables(120))
    assert len(index) // 4 < 4000, f"index is ~{len(index) // 4} tokens"


def test_the_whole_prompt_stays_under_the_ceiling_at_120_tables():
    out = render_hot_catalog(
        tables=many_tables(120),
        metrics=[metric(f"m{i}") for i in range(20)],
        measures=[measure(f"a{i}") for i in range(20)],
        glossary=[term(f"T{i}", f"Term {i}") for i in range(45)],
        examples=[example(f"Q{i}?", "SELECT count() FROM ct_master.v_scwt_task")
                  for i in range(25)],
    )
    assert len(out) // 4 < 16000, f"prompt is ~{len(out) // 4} tokens"


def test_no_columns_are_rendered():
    """At ~10,000 columns they cannot be in the prompt; describe_table exists for this."""
    out = render()
    assert "pick_qty" not in out


# ------------------------------------------------------------------ rounding

def test_round_count():
    assert _round_count(0) == "empty"
    assert _round_count(None) == "empty"
    assert _round_count(50) == "<100"
    assert _round_count(1_500) == "~1.5k"
    assert _round_count(221_851) == "~222k"
    assert _round_count(2_500_000) == "~2.5M"


# ------------------------------------------------------------------ board context

def test_board_context_describes_each_binding():
    board = SimpleNamespace(id="b1", name="Ops")
    cards = [
        SimpleNamespace(id="c1", type="kpi", title="Picks", position=0,
                        metric_binding={"metric_id": "picks"}, query_binding=None),
        SimpleNamespace(id="c2", type="bar", title="By whse", position=1,
                        metric_binding={"metric_id": "picks", "group_by": "warehouse"},
                        query_binding=None),
        SimpleNamespace(id="c3", type="table", title="Top items", position=2,
                        metric_binding=None, query_binding={"sql": "SELECT 1"}),
        SimpleNamespace(id="c4", type="kpi", title="Seeded", position=3,
                        metric_binding=None, query_binding=None),
    ]
    out = render_board_context(board, cards)
    assert "metric picks by warehouse" in out
    assert "stored query" in out
    assert "sample data" in out


def test_board_context_on_an_empty_board():
    out = render_board_context(SimpleNamespace(id="b1", name="Ops"), [])
    assert "no cards yet" in out


def test_board_context_with_no_board_is_empty():
    assert render_board_context(None, []) == ""


# ------------------------------------------------------------------ cache

def test_cache_returns_the_same_object_for_unchanged_bytes():
    """An equal-but-new string would still be a cache miss for the model."""
    cache = CatalogCache(ttl_s=60)
    first = cache.put(render())
    second = cache.put(render())
    assert first is second


def test_cache_replaces_when_the_bytes_change():
    cache = CatalogCache(ttl_s=60)
    cache.put("one")
    assert cache.put("two") == "two"
    assert cache.get() == "two"


def test_expired_cache_returns_nothing():
    cache = CatalogCache(ttl_s=0)
    cache.put("x")
    assert cache.get() is None


def test_board_context_lists_the_board_variables():
    from types import SimpleNamespace
    from app.ai.prompt import render_board_context
    board = SimpleNamespace(name="Ops", id="b1", variables=[
        {"key": "facility", "value": "1"}, {"key": "date", "value": None}])
    cards = [SimpleNamespace(id="c1", type="kpi", title="UPH", position=0, query_binding=None,
                             metric_binding={"metric_id": "uph", "ignore_board": True})]
    text = render_board_context(board, cards)
    assert "Board variables (fed to every card): facility=1, date=(not set)" in text
    assert "metric uph (ignores the board's variables)" in text
