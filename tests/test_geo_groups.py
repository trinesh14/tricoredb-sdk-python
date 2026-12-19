"""Cache geospatial and stream consumer-group operations, and the document
filter / aggregate-stage builders added for them: the exact ``op`` each method
sends and what it makes of the answer. No server needed."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, Callable

import pytest
from _peers import EnvelopePeer

from tricoredb import Filter, Geo, GeoHit, GeoPosition, Stage, TriCore, TriCoreError


def B(text: str) -> list[int]:
    return list(text.encode())


class Session:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.reply: Any = {"Json": {}}
        self.peer = EnvelopePeer(self._respond)
        self.db = TriCore.connect("127.0.0.1", self.peer.port)

    def _respond(self, rid: str, _n: int, body: dict[str, Any]) -> dict[str, Any]:
        self.sent.append(body)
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


GK = {"namespace": "n", "key": "g"}

# (name, call, op the method must send, reply data, expected result)
CASES: list[tuple[Any, ...]] = [
    ("geo_add", lambda d: d.cache_geo_add("n", "g", [("palermo", 13.361, 38.115), (b"\x09", 15.087, 37.502)]),
     {"Cache": {"GeoAdd": {**GK, "members": [
         {"member": B("palermo"), "lon": 13.361, "lat": 38.115},
         {"member": [9], "lon": 15.087, "lat": 37.502}]}}},
     {"Json": {"added": 2, "updated": 0}}, {"added": 2, "updated": 0}),
    ("geo_pos", lambda d: d.cache_geo_pos("n", "g", ["palermo", "gone"]),
     {"Cache": {"GeoPos": {**GK, "members": [B("palermo"), B("gone")]}}},
     {"Json": {"positions": [{"lon": 13.361, "lat": 38.115}, None]}},
     [GeoPosition(13.361, 38.115), None]),
    ("geo_dist", lambda d: d.cache_geo_dist("n", "g", "palermo", "catania"),
     {"Cache": {"GeoDist": {**GK, "from": B("palermo"), "to": B("catania")}}},
     {"Json": {"distance_m": 166274.15}}, 166274.15),
    ("geo_dist absent", lambda d: d.cache_geo_dist("n", "g", "palermo", "gone"),
     {"Cache": {"GeoDist": {**GK, "from": B("palermo"), "to": B("gone")}}},
     {"Json": {"distance_m": None}}, None),
    ("geo_search member/radius", lambda d: d.cache_geo_search("n", "g", Geo.member("palermo"), Geo.radius(200000)),
     {"Cache": {"GeoSearch": {**GK, "from": {"Member": B("palermo")},
                              "within": {"Radius": {"radius_m": 200000.0}},
                              "farthest_first": False, "limit": None}}},
     {"Json": {"count": 1, "members": [{"member": [98], "distance_m": 166274.15, "lon": 15.087, "lat": 37.502}]}},
     [GeoHit(b"b", 166274.15, 15.087, 37.502)]),
    ("geo_search point/box farthest limited", lambda d: d.cache_geo_search(
        "n", "g", Geo.point(15, 37), Geo.box(400000, 400000), farthest_first=True, limit=10),
     {"Cache": {"GeoSearch": {**GK, "from": {"Point": {"lon": 15.0, "lat": 37.0}},
                              "within": {"Box": {"width_m": 400000.0, "height_m": 400000.0}},
                              "farthest_first": True, "limit": 10}}},
     {"Json": {"count": 0, "members": []}}, []),
    ("xgroup_create", lambda d: d.cache_xgroup_create("n", "s", "grp", "0"),
     {"Cache": {"XGroupCreate": {"namespace": "n", "key": "s", "group": "grp", "start": "0"}}},
     {"Json": {"created": True, "group": "grp", "last": "0-0"}},
     {"created": True, "group": "grp", "last": "0-0"}),
    ("xgroup_create default tail", lambda d: d.cache_xgroup_create("n", "s", "grp"),
     {"Cache": {"XGroupCreate": {"namespace": "n", "key": "s", "group": "grp", "start": "$"}}},
     {"Json": {"created": True, "group": "grp", "last": "5-0"}},
     {"created": True, "group": "grp", "last": "5-0"}),
    ("xack", lambda d: d.cache_xack("n", "s", "grp", ["1-0", "2-0"]),
     {"Cache": {"XAck": {"namespace": "n", "key": "s", "group": "grp", "ids": ["1-0", "2-0"]}}},
     {"Json": {"acknowledged": 2}}, 2),
    ("xpending", lambda d: d.cache_xpending("n", "s", "grp"),
     {"Cache": {"XPending": {"namespace": "n", "key": "s", "group": "grp"}}},
     {"Json": {"group": "grp", "pending": [{"id": "1-0", "consumer": "c1", "deliveries": 1}], "count": 1}},
     {"group": "grp", "pending": [{"id": "1-0", "consumer": "c1", "deliveries": 1}], "count": 1}),
]


@pytest.mark.parametrize("case", CASES, ids=[c[0] for c in CASES])
def test_request_and_result(session: Session, case: tuple[Any, ...]) -> None:
    _name, call, op, reply, expected = case
    session.reply = reply
    result = call(session.db)
    sent = session.sent[-1]
    assert sent["op"] == op
    assert sent["database"] == "main"
    assert "options" not in sent
    assert result == expected


def test_xreadgroup_decodes_entries(session: Session) -> None:
    session.reply = {"Json": {"entries": [{"id": "1-0", "fields": [[B("k"), B("v")]]}], "count": 1}}
    entries = session.db.cache_xreadgroup("n", "s", "grp", "c1", 2)
    assert session.sent[-1]["op"] == {
        "Cache": {"XReadGroup": {"namespace": "n", "key": "s", "group": "grp",
                                 "consumer": "c1", "count": 2}}}
    assert [e.id for e in entries] == ["1-0"]
    assert entries[0].text == {"k": "v"}


def test_geo_arguments_refused_before_anything_is_sent() -> None:
    s = Session()
    try:
        with pytest.raises(TriCoreError, match="non-empty"):
            s.db.cache_geo_add("n", "g", [])
        with pytest.raises(TriCoreError, match="non-empty"):
            s.db.cache_geo_pos("n", "g", [])
        with pytest.raises(TriCoreError, match="triple"):
            s.db.cache_geo_add("n", "g", [("x", 1.0)])  # type: ignore[list-item]
        assert s.sent == []
    finally:
        s.close()


def test_new_filter_builders() -> None:
    assert Filter.nin("t", ["x"]) == {"Nin": {"field": "t", "values": ["x"]}}
    assert Filter.contains_all("t", ["a", "b"]) == {"ContainsAll": {"field": "t", "values": ["a", "b"]}}
    assert Filter.exists("n") == {"Exists": {"field": "n", "exists": True}}
    assert Filter.regex("n", "^a", True) == {"Regex": {"field": "n", "pattern": "^a", "case_insensitive": True}}
    assert Filter.prefix("n", "Jo") == {"Prefix": {"field": "n", "prefix": "Jo", "case_insensitive": False}}
    assert Filter.text("b", "r b", True) == {"Text": {"field": "b", "query": "r b", "match_all": True}}
    assert Filter.elem_match("i", Filter.gt("q", 2)) == {"ElemMatch": {"field": "i", "filter": {"Gt": {"field": "q", "value": 2}}}}
    assert Filter.size("i", 3) == {"Size": {"field": "i", "size": 3}}
    assert Filter.type("v", ["Number", "Null"]) == {"Type": {"field": "v", "types": ["Number", "Null"]}}
    assert Filter.geo_box("l", [1, 2], [3, 4]) == {"GeoBox": {"field": "l", "min": [1, 2], "max": [3, 4]}}
    assert Filter.geo_near("l", [1, 2], 500) == {"GeoNear": {"field": "l", "center": [1, 2], "radius_m": 500}}
    assert Filter.collated({"case_insensitive": True}, Filter.eq("n", "a")) == {
        "Collated": {"collation": {"case_insensitive": True}, "filter": {"Eq": {"field": "n", "value": "a"}}}}
    assert Filter.or_(Filter.eq("a", 1), Filter.eq("b", 2)) == {
        "Or": [{"Eq": {"field": "a", "value": 1}}, {"Eq": {"field": "b", "value": 2}}]}
    assert Filter.not_(Filter.eq("a", 1)) == {"Not": {"Eq": {"field": "a", "value": 1}}}


def test_new_stage_builders() -> None:
    assert Stage.set({"total": 1}) == {"Set": {"total": 1}}
    assert Stage.unwind("items") == {"Unwind": "items"}
    assert Stage.unset(["a", "b"]) == {"Unset": ["a", "b"]}
    assert Stage.replace_root("inner") == {"ReplaceRoot": "inner"}
    assert Stage.bucket("age", [0, 18, 65]) == {
        "Bucket": {"group_by": "age", "boundaries": [0, 18, 65], "default": None, "output": []}}
    assert Stage.bucket("age", [0, 18], default="other", output=[Stage.acc("n", "Count")]) == {
        "Bucket": {"group_by": "age", "boundaries": [0, 18], "default": "other",
                   "output": [{"output": "n", "op": "Count"}]}}
    assert Stage.lookup("orders", "_id", "userId", "orders") == {
        "Lookup": {"from": "orders", "local_field": "_id", "foreign_field": "userId", "as": "orders"}}
    assert Stage.facet({"byTag": [Stage.count("n")]}) == {"Facet": {"byTag": [{"Count": {"field": "n"}}]}}
    assert Stage.graph_lookup("people", "managerId", "managerId", "_id", "chain") == {
        "GraphLookup": {"from": "people", "start_with": "managerId", "connect_from_field": "managerId",
                        "connect_to_field": "_id", "as": "chain", "max_depth": None,
                        "depth_field": None, "restrict_search_with_match": None}}
