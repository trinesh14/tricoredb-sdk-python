"""The operations added for server 0.1.0-rc.3: the exact ``op`` each typed
method puts on the wire, and what it makes of the answer. No server needed;
the answers are the shapes a live 0.1.0-rc.3 server returned."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Callable

import pytest
from _peers import EnvelopePeer

from tricoredb import Bulk, CacheLock, Expiry, Filter, FreshRead, SearchOptions, TriCore, TriCoreError

MISSING = object()
INF = float("inf")
FMAX = 1.7976931348623157e308


def B(text: str) -> list[int]:
    return list(text.encode())


class Session:
    """A connection to a peer that records each request and answers with ``self.reply``."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.reply: Any = {"Json": {}}
        self.answer: Callable[[dict[str, Any]], Any] = lambda body: None
        self.peer = EnvelopePeer(self._respond)
        self.db = TriCore.connect("127.0.0.1", self.peer.port)

    def _respond(self, rid: str, _n: int, body: dict[str, Any]) -> dict[str, Any]:
        self.sent.append(body)
        scripted = self.answer(body)
        if scripted is not None:
            return {"request_id": rid, **scripted}
        return {"request_id": rid, "status": "ok", "data": self.reply, "diagnostics": {}}

    def close(self) -> None:
        self.db.close()
        self.peer.close()


@pytest.fixture(scope="module")
def session() -> Iterator[Session]:
    s = Session()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def fresh() -> Iterator[Session]:
    s = Session()
    try:
        yield s
    finally:
        s.close()


K = {"namespace": "n", "key": "k"}

# (name, call, op the method must send, reply data, expected result)
CASES: list[tuple[Any, ...]] = [
    # -- cache
    ("set_fresh", lambda d: d.cache_set_fresh("n", "k", b"v", 500, 9000),
     {"Cache": {"SetFresh": {**K, "value": B("v"), "fresh_ms": 500, "ttl_ms": 9000}}},
     {"Json": {"set": True, "freshUntilMs": 17}}, {"set": True, "freshUntilMs": 17}),
    ("get_fresh text", lambda d: d.cache_get_fresh("n", "k", "me", 1000),
     {"Cache": {"GetFresh": {**K, "owner": "me", "lease_ms": 1000}}},
     {"Json": {"state": "fresh", "value": "v"}}, FreshRead("fresh", b"v")),
    ("get_fresh binary", lambda d: d.cache_get_fresh("n", "k", "me", 1000),
     {"Cache": {"GetFresh": {**K, "owner": "me", "lease_ms": 1000}}},
     {"Json": {"state": "stale", "valueHex": "fffe0041", "refresh": True}},
     FreshRead("stale", b"\xff\xfe\x00A", refresh=True)),
    ("get_fresh miss", lambda d: d.cache_get_fresh("n", "k", "me", 1000),
     {"Cache": {"GetFresh": {**K, "owner": "me", "lease_ms": 1000}}},
     {"Json": {"state": "miss", "lease": False, "retryAfterMs": 988}},
     FreshRead("miss", None, lease=False, retry_after_ms=988)),
    ("set_missing", lambda d: d.cache_set_missing("n", "k", 60000),
     {"Cache": {"SetMissing": {**K, "ttl_ms": 60000}}}, {"Json": {"set": True}}, None),
    ("warm", lambda d: d.cache_warm("n", [("a", b"x"), ("b", "y")], 5000),
     {"Cache": {"Warm": {"namespace": "n", "entries": [{"key": "a", "value": B("x")}, {"key": "b", "value": B("y")}],
                         "ttl_ms": 5000}}},
     {"Json": {"written": 1, "alreadyCached": 1}}, {"written": 1, "alreadyCached": 1}),
    ("mget", lambda d: d.cache_mget("n", ["a", "zz", "a"]),
     {"Cache": {"MGet": {"namespace": "n", "keys": ["a", "zz", "a"]}}},
     {"CacheValues": [[97], None, [97]]}, [b"a", None, b"a"]),
    ("mset", lambda d: d.cache_mset("n", [("a", b"x")]),
     {"Cache": {"MSet": {"namespace": "n", "entries": [{"key": "a", "value": B("x")}], "ttl_ms": None}}},
     {"Json": {"set": 1}}, 1),
    ("set_if default expiry", lambda d: d.cache_set_if("n", "k", b"v", "IfAbsent"),
     {"Cache": {"SetIf": {**K, "value": B("v"), "condition": "IfAbsent", "expiry": "Clear"}}},
     {"Json": {"set": False}}, False),
    ("set_if with ttl", lambda d: d.cache_set_if("n", "k", b"v", "IfPresent", Expiry.set(50)),
     {"Cache": {"SetIf": {**K, "value": B("v"), "condition": "IfPresent", "expiry": {"Set": {"ttl_ms": 50}}}}},
     {"Json": {"set": True}}, True),
    ("set_if keep", lambda d: d.cache_set_if("n", "k", b"v", "Always", Expiry.keep()),
     {"Cache": {"SetIf": {**K, "value": B("v"), "condition": "Always", "expiry": "Keep"}}}, MISSING, MISSING),
    ("zadd", lambda d: d.cache_zadd("n", "z", [(b"a", 1.5), ("b", -2)]),
     {"Cache": {"ZAdd": {"namespace": "n", "key": "z",
                         "members": [{"score": 1.5, "member": B("a")}, {"score": -2.0, "member": B("b")}]}}},
     {"Json": {"added": 2, "updated": 0}}, {"added": 2, "updated": 0}),
    ("zrem", lambda d: d.cache_zrem("n", "z", [b"a", b"b"]),
     {"Cache": {"ZRem": {"namespace": "n", "key": "z", "members": [B("a"), B("b")]}}}, {"Json": {"removed": 1}}, 1),
    ("zscore", lambda d: d.cache_zscore("n", "z", b"a"),
     {"Cache": {"ZScore": {"namespace": "n", "key": "z", "member": B("a")}}}, {"Json": {"score": 9.0}}, 9.0),
    ("zscore absent", lambda d: d.cache_zscore("n", "z", b"a"),
     {"Cache": {"ZScore": {"namespace": "n", "key": "z", "member": B("a")}}}, {"Json": {"score": None}}, None),
    ("zcard", lambda d: d.cache_zcard("n", "z"),
     {"Cache": {"ZCard": {"namespace": "n", "key": "z"}}}, {"Json": {"cardinality": 4}}, 4),
    ("zrank", lambda d: d.cache_zrank("n", "z", b"a"),
     {"Cache": {"ZRank": {"namespace": "n", "key": "z", "member": B("a"), "rev": False}}}, {"Json": {"rank": 0}}, 0),
    ("zrank rev absent", lambda d: d.cache_zrank("n", "z", b"a", rev=True),
     {"Cache": {"ZRank": {"namespace": "n", "key": "z", "member": B("a"), "rev": True}}},
     {"Json": {"rank": None}}, None),
    ("zrange", lambda d: d.cache_zrange("n", "z", 0, -1),
     {"Cache": {"ZRange": {"namespace": "n", "key": "z", "start": 0, "stop": -1, "rev": False, "with_scores": False}}},
     {"Json": {"count": 2, "members": [[98], [97]]}}, [b"b", b"a"]),
    ("zrange_with_scores", lambda d: d.cache_zrange_with_scores("n", "z", 0, 1, rev=True),
     {"Cache": {"ZRange": {"namespace": "n", "key": "z", "start": 0, "stop": 1, "rev": True, "with_scores": True}}},
     {"Json": {"count": 1, "members": [{"member": [97], "score": 9.0}]}}, [(b"a", 9.0)]),
    ("zrangebyscore", lambda d: d.cache_zrangebyscore("n", "z", 2, (100, True)),
     {"Cache": {"ZRangeByScore": {"namespace": "n", "key": "z", "min": {"value": 2.0, "exclusive": False},
                                  "max": {"value": 100.0, "exclusive": True}, "rev": False,
                                  "with_scores": False, "limit": None}}},
     {"Json": {"count": 1, "members": [[97]]}}, [b"a"]),
    ("zrangebyscore open ends", lambda d: d.cache_zrangebyscore("n", "z", -INF, INF, rev=True, limit=(0, 2)),
     {"Cache": {"ZRangeByScore": {"namespace": "n", "key": "z", "min": {"value": -FMAX, "exclusive": False},
                                  "max": {"value": FMAX, "exclusive": False}, "rev": True,
                                  "with_scores": False, "limit": [0, 2]}}}, MISSING, MISSING),
    ("zrangebyscore_with_scores", lambda d: d.cache_zrangebyscore_with_scores("n", "z", 0, 5),
     {"Cache": {"ZRangeByScore": {"namespace": "n", "key": "z", "min": {"value": 0.0, "exclusive": False},
                                  "max": {"value": 5.0, "exclusive": False}, "rev": False,
                                  "with_scores": True, "limit": None}}},
     {"Json": {"count": 1, "members": [{"member": [99], "score": 3.0}]}}, [(b"c", 3.0)]),
    ("zincrby", lambda d: d.cache_zincrby("n", "z", b"a", 0.25),
     {"Cache": {"ZIncrBy": {"namespace": "n", "key": "z", "member": B("a"), "by": 0.25}}},
     {"Json": {"score": 2.25}}, 2.25),
    ("lock_acquire", lambda d: d.cache_lock_acquire("n", "lk", "me", 30000),
     {"Cache": {"LockAcquire": {"namespace": "n", "key": "lk", "owner": "me", "ttl_ms": 30000}}},
     {"Json": {"acquired": True, "expiresAtMs": 5, "holder": "me", "token": 1}}, CacheLock(True, 1, "me", 5)),
    ("lock_acquire refused", lambda d: d.cache_lock_acquire("n", "lk", "you", 30000),
     {"Cache": {"LockAcquire": {"namespace": "n", "key": "lk", "owner": "you", "ttl_ms": 30000}}},
     {"Json": {"acquired": False, "expiresAtMs": 5, "holder": "me", "token": None}},
     CacheLock(False, None, "me", 5)),
    ("lock_renew", lambda d: d.cache_lock_renew("n", "lk", "me", 30000),
     {"Cache": {"LockRenew": {"namespace": "n", "key": "lk", "owner": "me", "ttl_ms": 30000}}},
     {"Json": {"expiresAtMs": 6, "renewed": True, "token": 1}}, {"expiresAtMs": 6, "renewed": True, "token": 1}),
    ("lock_release", lambda d: d.cache_lock_release("n", "lk", "me"),
     {"Cache": {"LockRelease": {"namespace": "n", "key": "lk", "owner": "me"}}}, {"Json": {"released": True}}, True),
    ("set_bit", lambda d: d.cache_set_bit("n", "bm", 7, True),
     {"Cache": {"SetBit": {"namespace": "n", "key": "bm", "offset": 7, "value": True}}}, {"Json": {"previous": 0}}, 0),
    ("get_bit", lambda d: d.cache_get_bit("n", "bm", 7),
     {"Cache": {"GetBit": {"namespace": "n", "key": "bm", "offset": 7}}}, {"Json": {"bit": 1}}, 1),
    ("bit_count", lambda d: d.cache_bit_count("n", "bm"),
     {"Cache": {"BitCount": {"namespace": "n", "key": "bm", "range": None}}}, {"Json": {"count": 3}}, 3),
    ("bit_count range", lambda d: d.cache_bit_count("n", "bm", (0, -1)),
     {"Cache": {"BitCount": {"namespace": "n", "key": "bm", "range": [0, -1]}}}, MISSING, MISSING),
    ("bit_pos", lambda d: d.cache_bit_pos("n", "bm", True, (1, 2)),
     {"Cache": {"BitPos": {"namespace": "n", "key": "bm", "bit": True, "range": [1, 2]}}},
     {"Json": {"position": -1}}, -1),
    ("bit_op", lambda d: d.cache_bit_op("n", "Or", "dst", ["a", "b"]),
     {"Cache": {"BitOp": {"namespace": "n", "op": "Or", "dest": "dst", "keys": ["a", "b"]}}},
     {"Json": {"length": 1}}, 1),
    ("pfadd", lambda d: d.cache_pfadd("n", "h", [b"a", b"b"]),
     {"Cache": {"PfAdd": {"namespace": "n", "key": "h", "elements": [B("a"), B("b")]}}},
     {"Json": {"changed": True}}, True),
    ("pfcount", lambda d: d.cache_pfcount("n", ["h1", "h2"]),
     {"Cache": {"PfCount": {"namespace": "n", "keys": ["h1", "h2"]}}}, {"Json": {"count": 4}}, 4),
    ("pfmerge", lambda d: d.cache_pfmerge("n", "h3", ["h1", "h2"]),
     {"Cache": {"PfMerge": {"namespace": "n", "dest": "h3", "sources": ["h1", "h2"]}}},
     {"Json": {"merged": True}}, None),
    ("lmove", lambda d: d.cache_lmove("n", "l1", "l2", "Left", "Right"),
     {"Cache": {"LMove": {"namespace": "n", "source": "l1", "destination": "l2", "from": "Left", "to": "Right"}}},
     {"CacheValue": [1]}, b"\x01"),
    ("expire_at", lambda d: d.cache_expire_at("n", "k", 4102444800000),
     {"Cache": {"ExpireAt": {**K, "at_ms": 4102444800000}}},
     {"Json": {"deleted": False, "updated": True}}, {"deleted": False, "updated": True}),
    ("stats", lambda d: d.cache_stats(), {"Cache": "Stats"},
     {"Json": {"hits": 10, "misses": 3}}, {"hits": 10, "misses": 3}),
    ("flush_database", lambda d: d.cache_flush_database("scratch"), {"Cache": "FlushDatabase"},
     {"Json": {"cleared": 7}}, 7),
    ("append", lambda d: d.cache_append("n", "k", b"hi"),
     {"Cache": {"Append": {**K, "value": B("hi")}}}, {"Json": {"length": 2}}, 2),
    ("compare_and_swap", lambda d: d.cache_compare_and_swap("n", "k", b"old", b"new", 5000),
     {"Cache": {"CompareAndSwap": {**K, "expected": B("old"), "value": B("new"), "ttl_ms": 5000}}},
     {"Json": {"swapped": False, "current": "v"}},
     {"swapped": False, "current": b"v", "current_is_binary": False}),
    ("compare_and_swap absent to deleted", lambda d: d.cache_compare_and_swap("n", "k", None, None),
     {"Cache": {"CompareAndSwap": {**K, "expected": None, "value": None, "ttl_ms": None}}},
     {"Json": {"swapped": False, "currentIsBinary": True}},
     {"swapped": False, "current": None, "current_is_binary": True}),
    ("get_del", lambda d: d.cache_get_del("n", "k"), {"Cache": {"GetDel": K}}, {"CacheValue": None}, None),
    ("get_set", lambda d: d.cache_get_set("n", "k", b"v", 9000),
     {"Cache": {"GetSet": {**K, "value": B("v"), "ttl_ms": 9000}}}, {"CacheValue": [49]}, b"1"),
    ("get_ex", lambda d: d.cache_get_ex("n", "k", Expiry.clear()),
     {"Cache": {"GetEx": {**K, "expiry": "Clear"}}}, {"CacheValue": [50]}, b"2"),
    ("ltrim", lambda d: d.cache_ltrim("n", "l", 0, 1),
     {"Cache": {"LTrim": {"namespace": "n", "key": "l", "start": 0, "stop": 1}}},
     {"Json": {"length": 2, "removed": 1}}, {"length": 2, "removed": 1}),
    ("sunion", lambda d: d.cache_sunion("n", ["s1", "s2"]),
     {"Cache": {"SUnion": {"namespace": "n", "keys": ["s1", "s2"]}}},
     {"Json": {"count": 2, "members": [[1], [2]]}}, [b"\x01", b"\x02"]),
    ("sinter", lambda d: d.cache_sinter("n", ["s1", "s2"]),
     {"Cache": {"SInter": {"namespace": "n", "keys": ["s1", "s2"]}}}, {"Json": {"count": 0, "members": []}}, []),
    ("sdiff", lambda d: d.cache_sdiff("n", ["s1", "s2"]),
     {"Cache": {"SDiff": {"namespace": "n", "keys": ["s1", "s2"]}}},
     {"Json": {"count": 1, "members": [[1]]}}, [b"\x01"]),
    ("srandmember", lambda d: d.cache_srandmember("n", "s"),
     {"Cache": {"SRandMember": {"namespace": "n", "key": "s", "count": None}}},
     {"Json": {"count": 1, "members": [[1]]}}, [b"\x01"]),
    ("srandmember with replacement", lambda d: d.cache_srandmember("n", "s", -5),
     {"Cache": {"SRandMember": {"namespace": "n", "key": "s", "count": -5}}}, MISSING, MISSING),
    ("hincrby", lambda d: d.cache_hincrby("n", "h", b"f", 5),
     {"Cache": {"HIncrBy": {"namespace": "n", "key": "h", "field": B("f"), "by": 5}}}, {"Json": {"value": 5}}, 5),
    ("hincrby by one", lambda d: d.cache_hincrby("n", "h", b"f"),
     {"Cache": {"HIncrBy": {"namespace": "n", "key": "h", "field": B("f"), "by": 1}}}, MISSING, MISSING),
    ("pipeline", lambda d: d.cache_pipeline([{"Get": K}, "Ping"]),
     {"Cache": {"Pipeline": {"ops": [{"Get": K}, "Ping"]}}},
     {"Json": {"results": [{"ok": {"CacheValue": [1]}}, {"error": "boom"}]}},
     [{"ok": {"CacheValue": [1]}}, {"error": "boom"}]),
    ("transaction", lambda d: d.cache_transaction([{"Incr": {**K, "by": 2}}]),
     {"Cache": {"Transaction": {"ops": [{"Incr": {**K, "by": 2}}]}}},
     {"Json": {"results": [{"ok": {"Json": {"value": 2}}}]}}, [{"ok": {"Json": {"value": 2}}}]),
    ("script_load", lambda d: d.cache_script_load("s", [{"Incr": {"namespace": "n", "key": "$1", "by": 1}}]),
     {"Cache": {"ScriptLoad": {"name": "s", "ops": [{"Incr": {"namespace": "n", "key": "$1", "by": 1}}]}}},
     {"Json": {"loaded": "s", "ops": 1}}, {"loaded": "s", "ops": 1}),
    ("script_run", lambda d: d.cache_script_run("s", ["a", "b"]),
     {"Cache": {"ScriptRun": {"name": "s", "args": ["a", "b"]}}},
     {"Json": {"ops": [], "results": [{"ok": {"Json": {"value": 1}}}]}},
     {"ops": [], "results": [{"ok": {"Json": {"value": 1}}}]}),
    ("script_run no args", lambda d: d.cache_script_run("s"), {"Cache": {"ScriptRun": {"name": "s"}}},
     MISSING, MISSING),
    ("hot_keys", lambda d: d.cache_hot_keys(3), {"Cache": {"HotKeys": {"limit": 3}}}, MISSING, MISSING),
    ("hot_keys no limit", lambda d: d.cache_hot_keys(), {"Cache": {"HotKeys": {}}}, MISSING, MISSING),
    ("purge_expired", lambda d: d.cache_purge_expired(), {"Cache": "PurgeExpired"}, {"Json": {"purged": 4}}, 4),
    ("blpop", lambda d: d.cache_blpop("n", ["l1", "l2"], 100),
     {"Cache": {"BLPop": {"namespace": "n", "keys": ["l1", "l2"], "timeout_ms": 100}}},
     {"CacheValues": [[108, 49], [2]]}, ("l1", b"\x02")),
    ("brpop timed out", lambda d: d.cache_brpop("n", ["l1"], 100),
     {"Cache": {"BRPop": {"namespace": "n", "keys": ["l1"], "timeout_ms": 100}}},
     {"CacheValues": [None, None]}, None),
    ("set_namespace_limit", lambda d: d.cache_set_namespace_limit("n", max_keys=2, max_bytes=1000),
     {"Cache": {"SetNamespaceLimit": {"namespace": "n", "max_keys": 2, "max_bytes": 1000}}},
     {"Json": {"bytes": 0, "keys": 0, "max_bytes": 1000, "max_keys": 2, "namespace": "n"}},
     {"bytes": 0, "keys": 0, "max_bytes": 1000, "max_keys": 2, "namespace": "n"}),
    ("set_namespace_limit removed", lambda d: d.cache_set_namespace_limit("n"),
     {"Cache": {"SetNamespaceLimit": {"namespace": "n"}}}, MISSING, MISSING),
    ("get_namespace_limit", lambda d: d.cache_get_namespace_limit("n"),
     {"Cache": {"GetNamespaceLimit": {"namespace": "n"}}}, MISSING, MISSING),
    ("publish", lambda d: d.cache_publish("ch", "hello"),
     {"Cache": {"Publish": {"channel": "ch", "message": "hello"}}}, {"Json": {"channel": "ch", "id": 3}}, 3),
    ("poll", lambda d: d.cache_poll(["ch", "x*"]), {"Cache": {"Poll": {"channels": ["ch", "x*"]}}},
     {"Json": {"messages": [], "next": 3}}, {"messages": [], "next": 3}),
    ("poll from an id", lambda d: d.cache_poll(["ch"], after=3, limit=10),
     {"Cache": {"Poll": {"channels": ["ch"], "after": 3, "limit": 10}}}, MISSING, MISSING),

    # -- document
    ("doc_replace", lambda d: d.doc_replace("c", "a", {"n": 1}),
     {"Document": {"Replace": {"collection": "c", "id": "a", "document": {"n": 1}}}},
     {"Json": {"id": "a", "inserted": False, "replaced": True}}, {"id": "a", "inserted": False, "replaced": True}),
    ("doc_replace every option",
     lambda d: d.doc_replace("c", "a", {"n": 1}, upsert=True, return_="After", expected_version=2),
     {"Document": {"Replace": {"collection": "c", "id": "a", "document": {"n": 1}, "upsert": True,
                               "return": "After", "expected_version": 2}}}, MISSING, MISSING),
    ("doc_insert_many", lambda d: d.doc_insert_many("c", [{"_id": "a"}, {"n": 2}]),
     {"Document": {"InsertMany": {"collection": "c", "documents": [{"_id": "a"}, {"n": 2}]}}},
     {"Json": {"ids": ["a", "8678"], "inserted": 2}}, ["a", "8678"]),
    ("doc_delete_many", lambda d: d.doc_delete_many("c", Filter.eq("city", "Oslo")),
     {"Document": {"DeleteMany": {"collection": "c", "filter": {"Eq": {"field": "city", "value": "Oslo"}}}}},
     {"Json": {"deleted": 2}}, 2),
    ("doc_rename_collection", lambda d: d.doc_rename_collection("c", "d"),
     {"Document": {"RenameCollection": {"collection": "c", "to": "d"}}},
     {"Json": {"renamed": True, "from": "c", "to": "d"}}, {"renamed": True, "from": "c", "to": "d"}),
    ("doc_purge_expired", lambda d: d.doc_purge_expired("c"),
     {"Document": {"PurgeExpired": {"collection": "c"}}},
     {"Json": {"more": False, "purged": 0}}, {"more": False, "purged": 0}),
    ("doc_explain", lambda d: d.doc_explain("c"), {"Document": {"Explain": {"collection": "c", "filter": "All"}}},
     {"Json": {"plan": "FindScan"}}, {"plan": "FindScan"}),
    ("doc_explain every option",
     lambda d: d.doc_explain("c", Filter.eq("a", 1), limit=1, sort=[{"field": "n", "descending": True}], skip=2),
     {"Document": {"Explain": {"collection": "c", "filter": {"Eq": {"field": "a", "value": 1}}, "limit": 1,
                               "sort": [{"field": "n", "descending": True}], "skip": 2}}}, MISSING, MISSING),
    ("doc_rebuild_index", lambda d: d.doc_rebuild_index("c", "by_city"),
     {"Document": {"RebuildIndex": {"collection": "c", "index_name": "by_city"}}},
     {"Json": {"documents": 5, "entries": 2, "rebuilt": "by_city"}},
     {"documents": 5, "entries": 2, "rebuilt": "by_city"}),
    ("doc_set_collection_options",
     lambda d: d.doc_set_collection_options("c", {"schema": {"required": ["n"]}, "versioned": True}),
     {"Document": {"SetCollectionOptions": {"collection": "c",
                                            "options": {"schema": {"required": ["n"]}, "versioned": True}}}},
     {"Json": {"documents_checked": 5, "updated": True}}, {"documents_checked": 5, "updated": True}),
    ("doc_get_collection_options", lambda d: d.doc_get_collection_options("c"),
     {"Document": {"GetCollectionOptions": {"collection": "c"}}},
     {"Json": {"collection": "c", "options": {"versioned": False}}}, {"versioned": False}),
    ("doc_bulk_write", lambda d: d.doc_bulk_write("c", [
        Bulk.insert({"n": 1}, id="b1"), Bulk.insert({"n": 2}),
        Bulk.update_one("b1", set={"x": 1}, inc={"n": 4}),
        Bulk.update_one("b2", set={"n": 9}, upsert=True, expected_version=0),
        Bulk.replace("v1", {"n": 8}, expected_version=2), Bulk.replace("b3", {"n": 8}, upsert=True),
        Bulk.delete("c"), Bulk.delete("d", expected_version=3)]),
     {"Document": {"BulkWrite": {"collection": "c", "ops": [
         {"Insert": {"id": "b1", "document": {"n": 1}}},
         {"Insert": {"id": None, "document": {"n": 2}}},
         {"UpdateOne": {"id": "b1", "update": {"set": {"x": 1}, "inc": {"n": 4}}, "upsert": False,
                        "expected_version": None}},
         {"UpdateOne": {"id": "b2", "update": {"set": {"n": 9}}, "upsert": True, "expected_version": 0}},
         {"Replace": {"id": "v1", "document": {"n": 8}, "upsert": False, "expected_version": 2}},
         {"Replace": {"id": "b3", "document": {"n": 8}, "upsert": True, "expected_version": None}},
         {"Delete": {"id": "c", "expected_version": None}},
         {"Delete": {"id": "d", "expected_version": 3}}]}}},
     {"Json": {"deleted": 1, "inserted": 2}}, {"deleted": 1, "inserted": 2}),

    # -- vector
    ("vector_embed", lambda d: d.vector_embed(["hello world", "bye"], 4),
     {"Vector": {"Embed": {"texts": ["hello world", "bye"], "dimension": 4}}},
     {"Json": {"dimension": 4, "vectors": [[0.5]]}}, {"dimension": 4, "vectors": [[0.5]]}),
    ("vector_upsert_text", lambda d: d.vector_upsert_text("c", [{"id": "t1", "text": "red", "metadata": {"k": 1}}]),
     {"Vector": {"UpsertText": {"collection": "c", "items": [{"id": "t1", "text": "red", "metadata": {"k": 1}}]}}},
     {"Json": {"embedder": "hash-v1", "upserted": 1}}, 1),
    ("vector_set_alias", lambda d: d.vector_set_alias("al", "c"),
     {"Vector": {"SetAlias": {"alias": "al", "collection": "c"}}}, {"Json": {"alias": "al"}}, None),
    ("vector_set_alias removed", lambda d: d.vector_set_alias("al"),
     {"Vector": {"SetAlias": {"alias": "al"}}}, MISSING, MISSING),
    ("vector_list_aliases", lambda d: d.vector_list_aliases(), {"Vector": "ListAliases"},
     {"Json": {"aliases": [{"alias": "al", "collection": "c"}]}}, [{"alias": "al", "collection": "c"}]),
    ("vector_add_named_vector", lambda d: d.vector_add_named_vector("c", "title", 2, "dot"),
     {"Vector": {"AddNamedVector": {"collection": "c", "name": "title", "dimension": 2, "metric": "dot"}}},
     {"Json": {"name": "title"}}, None),
    ("vector_add_named_vector default metric", lambda d: d.vector_add_named_vector("c", "title", 2),
     {"Vector": {"AddNamedVector": {"collection": "c", "name": "title", "dimension": 2, "metric": "cosine"}}},
     MISSING, MISSING),
    ("vector_upsert_named",
     lambda d: d.vector_upsert_named("c", "n1", {"default": (1, 0, 0), "title": [1, 2]}, {"kind": "named"}),
     {"Vector": {"UpsertNamed": {"collection": "c", "id": "n1",
                                 "vectors": {"default": [1.0, 0.0, 0.0], "title": [1.0, 2.0]},
                                 "metadata": {"kind": "named"}}}},
     {"Json": {"id": "n1", "vectors": 2}}, "n1"),
    ("vector_upsert_many",
     lambda d: d.vector_upsert_many("c", [{"id": "a", "vector": (1, 0), "metadata": {"k": 1}},
                                          {"id": "b", "vector": [0, 1]}]),
     {"Vector": {"UpsertMany": {"collection": "c", "items": [
         {"id": "a", "vector": [1.0, 0.0], "metadata": {"k": 1}},
         {"id": "b", "vector": [0.0, 1.0], "metadata": None}]}}},
     {"Json": {"upserted": 2}}, 2),
    ("vector_delete_many", lambda d: d.vector_delete_many("c", ["a", "nope"]),
     {"Vector": {"DeleteMany": {"collection": "c", "ids": ["a", "nope"]}}}, {"Json": {"deleted": 1}}, 1),
    ("vector_search_batch", lambda d: d.vector_search_batch("c", [[1, 0], (0, 1)], 2),
     {"Vector": {"SearchBatch": {"collection": "c", "vectors": [[1.0, 0.0], [0.0, 1.0]], "top_k": 2}}},
     {"Json": {"count": 2, "results": [[{"id": "a", "metadata": None, "score": 1.0}], []]}},
     [[{"id": "a", "metadata": None, "score": 1.0}], []]),
    ("vector_search_batch every option",
     lambda d: d.vector_search_batch("c", [[1, 0]], 2, filter={"kind": "x"}, min_score=0.1, include_vectors=True,
                                     options={"offset": 1, "include_metadata": False, "using": "title"}),
     {"Vector": {"SearchBatch": {"collection": "c", "vectors": [[1.0, 0.0]], "top_k": 2, "filter": {"kind": "x"},
                                 "min_score": 0.1, "include_vectors": True, "offset": 1,
                                 "include_metadata": False, "using": "title"}}}, MISSING, MISSING),
    ("vector_search with options", lambda d: d.vector_search("c", [1, 2], 2, options={"using": "title"}),
     {"Vector": {"Search": {"collection": "c", "vector": [1.0, 2.0], "top_k": 2, "filter": None,
                            "using": "title"}}}, MISSING, MISSING),
    ("vector_search with the newest typed options",
     lambda d: d.vector_search("c", [1, 2], 2, options=SearchOptions(
         ef_search=80, exact=False, score_metric="linf", filter_strategy="exact",
         hybrid_alpha=0.25, score_expr="score * 2")),
     {"Vector": {"Search": {"collection": "c", "vector": [1.0, 2.0], "top_k": 2, "filter": None,
                            "ef_search": 80, "exact": False, "score_metric": "linf",
                            "filter_strategy": "exact", "hybrid_alpha": 0.25,
                            "score_expr": "score * 2"}}}, MISSING, MISSING),
    ("vector_create_collection with l1 and binary",
     lambda d: d.vector_create_collection("c", 4, metric="l1", quantization="binary"),
     {"Vector": {"CreateCollection": {"collection": "c", "dimension": 4, "metric": "l1",
                                      "quantization": "binary"}}}, MISSING, MISSING),
    ("vector_search sends what it always sent", lambda d: d.vector_search("c", [1, 2], 2),
     {"Vector": {"Search": {"collection": "c", "vector": [1.0, 2.0], "top_k": 2, "filter": None}}},
     MISSING, MISSING),
    ("vector_delete_by_filter", lambda d: d.vector_delete_by_filter("c", {"kind": "y"}),
     {"Vector": {"DeleteByFilter": {"collection": "c", "filter": {"kind": "y"}}}}, {"Json": {"deleted": 1}}, 1),
    ("vector_update_by_filter", lambda d: d.vector_update_by_filter("c", {"kind": "x"}, {"flag": True}),
     {"Vector": {"UpdateByFilter": {"collection": "c", "filter": {"kind": "x"}, "set": {"flag": True}}}},
     {"Json": {"updated": 1}}, 1),
    ("vector_count", lambda d: d.vector_count("c"), {"Vector": {"Count": {"collection": "c"}}},
     {"Json": {"count": 5, "filtered": False}}, 5),
    ("vector_count filtered", lambda d: d.vector_count("c", {"kind": "x"}),
     {"Vector": {"Count": {"collection": "c", "filter": {"kind": "x"}}}}, MISSING, MISSING),
    ("vector_list_partitions", lambda d: d.vector_list_partitions("c"),
     {"Vector": {"ListPartitions": {"collection": "c"}}},
     {"Json": {"field": "_namespace", "partitions": [], "unpartitioned": 3}},
     {"field": "_namespace", "partitions": [], "unpartitioned": 3}),
    ("vector_list_partitions by tenant", lambda d: d.vector_list_partitions("c", "_tenant"),
     {"Vector": {"ListPartitions": {"collection": "c", "field": "_tenant"}}}, MISSING, MISSING),
    ("vector_rename_collection", lambda d: d.vector_rename_collection("c", "d"),
     {"Vector": {"RenameCollection": {"collection": "c", "to": "d"}}},
     {"Json": {"renamed": True, "moved": 2}}, {"renamed": True, "moved": 2}),
    ("vector_rebuild_index", lambda d: d.vector_rebuild_index("c"), {"Vector": {"RebuildIndex": {"collection": "c"}}},
     {"Json": {"rebuilt": True, "vectors": 5}}, {"rebuilt": True, "vectors": 5}),
    ("vector_index_stats", lambda d: d.vector_index_stats("c"), {"Vector": {"IndexStats": {"collection": "c"}}},
     {"Json": {"collection": "c", "index": "flat"}}, {"collection": "c", "index": "flat"}),
    ("vector_measure_recall", lambda d: d.vector_measure_recall("c"),
     {"Vector": {"MeasureRecall": {"collection": "c"}}}, {"Json": {"recall": 1.0}}, {"recall": 1.0}),
    ("vector_measure_recall every option", lambda d: d.vector_measure_recall("c", sample=2, top_k=3, ef_search=32),
     {"Vector": {"MeasureRecall": {"collection": "c", "sample": 2, "top_k": 3, "ef_search": 32}}},
     MISSING, MISSING),
    ("vector_search_multi", lambda d: d.vector_search_multi("c", [[1, 0], [0, 1]], 3),
     {"Vector": {"SearchMulti": {"collection": "c", "vectors": [[1.0, 0.0], [0.0, 1.0]], "top_k": 3}}},
     {"Json": {"fusion": "rrf", "results": []}}, {"fusion": "rrf", "results": []}),
    ("vector_search_multi every option",
     lambda d: d.vector_search_multi("c", [[1, 0]], 3, fusion="max", filter={"kind": "x"}),
     {"Vector": {"SearchMulti": {"collection": "c", "vectors": [[1.0, 0.0]], "top_k": 3, "fusion": "max",
                                 "filter": {"kind": "x"}}}}, MISSING, MISSING),
    ("vector_set_collection_config",
     lambda d: d.vector_set_collection_config("c", normalize=True, m=8, ef_construction=100, multi_tenant=False),
     {"Vector": {"SetCollectionConfig": {"collection": "c", "normalize": True, "m": 8, "ef_construction": 100,
                                         "multi_tenant": False}}},
     {"Json": {"collection": "c", "m": 8}}, {"collection": "c", "m": 8}),
    ("vector_copy_collection", lambda d: d.vector_copy_collection("c", "d"),
     {"Vector": {"CopyCollection": {"collection": "c", "to": "d"}}}, {"Json": {"copied": 2, "to": "d"}}, 2),
    ("vector_search_by_examples", lambda d: d.vector_search_by_examples("c", ["a", (0, 1, 0)], 3),
     {"Vector": {"SearchByExamples": {"collection": "c", "positive": ["a", [0.0, 1.0, 0.0]], "negative": [],
                                      "top_k": 3}}}, MISSING, MISSING),
    ("vector_search_by_examples every option",
     lambda d: d.vector_search_by_examples("c", ["a"], 3, negative=["b"], filter={"kind": "x"}, min_score=0.0,
                                           include_vectors=True, exclude_examples=False,
                                           options={"using": "title"}),
     {"Vector": {"SearchByExamples": {"collection": "c", "positive": ["a"], "negative": ["b"], "top_k": 3,
                                      "filter": {"kind": "x"}, "min_score": 0.0, "include_vectors": True,
                                      "exclude_examples": False, "using": "title"}}}, MISSING, MISSING),

    # -- graph
    ("graph_add_many",
     lambda d: d.graph_add_many("g", nodes=[{"id": "a", "labels": ["P"]}],
                                edges=[{"id": "ab", "from": "a", "to": "b", "label": "K"}]),
     {"Graph": {"AddMany": {"graph": "g", "nodes": [{"id": "a", "labels": ["P"]}],
                            "edges": [{"id": "ab", "from": "a", "to": "b", "label": "K"}]}}},
     {"Json": {"atomic": True, "edges": 1, "nodes": 1}}, {"atomic": True, "edges": 1, "nodes": 1}),
    ("graph_add_many nodes only", lambda d: d.graph_add_many("g", [{"id": "a"}]),
     {"Graph": {"AddMany": {"graph": "g", "nodes": [{"id": "a"}]}}}, MISSING, MISSING),
    ("graph_remove_many", lambda d: d.graph_remove_many("g", nodes=["a"], edges=["bc"], detach=True),
     {"Graph": {"RemoveMany": {"graph": "g", "nodes": ["a"], "edges": ["bc"], "detach": True}}},
     {"Json": {"atomic": True, "edges_removed": 4, "nodes_removed": 1}},
     {"atomic": True, "edges_removed": 4, "nodes_removed": 1}),
    ("graph_update_node",
     lambda d: d.graph_update_node("g", "a", properties={"city": "X"}, add_labels=["R"], remove_labels=["P"]),
     {"Graph": {"UpdateNode": {"graph": "g", "id": "a", "properties": {"city": "X"}, "add_labels": ["R"],
                               "remove_labels": ["P"]}}},
     {"Json": {"id": "a", "labels": ["R"], "properties": {"city": "X"}}},
     {"id": "a", "labels": ["R"], "properties": {"city": "X"}}),
    ("graph_update_node nothing", lambda d: d.graph_update_node("g", "a"),
     {"Graph": {"UpdateNode": {"graph": "g", "id": "a"}}}, MISSING, MISSING),
    ("graph_update_edge", lambda d: d.graph_update_edge("g", "ab", properties={"weight": 3}, label="Z"),
     {"Graph": {"UpdateEdge": {"graph": "g", "id": "ab", "properties": {"weight": 3}, "label": "Z"}}},
     MISSING, MISSING),
    ("graph_copy", lambda d: d.graph_copy("g", "g2"), {"Graph": {"CopyGraph": {"graph": "g", "to": "g2"}}},
     {"Json": {"copied": True, "to": "g2"}}, {"copied": True, "to": "g2"}),
    ("graph_dfs", lambda d: d.graph_dfs("g", "a").ids(), {"Graph": {"Dfs": {"graph": "g", "start": "a"}}},
     {"Json": {"nodes": [{"depth": 0, "id": "a"}], "order": "depth_first", "start": "a"}}, ["a"]),
    ("graph_dfs every option", lambda d: d.graph_dfs("g", "a", direction="both", label="K", max_depth=1, limit=2),
     {"Graph": {"Dfs": {"graph": "g", "start": "a", "direction": "both", "label": "K", "max_depth": 1,
                        "limit": 2}}}, MISSING, MISSING),
    ("graph_connected_components", lambda d: d.graph_connected_components("g"),
     {"Graph": {"ConnectedComponents": {"graph": "g"}}}, {"Json": {"count": 1}}, {"count": 1}),
    ("graph_connected_components every option",
     lambda d: d.graph_connected_components("g", kind="strong", label="K", limit=1),
     {"Graph": {"ConnectedComponents": {"graph": "g", "kind": "strong", "label": "K", "limit": 1}}},
     MISSING, MISSING),
    ("graph_detect_cycle", lambda d: d.graph_detect_cycle("g"), {"Graph": {"DetectCycle": {"graph": "g"}}},
     {"Json": {"hasCycle": False, "cycle": None}}, {"hasCycle": False, "cycle": None}),
    ("graph_detect_cycle undirected", lambda d: d.graph_detect_cycle("g", directed=False, label="L"),
     {"Graph": {"DetectCycle": {"graph": "g", "directed": False, "label": "L"}}}, MISSING, MISSING),
    ("graph_stats", lambda d: d.graph_stats("g"), {"Graph": {"GraphStats": {"graph": "g"}}},
     {"Json": {"nodes": 4}}, {"nodes": 4}),
    ("graph_subgraph", lambda d: d.graph_subgraph("g", ["a"]),
     {"Graph": {"Subgraph": {"graph": "g", "seeds": ["a"]}}}, {"Json": {"node_count": 1}}, {"node_count": 1}),
    ("graph_subgraph every option",
     lambda d: d.graph_subgraph("g", ["a", "d"], direction="outgoing", label="K", max_depth=2, limit=2),
     {"Graph": {"Subgraph": {"graph": "g", "seeds": ["a", "d"], "direction": "outgoing", "label": "K",
                             "max_depth": 2, "limit": 2}}}, MISSING, MISSING),
    ("graph_schema", lambda d: d.graph_schema("g"), {"Graph": {"GraphSchema": {"graph": "g"}}},
     {"Json": {"nodes": 4}}, {"nodes": 4}),
    ("graph_k_shortest_paths", lambda d: d.graph_k_shortest_paths("g", "a", "c"),
     {"Graph": {"KShortestPaths": {"graph": "g", "from": "a", "to": "c"}}}, {"Json": {"count": 0}}, {"count": 0}),
    ("graph_k_shortest_paths every option",
     lambda d: d.graph_k_shortest_paths("g", "a", "c", k=1, direction="both", label="K", weight_property="w"),
     {"Graph": {"KShortestPaths": {"graph": "g", "from": "a", "to": "c", "k": 1, "direction": "both",
                                   "label": "K", "weight_property": "w"}}}, MISSING, MISSING),
    ("graph_all_paths", lambda d: d.graph_all_paths("g", "a", "c"),
     {"Graph": {"AllPaths": {"graph": "g", "from": "a", "to": "c"}}}, {"Json": {"complete": True}},
     {"complete": True}),
    ("graph_all_paths every option",
     lambda d: d.graph_all_paths("g", "a", "c", direction="both", label="K", max_depth=3, limit=1),
     {"Graph": {"AllPaths": {"graph": "g", "from": "a", "to": "c", "direction": "both", "label": "K",
                             "max_depth": 3, "limit": 1}}}, MISSING, MISSING),
    ("graph_centrality", lambda d: d.graph_centrality("g", "betweenness"),
     {"Graph": {"Centrality": {"graph": "g", "measure": "betweenness"}}}, {"Json": {"nodes": 4}}, {"nodes": 4}),
    ("graph_centrality every option",
     lambda d: d.graph_centrality("g", "eigenvector", directed=False, label="K", limit=2, iterations=50,
                                  tolerance=0.0001),
     {"Graph": {"Centrality": {"graph": "g", "measure": "eigenvector", "directed": False, "label": "K",
                               "limit": 2, "iterations": 50, "tolerance": 0.0001}}}, MISSING, MISSING),
    ("graph_communities", lambda d: d.graph_communities("g", label="K", iterations=5, limit=1),
     {"Graph": {"Communities": {"graph": "g", "label": "K", "iterations": 5, "limit": 1}}},
     {"Json": {"algorithm": "louvain"}}, {"algorithm": "louvain"}),
    ("graph_triangle_count", lambda d: d.graph_triangle_count("g", label="K", limit=1),
     {"Graph": {"TriangleCount": {"graph": "g", "label": "K", "limit": 1}}},
     {"Json": {"triangles": 1}}, {"triangles": 1}),
    ("graph_node_similarity", lambda d: d.graph_node_similarity("g", "a"),
     {"Graph": {"NodeSimilarity": {"graph": "g", "node": "a"}}}, {"Json": {"count": 0}}, {"count": 0}),
    ("graph_node_similarity every option",
     lambda d: d.graph_node_similarity("g", "a", direction="outgoing", label="K", metric="overlap", limit=1),
     {"Graph": {"NodeSimilarity": {"graph": "g", "node": "a", "direction": "outgoing", "label": "K",
                                   "metric": "overlap", "limit": 1}}}, MISSING, MISSING),
    ("graph_check_consistency", lambda d: d.graph_check_consistency("g"),
     {"Graph": {"CheckConsistency": {"graph": "g"}}}, {"Json": {"consistent": True}}, {"consistent": True}),
    ("graph_create_node_index", lambda d: d.graph_create_node_index("g", "by_name", ["name"], label="P"),
     {"Graph": {"CreateNodeIndex": {"graph": "g", "name": "by_name", "properties": ["name"], "label": "P"}}},
     {"Json": {"created": True}}, None),
    ("graph_create_node_index every label", lambda d: d.graph_create_node_index("g", "by_two", ["name", "age"]),
     {"Graph": {"CreateNodeIndex": {"graph": "g", "name": "by_two", "properties": ["name", "age"]}}},
     MISSING, MISSING),
    ("graph_create_constraint", lambda d: d.graph_create_constraint("g", "uniq", "P", "name", "unique"),
     {"Graph": {"CreateConstraint": {"graph": "g", "name": "uniq", "label": "P", "property": "name",
                                     "kind": "unique"}}}, {"Json": {"created": True}}, None),
    ("graph_create_constraint on edges",
     lambda d: d.graph_create_constraint("g", "req", "Z", "weight", "required", target="edge"),
     {"Graph": {"CreateConstraint": {"graph": "g", "name": "req", "label": "Z", "property": "weight",
                                     "kind": "required", "target": "edge"}}}, MISSING, MISSING),
    ("graph_drop_schema_object", lambda d: d.graph_drop_schema_object("g", "by_two"),
     {"Graph": {"DropSchemaObject": {"graph": "g", "name": "by_two"}}}, {"Json": {"dropped": True}}, None),
    ("graph_list_schema_objects", lambda d: d.graph_list_schema_objects("g"),
     {"Graph": {"ListSchemaObjects": {"graph": "g"}}},
     {"Json": {"constraints": [], "indexes": []}}, {"constraints": [], "indexes": []}),
    ("graph_find_nodes", lambda d: d.graph_find_nodes("g", label="P", properties={"name": "B"}, limit=5),
     {"Graph": {"FindNodes": {"graph": "g", "label": "P", "properties": {"name": "B"}, "limit": 5}}},
     {"Json": {"count": 0, "nodes": [], "plan": "scan"}}, {"count": 0, "nodes": [], "plan": "scan"}),
    ("graph_find_nodes all", lambda d: d.graph_find_nodes("g"), {"Graph": {"FindNodes": {"graph": "g"}}},
     MISSING, MISSING),
    ("graph_import_csv", lambda d: d.graph_import_csv("g", nodes="id\nx1\n", edges="id,from,to,label\n"),
     {"Graph": {"ImportCsv": {"graph": "g", "nodes": "id\nx1\n", "edges": "id,from,to,label\n"}}},
     {"Json": {"atomic": True, "nodes": 1, "edges": 0}}, {"atomic": True, "nodes": 1, "edges": 0}),
    ("graph_page_rank", lambda d: d.graph_page_rank("g"), {"Graph": {"PageRank": {"graph": "g"}}},
     {"Json": {"ranks": []}}, {"ranks": []}),
    ("graph_page_rank every option",
     lambda d: d.graph_page_rank("g", damping=0.5, iterations=10, tolerance=0.001, label="K", limit=2),
     {"Graph": {"PageRank": {"graph": "g", "damping": 0.5, "iterations": 10, "tolerance": 0.001, "label": "K",
                             "limit": 2}}}, MISSING, MISSING),
    ("graph_execute", lambda d: d.graph_execute("g", "CREATE (n:Q)"),
     {"Graph": {"Execute": {"graph": "g", "cypher": "CREATE (n:Q)"}}},
     {"Json": {"nodesCreated": 1, "statements": 1}}, {"nodesCreated": 1, "statements": 1}),
]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_request_and_result(session: Session, case: tuple[Any, ...]) -> None:
    _name, call, op, reply, expected = case
    session.reply = {"Json": {}} if reply is MISSING else reply
    try:
        result = call(session.db)
    except KeyError:
        # An empty answer is enough to see what was sent; only a real one is decoded.
        assert reply is MISSING
        result = MISSING
    sent = session.sent[-1]
    assert sent["op"] == op
    assert sent["database"] == ("scratch" if op == {"Cache": "FlushDatabase"} else "main")
    assert "options" not in sent, "no options are sent outside a transaction"
    if reply is not MISSING:
        assert result == expected


def variant(body: dict[str, Any]) -> str:
    v = next(iter(body["op"].values()))
    return v if isinstance(v, str) else next(iter(v))


def ok(json: Any) -> dict[str, Any]:
    return {"status": "ok", "data": {"Json": json}, "diagnostics": {}}


def refusal(message: str, **diagnostics: Any) -> dict[str, Any]:
    return {"status": "error", "data": {"Message": message}, "diagnostics": diagnostics}


def test_document_transaction_names_itself_until_it_commits(fresh: Session) -> None:
    fresh.answer = lambda body: {
        "BeginTransaction": ok({"serializable": True, "txn": "dtx-1-7"}),
        "CommitTransaction": ok({"committed": True, "writes": 1}),
    }.get(variant(body), ok({"ids": ["x"], "deleted": 0}))
    db = fresh.db
    assert db.doc_begin_transaction(serializable=True) == "dtx-1-7"
    assert db.txn == "dtx-1-7"
    db.doc_insert_many("c", [{"n": 1}])
    assert db.doc_commit_transaction() == {"committed": True, "writes": 1}
    assert db.txn is None
    db.doc_delete_many("c", "All")
    begin, insert, commit, later = fresh.sent
    assert begin["op"] == {"Document": {"BeginTransaction": {"serializable": True}}}
    assert "options" not in begin
    assert insert["options"] == {"txn": "dtx-1-7"}
    assert commit["op"] == {"Document": "CommitTransaction"} and commit["options"] == {"txn": "dtx-1-7"}
    assert "options" not in later, "the transaction ended with its commit"


def test_rollback_ends_the_transaction_and_keeps_the_timeout_option(fresh: Session) -> None:
    fresh.answer = lambda body: ok({"txn": "t1"} if variant(body) == "BeginTransaction" else {"rolled_back": True})
    db = fresh.db
    db.doc_begin_transaction()
    db.request_timeout_ms = 500
    db.doc_rollback_transaction()
    assert db.txn is None
    begin, rollback = fresh.sent
    assert begin["op"] == {"Document": {"BeginTransaction": {"serializable": False}}}
    assert rollback["op"] == {"Document": "RollbackTransaction"}
    assert rollback["options"] == {"timeout_ms": 500, "txn": "t1"}


def test_a_refused_commit_leaves_the_transaction_open_to_roll_back(fresh: Session) -> None:
    fresh.answer = lambda body: {
        "BeginTransaction": ok({"txn": "t1"}),
        "CommitTransaction": refusal("storage error: write-write conflict", error_code="internal"),
    }.get(variant(body), ok({"rolled_back": True}))
    db = fresh.db
    db.doc_begin_transaction()
    with pytest.raises(TriCoreError, match="write-write conflict"):
        db.doc_commit_transaction()
    assert db.txn == "t1", "the server still holds it open"
    db.doc_rollback_transaction()
    assert db.txn is None
    assert fresh.sent[2]["options"] == {"txn": "t1"}


def test_a_second_begin_is_refused_before_anything_is_sent(fresh: Session) -> None:
    fresh.answer = lambda body: ok({"txn": "t1"})
    db = fresh.db
    db.doc_begin_transaction()
    for begin in (db.doc_begin_transaction, lambda: db.graph_begin_transaction("g")):
        with pytest.raises(TriCoreError, match="`t1` is already open") as ei:
            begin()
        assert ei.value.not_sent
    assert len(fresh.sent) == 1 and db.txn == "t1"


def test_graph_transaction_queues_and_ends_by_id(fresh: Session) -> None:
    fresh.answer = lambda body: {
        "BeginTransaction": ok({"transaction": "gtx-1-15"}),
        "Execute": ok({"queued": 1, "transaction": "gtx-1-15"}),
        "CommitTransaction": ok({"committed": 1, "statements": 1, "graph": "g"}),
    }.get(variant(body), ok({"rolled_back": 1}))
    db = fresh.db
    assert db.graph_begin_transaction("g") == "gtx-1-15"
    assert db.graph_execute("g", "CREATE (n:T)") == {"queued": 1, "transaction": "gtx-1-15"}
    assert db.graph_commit_transaction("g")["committed"] == 1
    assert db.txn is None
    db.graph_begin_transaction("g")
    assert db.graph_rollback_transaction("g") == 1
    assert db.txn is None
    begin, execute, commit, _begin2, rollback = fresh.sent
    assert begin["op"] == {"Graph": {"BeginTransaction": {"graph": "g"}}}
    assert execute["options"] == {"txn": "gtx-1-15"}
    assert commit["op"] == {"Graph": {"CommitTransaction": {"graph": "g"}}}
    assert commit["options"] == {"txn": "gtx-1-15"}
    assert rollback["op"] == {"Graph": {"RollbackTransaction": {"graph": "g"}}}
    assert rollback["options"] == {"txn": "gtx-1-15"}


def test_a_request_inside_a_transaction_does_not_follow_the_leader(fresh: Session) -> None:
    fresh.answer = lambda body: refusal("not the raft leader", error_code="not_leader", leader_hint="127.0.0.1:1")
    fresh.db.txn = "t1"
    with pytest.raises(TriCoreError) as ei:
        fresh.db.doc_insert_many("c", [{"n": 1}])
    assert ei.value.code == "not_leader"
    assert len(fresh.sent) == 1, "the transaction lives on the node that opened it"


def test_arguments_are_refused_by_name_before_anything_is_sent(fresh: Session) -> None:
    db = fresh.db
    with pytest.raises(TriCoreError, match="entries must be a non-empty sequence"):
        db.cache_mset("n", [])
    with pytest.raises(TriCoreError, match="str key"):
        db.cache_mset("n", [(1, b"v")])  # type: ignore[list-item]
    with pytest.raises(TriCoreError, match="not NaN"):
        db.cache_zadd("n", "z", [(b"a", float("nan"))])
    with pytest.raises(TriCoreError, match="min must be a number"):
        db.cache_zrangebyscore("n", "z", float("nan"), 1)
    assert fresh.sent == []
