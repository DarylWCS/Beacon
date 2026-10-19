"""Shared fakes: no ct-api, no ClickHouse."""

import hashlib

KEY = "ctq_testkey123456"
KEY_HASH = hashlib.sha256(KEY.encode()).hexdigest()


def client_row(**over) -> dict:
    row = {"id": "c1", "name": "powerbi", "key_hash": KEY_HASH,
           "scopes": ["odata:measures", "odata:dimensions"],
           "rate_limit_per_min": 600, "max_result_rows": 100_000,
           "odata_page_size": 10_000, "max_window_days": 92, "tenant_db": "ct_reporting"}
    row.update(over)
    return row


class FakeRegistry:
    def __init__(self, *rows):
        self._c = {r["key_hash"]: r for r in rows}

    def lookup(self, h):
        return self._c.get(h)

    def count(self):
        return len(self._c)

    def all(self):
        return list(self._c.values())


class Result:
    def __init__(self, column_names, rows):
        self.column_names = column_names
        self.result_rows = rows


class FakeCh:
    """Answers queries from a {sql-substring: (columns, rows)} map; records inserts."""

    def __init__(self, answers=None, database="ct_reporting", available=True):
        self.answers = answers or {}
        self.database = database
        self.available = available
        self.queries, self.inserted, self.commands = [], [], []

    def query(self, sql, params=None):
        self.queries.append((sql, params or {}))
        for needle, (cols, rows) in self.answers.items():
            if needle in sql:
                return Result(cols, rows)
        raise AssertionError(f"unexpected query: {sql}")

    def command(self, sql):
        self.commands.append(sql)

    def insert(self, table, rows, column_names):
        self.inserted.append((table, rows, column_names))

    def ping(self):
        return self.available

    def describe_target(self):
        return {"host": "fake", "database": self.database, "username": "ct_odata_reader",
                "secure": True} if self.available else None


def basic(user: str, key: str) -> dict:
    import base64
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{key}".encode()).decode()}
