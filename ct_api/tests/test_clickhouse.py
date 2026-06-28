import app.clickhouse as ch


def test_ch_query_passes_sql_and_params_and_returns_rows(monkeypatch):
    seen = {}

    class FakeResult:
        result_rows = [(7,)]

    class FakeClient:
        def query(self, sql, parameters=None):
            seen["sql"] = sql
            seen["params"] = parameters
            return FakeResult()

    ch._get_client.cache_clear()
    monkeypatch.setattr(ch, "_get_client", lambda: FakeClient())
    rows = ch.ch_query("SELECT 1", {"a": 1})

    assert rows == [(7,)]
    assert seen["sql"] == "SELECT 1"
    assert seen["params"] == {"a": 1}


def test_get_ch_query_returns_callable():
    assert ch.get_ch_query() is ch.ch_query
