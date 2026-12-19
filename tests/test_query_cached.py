"""query_cached: cache-aside over query(), plus its DB-security properties
(scope isolation, poisoned-entry rejection, required TTL). No server needed; a
tiny stateful peer keeps a key/value store and counts SQL queries."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from _peers import EnvelopePeer

from tricoredb import (
    FEATURE_SERVER_PARAMS,
    FEATURE_SESSION_TXN,
    ProtocolError,
    Rows,
    TriCore,
    TriCoreError,
)

ROWS = {"columns": ["n"], "rows": [["1"]]}


def _env(rid: str, data: Any) -> dict[str, Any]:
    return {"request_id": rid, "status": "ok", "data": data, "diagnostics": {}}


class Session:
    """A peer with a cache store and a query counter, driving a real client."""

    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.queries = 0
        self.set_fresh = 0
        self.deleted: Any = None
        self.fresh_read: Any = None
        self.peer = EnvelopePeer(self._respond, features=FEATURE_SERVER_PARAMS | FEATURE_SESSION_TXN)
        self.db = TriCore.connect("127.0.0.1", self.peer.port)

    def _respond(self, rid: str, _n: int, body: dict[str, Any]) -> dict[str, Any]:
        op = body["op"]
        sql = op.get("Sql")
        cache = op.get("Cache")
        if sql and "Query" in sql:
            self.queries += 1
            return _env(rid, {"Rows": ROWS})
        if cache and "Get" in cache:
            g = cache["Get"]
            v = self.store.get(f"{g['namespace']}|{g['key']}")
            return _env(rid, {"CacheValue": v})
        if cache and "Set" in cache:
            s = cache["Set"]
            self.store[f"{s['namespace']}|{s['key']}"] = s["value"]
            return _env(rid, {"Json": {}})
        if cache and "GetFresh" in cache:
            return _env(rid, self.fresh_read or {"Json": {"state": "missing", "lease": True}})
        if cache and "SetFresh" in cache:
            s = cache["SetFresh"]
            self.store[f"{s['namespace']}|{s['key']}"] = s["value"]
            self.set_fresh += 1
            return _env(rid, {"Json": {"set": True, "freshUntilMs": 1}})
        if cache and "Delete" in cache:
            dkey = cache["Delete"]
            k = f"{dkey['namespace']}|{dkey['key']}"
            self.deleted = dkey
            existed = k in self.store
            self.store.pop(k, None)
            return _env(rid, {"Json": {"deleted": existed}})
        return _env(rid, {"Json": {}})

    def close(self) -> None:
        self.db.close()
        self.peer.close()


@pytest.fixture
def s() -> Iterator[Session]:
    sess = Session()
    try:
        yield sess
    finally:
        sess.close()


def test_miss_then_hit(s: Session) -> None:
    first = s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)
    second = s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)
    assert isinstance(first, Rows) and first.rows == [["1"]]
    assert second.rows == first.rows
    assert s.queries == 1, "the SQL engine is asked exactly once"


def test_args_key_the_entry(s: Session) -> None:
    s.db.query_cached("SELECT ?", [1], ttl_ms=60_000)
    s.db.query_cached("SELECT ?", [1], ttl_ms=60_000)
    s.db.query_cached("SELECT ?", [2], ttl_ms=60_000)
    assert s.queries == 2, "args [1] shared a hit; args [2] missed"


def test_force_recomputes(s: Session) -> None:
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, force=True)
    assert s.queries == 2


def test_custom_namespace_and_key(s: Session) -> None:
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, namespace="reports", key="daily")
    assert "reports|daily" in s.store


def test_ttl_must_be_positive(s: Session) -> None:
    with pytest.raises(TriCoreError, match="positive"):
        s.db.query_cached("SELECT 1", ttl_ms=0)
    with pytest.raises(TriCoreError, match="positive"):
        s.db.query_cached("SELECT 1", ttl_ms=-5)
    with pytest.raises(TriCoreError, match="positive"):
        s.db.query_cached("SELECT 1", ttl_ms=True)  # type: ignore[arg-type]
    assert s.queries == 0


# -- DB security properties --

def test_scope_isolates_entries(s: Session) -> None:
    s.db.query_cached("SELECT * FROM me", ttl_ms=60_000, scope="user:1")
    s.db.query_cached("SELECT * FROM me", ttl_ms=60_000, scope="user:1")  # hit
    s.db.query_cached("SELECT * FROM me", ttl_ms=60_000, scope="user:2")  # miss
    assert s.queries == 2, "user:1 shared a hit; user:2 got its own entry"
    assert len(s.store) == 2, "the two scopes are stored under different keys"


def test_scope_and_no_scope_differ(s: Session) -> None:
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, scope="user:1")
    assert s.queries == 2
    assert len(s.store) == 2


def test_poisoned_entry_is_rejected(s: Session) -> None:
    s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)
    (k,) = tuple(s.store)
    s.store[k] = list(b'"not a rows object"')  # bytes a namespace writer could plant
    with pytest.raises(ProtocolError, match="not a rows payload"):
        s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000)


def test_invalidate_targets_the_scope(s: Session) -> None:
    s.db.query_cached("SELECT * FROM me", ttl_ms=60_000, scope="user:1")
    s.db.query_cached("SELECT * FROM me", ttl_ms=60_000, scope="user:2")
    assert len(s.store) == 2
    assert s.db.query_cache_invalidate("SELECT * FROM me", scope="user:1") is True
    assert len(s.store) == 1, "only user:1's entry was removed; user:2 remains"


def test_stampede_fresh_served(s: Session) -> None:
    import json
    s.fresh_read = {"Json": {"state": "fresh", "value": json.dumps(ROWS)}}
    rows = s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, stampede=True)
    assert rows.rows == [["1"]]
    assert s.queries == 0


def test_stampede_lease_holder_writes(s: Session) -> None:
    s.fresh_read = {"Json": {"state": "missing", "lease": True}}
    rows = s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, stampede=True)
    assert rows.rows == [["1"]]
    assert s.queries == 1 and s.set_fresh == 1


def test_stampede_miss_not_owned_does_not_write(s: Session) -> None:
    s.fresh_read = {"Json": {"state": "missing", "lease": False, "retryAfterMs": 50}}
    rows = s.db.query_cached("SELECT 1 AS n", ttl_ms=60_000, stampede=True)
    assert rows.rows == [["1"]]
    assert s.queries == 1 and s.set_fresh == 0
