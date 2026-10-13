"""The operations added for server 0.1.0-rc.3, against a real server.

Every name this file creates starts with ``py_rc3`` and it removes what it
created, so it can share a server (``TRICORE_TEST_HOST``) with other suites.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any, Callable

import pytest
from conftest import SECRET, USER

from tricoredb import Bulk, Expiry, Filter, FreshRead, TriCore, TriCoreError

pytestmark = pytest.mark.live

NS = "py_rc3"
# FlushDatabase and PurgeExpired reach a whole database, so they get their own.
SCRATCH_DB = "py_rc3_scratch"


def refused(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> str:
    with pytest.raises(TriCoreError) as ei:
        fn(*args, **kwargs)
    return str(ei.value)


def quietly(fn: Callable[..., Any], *args: Any) -> None:
    try:
        fn(*args)
    except TriCoreError:
        pass


@pytest.fixture
def ns(db: TriCore) -> Iterator[str]:
    db.cache_clear_namespace(NS)
    yield NS
    db.cache_clear_namespace(NS)


def test_cache_multi_conditional_and_atomic_ops(db: TriCore, ns: str) -> None:
    assert db.cache_mset(ns, [("a", b"A"), ("b", b"\x00\xff")]) == 2
    assert db.cache_mget(ns, ["a", "absent", "b", "a"]) == [b"A", None, b"\x00\xff", b"A"]
    assert "appears more than once" in refused(db.cache_mset, ns, [("a", b"1"), ("a", b"2")])
    assert db.cache_get(ns, "a") == b"A", "a refused batch wrote nothing"

    assert db.cache_set_if(ns, "a", b"no", "IfAbsent") is False
    assert db.cache_set_if(ns, "absent", b"no", "IfPresent") is False
    assert db.cache_exists(ns, "absent") is False
    assert db.cache_set_if(ns, "a", b"A2", "IfPresent", Expiry.set(60000)) is True
    assert (db.cache_ttl(ns, "a") or 0) > 0
    assert db.cache_set_if(ns, "a", b"A3", "Always", Expiry.keep()) is True
    assert (db.cache_ttl(ns, "a") or 0) > 0, "Keep left the deadline in place"
    assert db.cache_set_if(ns, "a", b"A4", "Always") is True
    assert db.cache_ttl(ns, "a") is None, "the default clears the deadline"

    assert db.cache_append(ns, "log", b"ab") == 2
    assert db.cache_append(ns, "log", b"cd") == 4
    assert db.cache_get_set(ns, "log", b"new") == b"abcd"
    assert db.cache_get_ex(ns, "log", Expiry.set(60000)) == b"new"
    assert (db.cache_ttl(ns, "log") or 0) > 0
    assert db.cache_get_ex(ns, "log", Expiry.clear()) == b"new"
    assert db.cache_ttl(ns, "log") is None
    assert db.cache_get_del(ns, "log") == b"new"
    assert db.cache_get_del(ns, "log") is None

    assert db.cache_compare_and_swap(ns, "cas", None, b"v1") == {
        "swapped": True, "current": None, "current_is_binary": False}
    assert db.cache_compare_and_swap(ns, "cas", b"wrong", b"v2") == {
        "swapped": False, "current": b"v1", "current_is_binary": False}
    assert db.cache_get(ns, "cas") == b"v1"
    assert db.cache_compare_and_swap(ns, "b", b"wrong", b"x")["current_is_binary"] is True
    assert db.cache_compare_and_swap(ns, "cas", b"v1", None)["swapped"] is True
    assert db.cache_exists(ns, "cas") is False, "a None value deletes"

    far = int(time.time() * 1000) + 3_600_000
    assert db.cache_expire_at(ns, "a", far) == {"updated": True, "deleted": False}
    assert (db.cache_ttl(ns, "a") or 0) > 3_000_000
    assert db.cache_expire_at(ns, "absent", far) == {"updated": False, "deleted": False}
    assert db.cache_expire_at(ns, "a", 1000) == {"updated": True, "deleted": True}
    assert db.cache_exists(ns, "a") is False


def test_cache_freshness_negative_caching_and_warming(db: TriCore, ns: str) -> None:
    written = db.cache_set_fresh(ns, "f", b"body", 60000)
    assert written["set"] is True and written["freshUntilMs"] > time.time() * 1000
    assert db.cache_get_fresh(ns, "f", "me", 1000) == FreshRead("fresh", b"body")
    db.cache_set_fresh(ns, "bin", b"\xff\xfe\x00", 60000)
    assert db.cache_get_fresh(ns, "bin", "me", 1000).value == b"\xff\xfe\x00"

    db.cache_set_fresh(ns, "old", b"stale-body", 0, 60000)
    assert db.cache_get_fresh(ns, "old", "me", 5000) == FreshRead("stale", b"stale-body", refresh=True)
    assert db.cache_get_fresh(ns, "old", "you", 5000).refresh is False, "one refresher at a time"

    assert db.cache_get_fresh(ns, "nothing", "me", 5000) == FreshRead("miss", None, lease=True)
    waiting = db.cache_get_fresh(ns, "nothing", "you", 5000)
    assert waiting.lease is False and (waiting.retry_after_ms or 0) > 0

    db.cache_set_missing(ns, "gone", 60000)
    assert db.cache_get_fresh(ns, "gone", "me", 1000).state == "missing"

    assert db.cache_warm(ns, [("f", b"other"), ("warm", b"w")]) == {"written": 1, "alreadyCached": 1}
    assert db.cache_get(ns, "warm") == b"w"
    assert db.cache_get_fresh(ns, "f", "me", 1000).value == b"body", "a live value is left alone"


def test_cache_sorted_sets(db: TriCore, ns: str) -> None:
    assert db.cache_zadd(ns, "z", [(b"a", 1.5), (b"b", 2), (b"c", 3)]) == {"added": 3, "updated": 0}
    assert db.cache_zadd(ns, "z", [(b"a", 9), (b"d", 4)]) == {"added": 1, "updated": 1}
    assert db.cache_zcard(ns, "z") == 4
    assert db.cache_zscore(ns, "z", b"a") == 9.0
    assert db.cache_zscore(ns, "z", b"nobody") is None
    assert db.cache_zrank(ns, "z", b"a") == 3
    assert db.cache_zrank(ns, "z", b"a", rev=True) == 0
    assert db.cache_zrank(ns, "z", b"nobody") is None
    assert db.cache_zrange(ns, "z", 0, -1) == [b"b", b"c", b"d", b"a"]
    assert db.cache_zrange_with_scores(ns, "z", 0, 1, rev=True) == [(b"a", 9.0), (b"d", 4.0)]
    assert db.cache_zrangebyscore(ns, "z", (2, True), 4) == [b"c", b"d"]
    assert db.cache_zrangebyscore(ns, "z", float("-inf"), float("inf"), rev=True, limit=(1, 2)) == [b"d", b"c"]
    assert db.cache_zrangebyscore_with_scores(ns, "z", 2, 2) == [(b"b", 2.0)]
    assert db.cache_zincrby(ns, "z", b"b", 0.25) == 2.25
    assert db.cache_zrem(ns, "z", [b"a", b"nobody"]) == 1
    assert db.cache_zcard(ns, "z") == 3


def test_cache_locks_hand_out_a_fencing_token_that_only_rises(db: TriCore, ns: str) -> None:
    mine = db.cache_lock_acquire(ns, "lock", "me", 30000)
    assert mine and mine.holder == "me" and (mine.token or 0) >= 1
    theirs = db.cache_lock_acquire(ns, "lock", "you", 30000)
    assert (theirs.acquired, theirs.token, theirs.holder) == (False, None, "me")
    assert db.cache_lock_acquire(ns, "lock", "me", 30000).token == mine.token, "a retried acquire keeps its token"
    renewed = db.cache_lock_renew(ns, "lock", "me", 30000)
    assert (renewed["renewed"], renewed["token"]) == (True, mine.token)
    assert db.cache_lock_renew(ns, "lock", "you", 30000) == {"renewed": False, "token": None, "expiresAtMs": None}
    assert db.cache_lock_release(ns, "lock", "you") is False
    assert db.cache_lock_release(ns, "lock", "me") is True
    later = db.cache_lock_acquire(ns, "lock", "you", 30000)
    assert later.acquired and (later.token or 0) > (mine.token or 0)
    db.cache_lock_release(ns, "lock", "you")


def test_cache_bitmaps_and_hyperloglog(db: TriCore, ns: str) -> None:
    assert db.cache_set_bit(ns, "bm", 7, True) == 0
    assert db.cache_set_bit(ns, "bm", 7, True) == 1
    assert db.cache_set_bit(ns, "bm", 9, True) == 0
    assert (db.cache_get_bit(ns, "bm", 7), db.cache_get_bit(ns, "bm", 8)) == (1, 0)
    assert db.cache_get(ns, "bm") == b"\x01\x40"
    assert db.cache_bit_count(ns, "bm") == 2
    assert db.cache_bit_count(ns, "bm", (1, 1)) == 1
    assert db.cache_bit_pos(ns, "bm", True) == 7
    assert db.cache_bit_pos(ns, "bm", True, (1, 1)) == 9
    db.cache_set_bit(ns, "bm2", 0, True)
    assert db.cache_bit_op(ns, "Or", "bm3", ["bm", "bm2"]) == 2
    assert db.cache_get(ns, "bm3") == b"\x81\x40"
    assert db.cache_bit_op(ns, "And", "bm4", ["bm", "bm2"]) == 2
    assert db.cache_bit_count(ns, "bm4") == 0

    assert db.cache_pfadd(ns, "h1", [b"a", b"b", b"c"]) is True
    assert db.cache_pfadd(ns, "h1", [b"a"]) is False
    db.cache_pfadd(ns, "h2", [b"c", b"d"])
    assert db.cache_pfcount(ns, ["h1"]) == 3
    assert db.cache_pfcount(ns, ["h1", "h2"]) == 4
    db.cache_pfmerge(ns, "h3", ["h1", "h2"])
    assert db.cache_pfcount(ns, ["h3"]) == 4


def test_cache_lists_sets_and_hashes(db: TriCore, ns: str) -> None:
    db.cache_rpush(ns, "l1", [b"1", b"2", b"3", b"4"])
    assert db.cache_lmove(ns, "l1", "l2", "Left", "Right") == b"1"
    assert db.cache_lmove(ns, "l1", "l2", "Right", "Left") == b"4"
    assert db.cache_lrange(ns, "l2", 0, -1) == [b"4", b"1"]
    assert db.cache_lmove(ns, "empty", "l2", "Left", "Right") is None
    assert db.cache_ltrim(ns, "l2", 0, 0) == {"length": 1, "removed": 1}
    assert db.cache_lrange(ns, "l2", 0, -1) == [b"4"]

    assert db.cache_blpop(ns, ["empty", "l1"], 100) == ("l1", b"2")
    assert db.cache_brpop(ns, ["l1"], 100) == ("l1", b"3")
    started = time.monotonic()
    assert db.cache_blpop(ns, ["empty"], 150) is None
    assert time.monotonic() - started >= 0.1, "it waited for the timeout"

    db.cache_sadd(ns, "s1", [b"a", b"b", b"c"])
    db.cache_sadd(ns, "s2", [b"b", b"c", b"d"])
    assert db.cache_sunion(ns, ["s1", "s2"]) == [b"a", b"b", b"c", b"d"]
    assert db.cache_sinter(ns, ["s1", "s2"]) == [b"b", b"c"]
    assert db.cache_sdiff(ns, ["s1", "s2"]) == [b"a"]
    assert db.cache_sinter(ns, ["s1", "absent"]) == []
    one = db.cache_srandmember(ns, "s1")
    assert len(one) == 1 and one[0] in (b"a", b"b", b"c")
    assert len(db.cache_srandmember(ns, "s1", 10)) == 3
    assert len(db.cache_srandmember(ns, "s1", -7)) == 7

    assert db.cache_hincrby(ns, "h", b"n", 5) == 5
    assert db.cache_hincrby(ns, "h", b"n", -2) == 3
    assert db.cache_hget(ns, "h", b"n") == b"3"


def test_cache_pipeline_transaction_and_scripts(db: TriCore, ns: str) -> None:
    piped = db.cache_pipeline([
        {"Set": {"namespace": ns, "key": "p", "value": [49], "ttl_ms": None}},
        {"Get": {"namespace": ns, "key": "p"}},
        {"LPush": {"namespace": ns, "key": "p", "values": [[1]]}},
        {"Incr": {"namespace": ns, "key": "pc", "by": 2}},
        "Ping",
    ])
    assert len(piped) == 5
    assert piped[1] == {"ok": {"CacheValue": [49]}}
    assert "holds a string" in piped[2]["error"]
    assert piped[3] == {"ok": {"Json": {"value": 2}}}, "a failed operation does not stop the rest"

    assert db.cache_transaction([
        {"Incr": {"namespace": ns, "key": "pc", "by": 3}},
        {"Get": {"namespace": ns, "key": "p"}},
    ]) == [{"ok": {"Json": {"value": 5}}}, {"ok": {"CacheValue": [49]}}]

    assert db.cache_script_load("py_rc3_script", [
        {"Set": {"namespace": ns, "key": "$1", "value": [1], "ttl_ms": None}},
        {"Incr": {"namespace": ns, "key": "$2", "by": 1}},
    ]) == {"loaded": "py_rc3_script", "ops": 2}
    run = db.cache_script_run("py_rc3_script", ["sk", "sc"])
    assert run["results"] == [{"ok": {"Json": {"set": True}}}, {"ok": {"Json": {"value": 1}}}]
    assert run["ops"][0]["Set"]["key"] == "sk"
    assert db.cache_exists(ns, "sk") is True
    assert "uses $1 but was given 0" in refused(db.cache_script_run, "py_rc3_script")
    assert "no cache script" in refused(db.cache_script_run, "py_rc3_no_such_script")


def test_cache_publish_and_poll(db: TriCore) -> None:
    first = db.cache_publish("py_rc3_chan", "hello")
    second = db.cache_publish("py_rc3_chan", "again")
    assert second > first
    polled = db.cache_poll(["py_rc3_chan"], after=first - 1)
    assert [(m["id"], m["channel"], m["message"]) for m in polled["messages"]] == [
        (first, "py_rc3_chan", "hello"), (second, "py_rc3_chan", "again")]
    assert polled["next"] == second
    page = db.cache_poll(["py_rc3_ch*"], after=first - 1, limit=1)
    assert [m["message"] for m in page["messages"]] == ["hello"]
    assert db.cache_poll(["py_rc3_chan"], after=second)["messages"] == []


def test_cache_limits_stats_purge_and_flush(db: TriCore) -> None:
    limited = "py_rc3_limited"
    assert db.cache_set_namespace_limit(limited, max_keys=1, max_bytes=1000) == {
        "namespace": limited, "max_keys": 1, "max_bytes": 1000, "keys": 0, "bytes": 0}
    db.cache_set(limited, "one", b"x")
    refused(db.cache_set, limited, "two", b"y")
    held = db.cache_get_namespace_limit(limited)
    assert (held["max_keys"], held["keys"], held["bytes"]) == (1, 1, 1)
    lifted = db.cache_set_namespace_limit(limited)
    assert (lifted["max_keys"], lifted["max_bytes"]) == (None, None)
    db.cache_set(limited, "two", b"y")
    assert db.cache_clear_namespace(limited) == 2

    stats = db.cache_stats()
    assert isinstance(stats["hits"], int) and isinstance(stats["misses"], int)
    assert isinstance(stats["eviction"]["policy"], str)

    db.cache_set(NS, "brief", b"x", 1, SCRATCH_DB)
    db.cache_set(NS, "kept", b"x", None, SCRATCH_DB)
    time.sleep(0.05)
    assert db.cache_purge_expired(SCRATCH_DB) == 1
    assert db.cache_flush_database(SCRATCH_DB) == 1
    assert db.cache_flush_database(SCRATCH_DB) == 0


def test_cache_hot_keys_answer_or_are_refused_by_name(db: TriCore) -> None:
    # Whether `[cache] hot_keys` is set is the server's configuration.
    try:
        out = db.cache_hot_keys(3)
    except TriCoreError as e:
        assert "hot_keys: tracking is off" in str(e)
    else:
        assert out is not None


C = "py_rc3_people"


@pytest.fixture
def people(db: TriCore) -> Iterator[str]:
    for name in (C, f"{C}_renamed"):
        quietly(db.doc_drop_collection, name)
    db.doc_create_collection(C)
    yield C
    db.txn = None
    for name in (C, f"{C}_renamed"):
        quietly(db.doc_drop_collection, name)


def test_document_batches_options_and_bulk_write(db: TriCore, people: str) -> None:
    ids = db.doc_insert_many(people, [{"_id": "a", "n": 1, "city": "Pune"}, {"n": 2, "city": "Oslo"},
                                      {"_id": "c", "n": 3, "city": "Oslo"}])
    assert len(ids) == 3 and (ids[0], ids[2]) == ("a", "c")
    assert "duplicate document id" in refused(db.doc_insert_many, people, [{"_id": "z"}, {"_id": "a"}])
    assert db.doc_get(people, "z") is None, "the batch is atomic"

    assert db.doc_replace(people, "a", {"n": 10}) == {"replaced": True, "inserted": False, "id": "a"}
    assert db.doc_get(people, "a") == {"_id": "a", "n": 10}, "the city is gone"
    assert db.doc_replace(people, "a", {"n": 11}, return_="Before")["document"] == {"_id": "a", "n": 10}
    assert db.doc_replace(people, "new", {"n": 12}, upsert=True, return_="After") == {
        "replaced": True, "inserted": True, "id": "new", "document": {"_id": "new", "n": 12}}
    assert "no such document" in refused(db.doc_replace, people, "ghost", {"n": 1})

    scan = db.doc_explain(people, Filter.eq("city", "Oslo"))
    assert (scan["plan"], scan["index_used"], scan["rows_returned"]) == ("FindScan", False, 2)
    db.doc_create_index(people, "by_city", "city")
    indexed = db.doc_explain(people, Filter.eq("city", "Oslo"), limit=1, sort=[{"field": "n", "descending": True}])
    assert (indexed["plan"], indexed["index"], indexed["rows_returned"]) == ("FindByIndex", "by_city", 1)
    assert db.doc_rebuild_index(people, "by_city") == {"rebuilt": "by_city", "documents": 4, "entries": 2}
    assert db.doc_purge_expired(people) == {"purged": 0, "more": False}
    assert db.doc_delete_many(people, Filter.eq("city", "Oslo")) == 2
    assert sorted(d["_id"] for d in db.doc_find(people)) == ["a", "new"]

    assert db.doc_get_collection_options(people) == {"versioned": False}
    options = {"schema": {"required": ["n"], "fields": {"n": {"type": "integer", "minimum": 0}},
                          "additional_fields": True},
               "defaults": {"status": "new"}, "versioned": True}
    assert db.doc_set_collection_options(people, options)["updated"] is True
    assert db.doc_get_collection_options(people) == options
    assert "`n` is required" in refused(db.doc_insert, people, {"city": "x"}, "bad")
    db.doc_insert(people, {"n": 5}, id="v1")
    assert db.doc_get(people, "v1") == {"_id": "v1", "_version": 1, "n": 5, "status": "new"}
    swapped = db.doc_replace(people, "v1", {"n": 6}, expected_version=1, return_="After")
    assert swapped["document"]["_version"] == 2
    assert "version conflict" in refused(db.doc_replace, people, "v1", {"n": 7}, expected_version=1)

    out = db.doc_bulk_write(people, [
        Bulk.insert({"n": 1}, id="b1"),
        Bulk.insert({"n": 2}),
        Bulk.update_one("b1", set={"x": 1}, inc={"n": 4}),
        Bulk.update_one("b2", set={"n": 9}, upsert=True),
        Bulk.replace("v1", {"n": 8}, expected_version=2),
        Bulk.delete("new"),
    ])
    assert [out[k] for k in ("inserted", "updated", "replaced", "deleted", "upserted")] == [2, 1, 1, 1, 1]
    assert out["inserted_ids"][0] == "b1"
    b1 = db.doc_get(people, "b1")
    assert b1 is not None and (b1["n"], b1["x"]) == (5, 1), "a later item saw the earlier insert"
    assert db.doc_get(people, "new") is None
    message = refused(db.doc_bulk_write, people, [Bulk.insert({"n": 1}, id="bx"), Bulk.insert({"n": 1}, id="b1")])
    assert "bulk operation 1: duplicate document id" in message
    assert db.doc_get(people, "bx") is None, "nothing was written"

    moved = db.doc_rename_collection(people, f"{people}_renamed")
    assert (moved["renamed"], moved["from"], moved["to"], moved["indexes"]) == (True, people, f"{people}_renamed", 1)
    assert people not in db.doc_list_collections()
    assert db.doc_get(f"{people}_renamed", "b1") is not None


def test_document_transactions_isolate_commit_and_roll_back(db: TriCore, server: Any, people: str) -> None:
    other = TriCore.connect(server.host, server.port, user=USER, secret=SECRET)
    try:
        txn = db.doc_begin_transaction()
        assert db.txn == txn
        db.doc_insert(people, {"n": 1}, id="tx1")
        assert db.doc_get(people, "tx1") == {"_id": "tx1", "n": 1}, "the transaction sees its own write"
        assert other.doc_get(people, "tx1") is None, "nobody else does"
        assert db.doc_commit_transaction() == {"committed": True, "writes": 1}
        assert db.txn is None
        assert other.doc_get(people, "tx1") == {"_id": "tx1", "n": 1}

        db.doc_begin_transaction(serializable=True)
        db.doc_insert(people, {"n": 2}, id="tx2")
        db.doc_rollback_transaction()
        assert db.txn is None and db.doc_get(people, "tx2") is None

        # Two transactions change one document: the second commit is refused,
        # and stays open until it is rolled back.
        db.doc_begin_transaction()
        other.doc_begin_transaction()
        db.doc_update(people, "tx1", {"n": 10})
        other.doc_update(people, "tx1", {"n": 20})
        db.doc_commit_transaction()
        assert "conflict" in refused(other.doc_commit_transaction)
        assert other.txn is not None
        other.doc_rollback_transaction()
        assert db.doc_get(people, "tx1") == {"_id": "tx1", "n": 10}
        assert "options.txn" in refused(db.doc_commit_transaction)
    finally:
        other.txn = None
        other.close()


V = "py_rc3_vec"


@pytest.fixture
def vectors(db: TriCore) -> Iterator[str]:
    def drop() -> None:
        for name in (V, f"{V}_copy", f"{V}_moved", f"{V}_named"):
            quietly(db.vector_drop_collection, name)
        quietly(db.vector_set_alias, "py_rc3_alias")

    drop()
    db.vector_create_collection(V, 3)
    db.vector_upsert_many(V, [
        {"id": "a", "vector": [1, 0, 0], "metadata": {"kind": "x", "n": 1}},
        {"id": "b", "vector": [0, 1, 0], "metadata": {"kind": "y"}},
        {"id": "c", "vector": (0.9, 0.1, 0), "metadata": {"kind": "x"}},
    ])
    yield V
    drop()


def test_vector_batches_filters_and_count(db: TriCore, vectors: str) -> None:
    assert "more than once" in refused(db.vector_upsert_many, vectors,
                                       [{"id": "q", "vector": [1, 0, 0]}, {"id": "q", "vector": [0, 1, 0]}])
    assert db.vector_get(vectors, "q") is None
    assert db.vector_count(vectors) == 3
    assert db.vector_count(vectors, {"kind": "x"}) == 2
    assert db.vector_update_by_filter(vectors, {"kind": "y"}, {"flag": True}) == 1
    assert db.vector_get(vectors, "b")["metadata"] == {"flag": True, "kind": "y"}  # type: ignore[index]
    assert "non-empty `filter` is required" in refused(db.vector_delete_by_filter, vectors, {})
    assert db.vector_delete_by_filter(vectors, {"kind": "y"}) == 1
    assert db.vector_delete_many(vectors, ["c", "nobody"]) == 1
    assert db.vector_count(vectors) == 1


def test_vector_batch_multi_and_by_example_search(db: TriCore, vectors: str) -> None:
    batch = db.vector_search_batch(vectors, [[1, 0, 0], [0, 1, 0]], 2)
    assert [[h["id"] for h in hits] for hits in batch] == [["a", "c"], ["b", "c"]]
    shaped = db.vector_search_batch(vectors, [[1, 0, 0]], 5, filter={"kind": "x"}, min_score=0.5,
                                    include_vectors=True,
                                    options={"include_metadata": False, "exact": True, "explain": True})
    assert [h["id"] for h in shaped[0]] == ["a", "c"]
    assert shaped[0][0]["vector"] == [1.0, 0.0, 0.0] and "metadata" not in shaped[0][0]
    assert isinstance(shaped[0][0]["reason"], str)
    assert [h["id"] for h in db.vector_search_batch(vectors, [[1, 0, 0]], 1, options={"offset": 1})[0]] == ["c"]

    fused = db.vector_search_multi(vectors, [[1, 0, 0], [0, 1, 0]], 3)
    assert (fused["fusion"], fused["queries"]) == ("rrf", 2)
    assert sorted(r["id"] for r in fused["results"]) == ["a", "b", "c"]
    best = db.vector_search_multi(vectors, [[1, 0, 0], [0, 1, 0]], 1, fusion="max", filter={"kind": "y"})
    assert (best["fusion"], [r["id"] for r in best["results"]]) == ("max", ["b"])

    like = db.vector_search_by_examples(vectors, ["a"], 2)
    assert like.ids() == ["c", "b"], "the example itself is left out"
    assert like.index
    assert db.vector_search_by_examples(vectors, ["a"], 1, exclude_examples=False).ids() == ["a"]
    assert db.vector_search_by_examples(vectors, [[0, 1, 0]], 1, negative=["a"]).ids() == ["b"]

    embedded = db.vector_embed(["hello world", "bye"], 4)
    assert (embedded["dimension"], len(embedded["vectors"]), len(embedded["vectors"][0])) == (4, 2, 4)
    assert db.vector_embed(["hello world"], 4)["vectors"][0] == embedded["vectors"][0], "deterministic"
    assert db.vector_upsert_text(vectors, [{"id": "t1", "text": "red apple", "metadata": {"kind": "t"}},
                                           {"id": "t2", "text": "green pear"}]) == 2
    t1 = db.vector_get(vectors, "t1")
    assert t1 is not None and (t1["metadata"]["text"], t1["metadata"]["kind"], len(t1["vector"])) == (
        "red apple", "t", 3)


def test_vector_partitions_aliases_index_and_configuration(db: TriCore, vectors: str) -> None:
    db.vector_upsert(vectors, "p1", [0, 0, 1], {"_namespace": "ns1"})
    assert db.vector_list_partitions(vectors) == {
        "field": "_namespace", "partitions": [{"count": 1, "name": "ns1"}], "unpartitioned": 3}
    assert db.vector_list_partitions(vectors, "_tenant")["partitions"] == []
    assert db.vector_search(vectors, [0, 0, 1], 5, options={"namespace": "ns1"}).ids() == ["p1"]

    db.vector_set_alias("py_rc3_alias", vectors)
    assert [a for a in db.vector_list_aliases() if a["alias"] == "py_rc3_alias"] == [
        {"alias": "py_rc3_alias", "collection": vectors}]
    assert db.vector_count("py_rc3_alias") == 4
    db.vector_set_alias("py_rc3_alias")
    assert [a for a in db.vector_list_aliases() if a["alias"] == "py_rc3_alias"] == []

    rebuilt = db.vector_rebuild_index(vectors)
    assert (rebuilt["rebuilt"], rebuilt["persisted"], rebuilt["vectors"]) == (True, True, 4)
    stats = db.vector_index_stats(vectors)
    assert stats["collection"] == vectors and isinstance(stats["index"], str)
    recall = db.vector_measure_recall(vectors, sample=2, top_k=2)
    assert (recall["collection"], recall["recall"]) == (vectors, 1.0)

    config = db.vector_set_collection_config(vectors, m=8, ef_construction=100)
    assert (config["m"], config["ef_construction"], config["normalize"]) == (8, 100, False)
    assert "only change on an empty collection" in refused(db.vector_set_collection_config, vectors, normalize=True)

    assert db.vector_copy_collection(vectors, f"{vectors}_copy") == 4
    assert "already exists" in refused(db.vector_copy_collection, vectors, f"{vectors}_copy")
    moved = db.vector_rename_collection(f"{vectors}_copy", f"{vectors}_moved")
    assert (moved["renamed"], moved["from"], moved["to"], moved["moved"]) == (
        True, f"{vectors}_copy", f"{vectors}_moved", 4)
    assert db.vector_count(f"{vectors}_moved") == 4


def test_vector_named_vectors_are_searched_with_using(db: TriCore, vectors: str) -> None:
    named = f"{vectors}_named"
    db.vector_create_collection(named, 3)
    db.vector_add_named_vector(named, "title", 2, "dot")
    assert db.vector_upsert_named(named, "n1", {"default": [1, 0, 0], "title": [1, 2]}, {"kind": "named"}) == "n1"
    assert db.vector_upsert_named(named, "n2", {"default": [0, 1, 0], "title": [2, 1]}) == "n2"
    assert db.vector_set_collection_config(named, multi_tenant=False)["named"] == [
        {"dimension": 2, "metric": "dot", "name": "title"}]
    by_title = db.vector_search(named, [1, 2], 2, options={"using": "title"})
    assert [(m.id, m.score) for m in by_title] == [("n1", 5.0), ("n2", 4.0)]
    assert db.vector_search(named, [1, 0, 0], 1).ids() == ["n1"]


G = "py_rc3_graph"


@pytest.fixture
def graph(db: TriCore) -> Iterator[str]:
    for name in (G, f"{G}_copy"):
        quietly(db.graph_drop, name)
    db.graph_create(G)
    assert db.graph_add_many(G, nodes=[
        {"id": "a", "labels": ["P"], "properties": {"name": "A"}},
        {"id": "b", "labels": ["P"], "properties": {"name": "B"}},
        {"id": "c"}, {"id": "d"}, {"id": "tmp"},
    ], edges=[
        {"id": "ab", "from": "a", "to": "b", "label": "K", "properties": {"weight": 2}},
        {"id": "bc", "from": "b", "to": "c", "label": "K"},
        {"id": "ca", "from": "c", "to": "a", "label": "K"},
        {"id": "ac", "from": "a", "to": "c", "label": "L"},
        {"id": "at", "from": "a", "to": "tmp", "label": "K"},
    ]) == {"atomic": True, "nodes": 5, "edges": 5}
    assert db.graph_remove_many(G, nodes=["tmp", "nobody"], detach=True) == {
        "atomic": True, "nodes_removed": 1, "edges_removed": 1}
    yield G
    db.txn = None
    for name in (G, f"{G}_copy"):
        quietly(db.graph_drop, name)


def test_graph_bulk_writes_and_updates(db: TriCore, graph: str) -> None:
    assert db.graph_get_edge(graph, "at") is None
    message = refused(db.graph_add_many, graph, nodes=[{"id": "orphan"}],
                      edges=[{"id": "zz", "from": "a", "to": "nope", "label": "K"}])
    assert "does not exist in the graph or the batch" in message
    assert db.graph_get_node(graph, "orphan") is None, "the batch is atomic"
    assert db.graph_update_node(graph, "a", properties={"name": None, "city": "X"}, add_labels=["R"],
                                remove_labels=["P"]) == {"id": "a", "labels": ["R"], "properties": {"city": "X"}}
    assert db.graph_update_edge(graph, "ab", properties={"weight": 3}, label="Z") == {
        "id": "ab", "from": "a", "to": "b", "label": "Z", "properties": {"weight": 3}}
    assert "no such node" in refused(db.graph_update_node, graph, "ghost")

    assert db.graph_import_csv(graph, nodes="id,labels,name\nx1,P,X1\n", edges="id,from,to,label\nx1a,x1,a,K\n") == {
        "atomic": True, "nodes": 1, "edges": 1}
    assert db.graph_get_node(graph, "x1") == {"id": "x1", "labels": ["P"], "properties": {"name": "X1"}}

    copy = db.graph_copy(graph, f"{graph}_copy")
    assert (copy["copied"], copy["to"]) == (True, f"{graph}_copy")
    assert db.graph_stats(f"{graph}_copy")["nodes"] == db.graph_stats(graph)["nodes"] == 5
    assert "already exists" in refused(db.graph_copy, graph, f"{graph}_copy")


def test_graph_traversals_and_algorithms(db: TriCore, graph: str) -> None:
    dfs = db.graph_dfs(graph, "a")
    assert sorted(dfs.ids()) == ["a", "b", "c"] and dfs.start == "a"
    assert len(db.graph_dfs(graph, "a", direction="both", label="K", max_depth=1, limit=2)) == 2

    weak = db.graph_connected_components(graph)
    assert (weak["kind"], weak["count"], weak["largest"]) == ("weak", 2, 3)
    assert weak["components"][0]["nodes"] == ["a", "b", "c"]
    strong = db.graph_connected_components(graph, kind="strong", label="L", limit=1)
    assert (strong["kind"], strong["count"], len(strong["components"]), strong["truncated"]) == ("strong", 4, 1, True)

    cycle = db.graph_detect_cycle(graph)
    assert cycle["hasCycle"] is True and sorted(cycle["cycle"]["nodes"]) == ["a", "b", "c"]
    assert db.graph_detect_cycle(graph, directed=False, label="L") == {
        "hasCycle": False, "directed": False, "cycle": None}

    stats = db.graph_stats(graph)
    assert (stats["nodes"], stats["edges"], stats["isolatedNodes"], stats["edgeTypes"]) == (4, 4, 1, {"K": 3, "L": 1})
    schema = db.graph_schema(graph)
    assert [t["type"] for t in schema["edge_types"]] == ["K", "L"]
    assert [label["label"] for label in schema["node_labels"]] == ["P"]

    sub = db.graph_subgraph(graph, ["a"])
    assert (sub["node_count"], sub["edge_count"], sub["direction"]) == (3, 4, "both")
    assert db.graph_subgraph(graph, ["a", "d"], direction="outgoing", label="K", max_depth=2, limit=2)["node_count"] == 2

    paths = db.graph_k_shortest_paths(graph, "a", "c")
    assert [p["edges"] for p in paths["paths"]] == [["ac"], ["ab", "bc"]]
    assert db.graph_k_shortest_paths(graph, "a", "c", k=1, weight_property="weight")["count"] == 1
    assert db.graph_k_shortest_paths(graph, "a", "d")["count"] == 0
    everything = db.graph_all_paths(graph, "a", "c")
    assert (everything["complete"], everything["count"]) == (True, 2)
    assert db.graph_all_paths(graph, "a", "c", direction="both", label="K", max_depth=3, limit=1)["count"] == 1

    between = db.graph_centrality(graph, "betweenness")
    assert (between["measure"], between["nodes"], len(between["results"])) == ("betweenness", 4, 4)
    assert len(db.graph_centrality(graph, "closeness", directed=False, limit=2)["results"]) == 2
    assert isinstance(db.graph_centrality(graph, "eigenvector", iterations=50, tolerance=0.0001)["converged"], bool)

    rank = db.graph_page_rank(graph)
    assert rank["count"] == 4 and abs(sum(r["score"] for r in rank["ranks"]) - 1) < 1e-6, "ranks sum to 1"
    top = db.graph_page_rank(graph, damping=0.5, iterations=10, tolerance=0.001, label="K", limit=2)
    assert (top["damping"], len(top["ranks"]), top["truncated"]) == (0.5, 2, True)

    communities = db.graph_communities(graph)
    assert (communities["algorithm"], communities["count"]) == ("louvain", 2)
    assert len(db.graph_communities(graph, iterations=5, limit=1)["communities"]) == 1
    triangles = db.graph_triangle_count(graph)
    assert (triangles["triangles"], len(triangles["nodes"])) == (1, 4)
    assert len(db.graph_triangle_count(graph, label="K", limit=1)["nodes"]) == 1
    similar = db.graph_node_similarity(graph, "a")
    assert (similar["metric"], [r["id"] for r in similar["results"]]) == ("jaccard", ["b", "c"])
    assert db.graph_node_similarity(graph, "a", direction="outgoing", label="K", metric="overlap",
                                    limit=1)["metric"] == "overlap"

    check = db.graph_check_consistency(graph)
    assert (check["consistent"], check["nodes"], check["edges"], check["dangling_edges"]["count"]) == (True, 4, 4, 0)


def test_graph_schema_objects_cypher_writes_and_transactions(db: TriCore, graph: str) -> None:
    db.graph_create_node_index(graph, "by_name", ["name"], label="P")
    db.graph_create_node_index(graph, "by_two", ["name", "age"])
    db.graph_create_constraint(graph, "uniq_name", "P", "name", "unique")
    db.graph_create_constraint(graph, "req_w", "Z", "weight", "required", target="edge")
    assert db.graph_list_schema_objects(graph) == {
        "indexes": [{"label": "P", "name": "by_name", "properties": ["name"]},
                    {"label": None, "name": "by_two", "properties": ["name", "age"]}],
        "constraints": [
            {"kind": "unique", "label": "P", "name": "uniq_name", "property": "name", "target": "node"},
            {"kind": "required", "label": "Z", "name": "req_w", "property": "weight", "target": "edge"}],
    }
    assert "constraint `uniq_name`" in refused(db.graph_add_node, graph, "dupe", ["P"], {"name": "B"})
    found = db.graph_find_nodes(graph, label="P", properties={"name": "B"})
    assert ([n["id"] for n in found["nodes"]], found["plan"]) == (["b"], "index `by_name`")
    page = db.graph_find_nodes(graph, limit=1)
    assert (page["count"], page["truncated"], page["plan"]) == (1, True, "scan")
    db.graph_drop_schema_object(graph, "by_two")
    assert [i["name"] for i in db.graph_list_schema_objects(graph)["indexes"]] == ["by_name"]
    assert "no index or constraint named" in refused(db.graph_drop_schema_object, graph, "nope")

    def names(label: str) -> list[Any]:
        return [r[0] for r in db.graph_query(graph, f"MATCH (n:{label}) RETURN n.name").rows]

    made = db.graph_execute(graph, "CREATE (n:Q {name: 'made'})")
    assert (made["nodesCreated"], made["statements"]) == (1, 1)
    assert "not a Cypher write" in refused(db.graph_execute, graph, "MATCH (n) RETURN n")
    assert names("Q") == ["made"]

    txn = db.graph_begin_transaction(graph)
    assert db.txn == txn
    assert db.graph_execute(graph, "CREATE (n:T {name: 'queued'})") == {"queued": 1, "transaction": txn}
    assert names("T") == [], "a queued statement has not run"
    done = db.graph_commit_transaction(graph)
    assert (done["committed"], done["nodesCreated"]) == (1, 1)
    assert db.txn is None and names("T") == ["queued"]

    db.graph_begin_transaction(graph)
    db.graph_execute(graph, "CREATE (n:U {name: 'dropped'})")
    assert db.graph_rollback_transaction(graph) == 1
    assert db.txn is None and names("U") == []
    assert "`txn` option" in refused(db.graph_commit_transaction, graph)
