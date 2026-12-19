"""The cache model: strings, TTLs, counters, lists, sets, hashes, streams.

Values are ``bytes`` throughout; the ``*_text`` variants encode UTF-8. A key
holds one type at a time, and using it as another type is an error.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import sys
from typing import Any, Optional, Union

from ._base import ClientBase
from .errors import TriCoreError
from .types import (
    CacheLock,
    FreshRead,
    GeoHit,
    GeoPosition,
    StreamEntry,
    stream_entries,
)


def _bytes(value: Any, name: str) -> list[int]:
    if value is None:
        raise TriCoreError(f"{name} must not be None")
    if isinstance(value, str):
        return list(value.encode("utf-8"))
    if isinstance(value, (bytes, bytearray, memoryview)):
        return list(bytes(value))
    raise TriCoreError(f"{name} must be bytes or str, not {type(value).__name__}")


def _byte_arrays(values: Sequence[Any], name: str) -> list[list[int]]:
    items = list(values)
    if not items:
        raise TriCoreError(f"{name} must be a non-empty sequence")
    return [_bytes(v, f"{name} element") for v in items]


def _pairs(entries: Sequence[Any], name: str) -> list[list[list[int]]]:
    items = list(entries)
    if not items:
        raise TriCoreError(f"{name} must be a non-empty sequence of (field, value) pairs")
    out = []
    for e in items:
        if not isinstance(e, (tuple, list)) or len(e) != 2:
            raise TriCoreError(f"each {name} entry must be a (field, value) pair")
        out.append([_bytes(e[0], f"{name} field"), _bytes(e[1], f"{name} value")])
    return out


def _text_pairs(mapping: Mapping[str, str]) -> list[tuple[bytes, bytes]]:
    return [(k.encode("utf-8"), str(v).encode("utf-8")) for k, v in mapping.items()]


def _entries(entries: Sequence[Any], name: str) -> list[dict[str, Any]]:
    items = list(entries)
    if not items:
        raise TriCoreError(f"{name} must be a non-empty sequence of (key, value) pairs")
    out = []
    for e in items:
        if not isinstance(e, (tuple, list)) or len(e) != 2 or not isinstance(e[0], str):
            raise TriCoreError(f"each {name} entry must be a (key, value) pair with a str key")
        out.append({"key": e[0], "value": _bytes(e[1], f"{name} value")})
    return out


def _scored(members: Sequence[Any], name: str) -> list[dict[str, Any]]:
    items = list(members)
    if not items:
        raise TriCoreError(f"{name} must be a non-empty sequence of (member, score) pairs")
    out = []
    for m in items:
        if not isinstance(m, (tuple, list)) or len(m) != 2:
            raise TriCoreError(f"each {name} entry must be a (member, score) pair")
        out.append({"score": _score(m[1], f"{name} score"), "member": _bytes(m[0], f"{name} member")})
    return out


def _score(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise TriCoreError(f"{name} must be a number that is not NaN")
    return float(value)


#: One end of a score range: a number (inclusive), or ``(value, exclusive)``.
ScoreBound = Union[float, "tuple[float, bool]"]


def _bound(bound: Any, name: str) -> dict[str, Any]:
    """JSON has no infinity, so an infinite bound travels as the largest finite
    double: the server stores no infinite score, so it admits exactly the same."""
    value, exclusive = bound if isinstance(bound, (tuple, list)) else (bound, False)
    number = _score(value, name)
    if number == float("inf"):
        number = sys.float_info.max
    elif number == float("-inf"):
        number = -sys.float_info.max
    return {"value": number, "exclusive": bool(exclusive)}


def _zrangebyscore(namespace: str, key: str, min: Any, max: Any, rev: bool,
                   limit: Optional[tuple[int, int]], with_scores: bool) -> dict[str, Any]:
    return {"Cache": {"ZRangeByScore": {
        "namespace": namespace, "key": key, "min": _bound(min, "min"), "max": _bound(max, "max"),
        "rev": rev, "with_scores": with_scores,
        "limit": None if limit is None else [limit[0], limit[1]]}}}


class Expiry:
    """What ``cache_set_if`` and ``cache_get_ex`` do with a key's expiry."""

    @staticmethod
    def keep() -> Any:
        """Leave the deadline as it is (``KEEPTTL``)."""
        return "Keep"

    @staticmethod
    def clear() -> Any:
        """Remove the deadline, as a plain ``SET`` and ``PERSIST`` do."""
        return "Clear"

    @staticmethod
    def set(ttl_ms: int) -> dict[str, Any]:
        """Expire this many milliseconds from now."""
        return {"Set": {"ttl_ms": ttl_ms}}


class Geo:
    """The centre and shape a ``cache_geo_search`` takes."""

    @staticmethod
    def member(member: Any) -> dict[str, Any]:
        """Search around an existing member of the set."""
        return {"Member": _bytes(member, "member")}

    @staticmethod
    def point(lon: float, lat: float) -> dict[str, Any]:
        """Search around an explicit point."""
        return {"Point": {"lon": _score(lon, "lon"), "lat": _score(lat, "lat")}}

    @staticmethod
    def radius(radius_m: float) -> dict[str, Any]:
        """A circle of ``radius_m`` metres."""
        return {"Radius": {"radius_m": _score(radius_m, "radius_m")}}

    @staticmethod
    def box(width_m: float, height_m: float) -> dict[str, Any]:
        """An axis-aligned box, centred on the search point."""
        return {"Box": {"width_m": _score(width_m, "width_m"), "height_m": _score(height_m, "height_m")}}


class CacheMixin(ClientBase):
    def cache_ping(self, database: str = "main") -> None:
        """Liveness through the cache core (auth, routing and dispatch)."""
        self.request({"Cache": "Ping"}, database)

    def cache_set(
        self,
        namespace: str,
        key: str,
        value: bytes,
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> None:
        self.request(
            {"Cache": {"Set": {"namespace": namespace, "key": key,
                               "value": _bytes(value, "value"), "ttl_ms": ttl_ms}}},
            database,
        )

    def cache_get(self, namespace: str, key: str, database: str = "main") -> Optional[bytes]:
        """The value, or ``None`` on a miss."""
        return self._cache_value({"Cache": {"Get": {"namespace": namespace, "key": key}}}, database)

    def cache_get_text(self, namespace: str, key: str, database: str = "main") -> Optional[str]:
        v = self.cache_get(namespace, key, database)
        return None if v is None else v.decode("utf-8")

    def cache_delete(self, namespace: str, key: str, database: str = "main") -> bool:
        return bool(self._json(
            {"Cache": {"Delete": {"namespace": namespace, "key": key}}}, database)["deleted"])

    def cache_exists(self, namespace: str, key: str, database: str = "main") -> bool:
        return bool(self._json(
            {"Cache": {"Exists": {"namespace": namespace, "key": key}}}, database)["exists"])

    def cache_ttl(self, namespace: str, key: str, database: str = "main") -> Optional[int]:
        """Remaining TTL in ms; ``None`` when the key is missing or has no expiry."""
        ttl = self._json({"Cache": {"Ttl": {"namespace": namespace, "key": key}}}, database)["ttl_ms"]
        return ttl if isinstance(ttl, int) else None

    def cache_clear_namespace(self, namespace: str, database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"ClearNamespace": {"namespace": namespace}}}, database)["cleared"])

    def cache_incr(self, namespace: str, key: str, by: int = 1, database: str = "main") -> int:
        """Add to a counter; a missing key starts at 0."""
        return int(self._json(
            {"Cache": {"Incr": {"namespace": namespace, "key": key, "by": by}}}, database)["value"])

    def cache_expire(self, namespace: str, key: str, ttl_ms: int, database: str = "main") -> bool:
        """Set or replace a TTL. ``False`` when the key does not exist."""
        return bool(self._json(
            {"Cache": {"Expire": {"namespace": namespace, "key": key, "ttl_ms": ttl_ms}}},
            database)["updated"])

    def cache_persist(self, namespace: str, key: str, database: str = "main") -> bool:
        """Drop a TTL. ``False`` when it had none."""
        return bool(self._json(
            {"Cache": {"Persist": {"namespace": namespace, "key": key}}}, database)["persisted"])

    def cache_set_nx(
        self,
        namespace: str,
        key: str,
        value: bytes,
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> bool:
        """Set only if absent."""
        return bool(self._json(
            {"Cache": {"SetNx": {"namespace": namespace, "key": key,
                                 "value": _bytes(value, "value"), "ttl_ms": ttl_ms}}},
            database)["set"])

    def cache_keys(
        self,
        namespace: str,
        pattern: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> list[dict[str, Any]]:
        """Live keys with TTL and size. ``pattern`` is a glob where ``*`` matches any run."""
        return list(self._json(
            {"Cache": {"Keys": {"namespace": namespace, "pattern": pattern, "limit": limit}}},
            database).get("keys", []))

    def cache_lpush(self, namespace: str, key: str, values: Sequence[bytes],
                    database: str = "main") -> int:
        return self._push("LPush", namespace, key, values, database)

    def cache_rpush(self, namespace: str, key: str, values: Sequence[bytes],
                    database: str = "main") -> int:
        return self._push("RPush", namespace, key, values, database)

    def _push(self, variant: str, namespace: str, key: str, values: Sequence[bytes],
              database: str) -> int:
        return int(self._json(
            {"Cache": {variant: {"namespace": namespace, "key": key,
                                 "values": _byte_arrays(values, "values")}}},
            database)["length"])

    def cache_lpop(self, namespace: str, key: str, database: str = "main") -> Optional[bytes]:
        return self._cache_value({"Cache": {"LPop": {"namespace": namespace, "key": key}}}, database)

    def cache_rpop(self, namespace: str, key: str, database: str = "main") -> Optional[bytes]:
        return self._cache_value({"Cache": {"RPop": {"namespace": namespace, "key": key}}}, database)

    def cache_lrange(self, namespace: str, key: str, start: int, stop: int,
                     database: str = "main") -> list[bytes]:
        """An inclusive index range; negative indices count from the end."""
        return [bytes(v) for v in self._json(
            {"Cache": {"LRange": {"namespace": namespace, "key": key,
                                  "start": start, "stop": stop}}},
            database)["values"]]

    def cache_llen(self, namespace: str, key: str, database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"LLen": {"namespace": namespace, "key": key}}}, database)["length"])

    def cache_lindex(self, namespace: str, key: str, index: int,
                     database: str = "main") -> Optional[bytes]:
        return self._cache_value(
            {"Cache": {"LIndex": {"namespace": namespace, "key": key, "index": index}}}, database)

    def cache_sadd(self, namespace: str, key: str, members: Sequence[bytes],
                   database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"SAdd": {"namespace": namespace, "key": key,
                                "members": _byte_arrays(members, "members")}}},
            database)["added"])

    def cache_srem(self, namespace: str, key: str, members: Sequence[bytes],
                   database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"SRem": {"namespace": namespace, "key": key,
                                "members": _byte_arrays(members, "members")}}},
            database)["removed"])

    def cache_sismember(self, namespace: str, key: str, member: bytes,
                        database: str = "main") -> bool:
        return bool(self._json(
            {"Cache": {"SIsMember": {"namespace": namespace, "key": key,
                                     "member": _bytes(member, "member")}}},
            database)["is_member"])

    def cache_scard(self, namespace: str, key: str, database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"SCard": {"namespace": namespace, "key": key}}}, database)["cardinality"])

    def cache_smembers(self, namespace: str, key: str, database: str = "main") -> list[bytes]:
        """Every member, in ascending byte order."""
        return [bytes(v) for v in self._json(
            {"Cache": {"SMembers": {"namespace": namespace, "key": key}}}, database)["members"]]

    def cache_hset(
        self,
        namespace: str,
        key: str,
        entries: Sequence[tuple[bytes, bytes]],
        database: str = "main",
    ) -> int:
        """Set ``(field, value)`` pairs; returns how many fields were newly created."""
        return int(self._json(
            {"Cache": {"HSet": {"namespace": namespace, "key": key,
                                "entries": _pairs(entries, "entries")}}},
            database)["created"])

    def cache_hset_text(self, namespace: str, key: str, entries: Mapping[str, str],
                        database: str = "main") -> int:
        return self.cache_hset(namespace, key, _text_pairs(entries), database)

    def cache_hget(self, namespace: str, key: str, field: bytes,
                   database: str = "main") -> Optional[bytes]:
        return self._cache_value(
            {"Cache": {"HGet": {"namespace": namespace, "key": key,
                                "field": _bytes(field, "field")}}}, database)

    def cache_hdel(self, namespace: str, key: str, fields: Sequence[bytes],
                   database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"HDel": {"namespace": namespace, "key": key,
                                "fields": _byte_arrays(fields, "fields")}}},
            database)["deleted"])

    def cache_hgetall(self, namespace: str, key: str,
                      database: str = "main") -> list[tuple[bytes, bytes]]:
        """Every ``(field, value)`` pair, in ascending field order."""
        return [(bytes(f), bytes(v)) for f, v in self._json(
            {"Cache": {"HGetAll": {"namespace": namespace, "key": key}}},
            database).get("entries", [])]

    def cache_hexists(self, namespace: str, key: str, field: bytes,
                      database: str = "main") -> bool:
        return bool(self._json(
            {"Cache": {"HExists": {"namespace": namespace, "key": key,
                                   "field": _bytes(field, "field")}}},
            database)["exists"])

    def cache_hlen(self, namespace: str, key: str, database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"HLen": {"namespace": namespace, "key": key}}}, database)["length"])

    def cache_xadd(
        self,
        namespace: str,
        key: str,
        fields: Sequence[tuple[bytes, bytes]],
        entry_id: Optional[str] = None,
        database: str = "main",
    ) -> str:
        """Append an entry and return its id. ``entry_id`` is ``None``/``'*'``,
        ``'<ms>'``, ``'<ms>-*'`` or ``'<ms>-<seq>'``; it must increase."""
        return str(self._json(
            {"Cache": {"XAdd": {"namespace": namespace, "key": key, "id": entry_id,
                                "fields": _pairs(fields, "fields")}}},
            database)["id"])

    def cache_xadd_text(self, namespace: str, key: str, fields: Mapping[str, str],
                        entry_id: Optional[str] = None, database: str = "main") -> str:
        return self.cache_xadd(namespace, key, _text_pairs(fields), entry_id, database)

    def cache_xlen(self, namespace: str, key: str, database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"XLen": {"namespace": namespace, "key": key}}}, database)["length"])

    def cache_xrange(
        self,
        namespace: str,
        key: str,
        start: str = "-",
        end: str = "+",
        count: Optional[int] = None,
        database: str = "main",
    ) -> list[StreamEntry]:
        """Entries whose id falls in the inclusive range (``-``/``+`` are min/max)."""
        return stream_entries(self._json(
            {"Cache": {"XRange": {"namespace": namespace, "key": key,
                                  "start": start, "end": end, "count": count}}},
            database))

    def cache_xread(
        self,
        namespace: str,
        key: str,
        after: str = "0-0",
        count: Optional[int] = None,
        database: str = "main",
    ) -> list[StreamEntry]:
        """Entries strictly newer than ``after``. Never blocks."""
        return stream_entries(self._json(
            {"Cache": {"XRead": {"namespace": namespace, "key": key,
                                 "after": after, "count": count}}},
            database))

    def cache_xdel(self, namespace: str, key: str, ids: Sequence[str],
                   database: str = "main") -> int:
        return int(self._json(
            {"Cache": {"XDel": {"namespace": namespace, "key": key, "ids": list(ids)}}},
            database)["deleted"])

    def cache_xtrim(self, namespace: str, key: str, max_len: int,
                    database: str = "main") -> int:
        """Evict the oldest entries down to ``max_len``; returns how many went."""
        return int(self._json(
            {"Cache": {"XTrim": {"namespace": namespace, "key": key, "max_len": max_len}}},
            database)["trimmed"])

    # -- cache: server 0.1.0-rc.3 and later --

    def cache_get_fresh(self, namespace: str, key: str, owner: str, lease_ms: int,
                        database: str = "main") -> FreshRead:
        """Read with stale-while-revalidate and stampede protection.

        On a ``miss``, ``lease`` is true for the one caller (``owner``) that
        should compute the value; on ``stale``, ``refresh`` is true for the one
        that should refresh it. ``missing`` is a cached absence."""
        body = self._json(
            {"Cache": {"GetFresh": {"namespace": namespace, "key": key, "owner": owner,
                                    "lease_ms": lease_ms}}},
            database)
        value: Optional[bytes] = None
        if isinstance(body.get("value"), str):
            value = body["value"].encode("utf-8")
        elif isinstance(body.get("valueHex"), str):
            value = bytes.fromhex(body["valueHex"])
        retry = body.get("retryAfterMs")
        return FreshRead(str(body.get("state", "")), value, bool(body.get("refresh")),
                         bool(body.get("lease")), retry if isinstance(retry, int) else None)

    def cache_mget(self, namespace: str, keys: Sequence[str],
                   database: str = "main") -> list[Optional[bytes]]:
        """Many values in one round trip, positionally: ``None`` where a key is
        absent. Not a snapshot."""
        return self._cache_values(
            {"Cache": {"MGet": {"namespace": namespace, "keys": list(keys)}}}, database)

    def cache_zscore(self, namespace: str, key: str, member: bytes,
                     database: str = "main") -> Optional[float]:
        """The member's score, or ``None`` when it is not in the set."""
        score = self._json(
            {"Cache": {"ZScore": {"namespace": namespace, "key": key,
                                  "member": _bytes(member, "member")}}},
            database)["score"]
        return None if score is None else float(score)

    def cache_zrank(self, namespace: str, key: str, member: bytes, rev: bool = False,
                    database: str = "main") -> Optional[int]:
        """The member's position, or ``None`` when absent. ``rev`` counts from
        the high-scoring end."""
        rank = self._json(
            {"Cache": {"ZRank": {"namespace": namespace, "key": key,
                                 "member": _bytes(member, "member"), "rev": rev}}},
            database)["rank"]
        return None if rank is None else int(rank)

    def cache_zrange(self, namespace: str, key: str, start: int, stop: int, rev: bool = False,
                     database: str = "main") -> list[bytes]:
        """Members by rank, ``start..=stop`` inclusive; negative indices count from the end."""
        return [bytes(m) for m in self._json(
            {"Cache": {"ZRange": {"namespace": namespace, "key": key, "start": start, "stop": stop,
                                  "rev": rev, "with_scores": False}}},
            database)["members"]]

    def cache_zrange_with_scores(self, namespace: str, key: str, start: int, stop: int,
                                 rev: bool = False,
                                 database: str = "main") -> list[tuple[bytes, float]]:
        """:meth:`cache_zrange`, as ``(member, score)`` pairs."""
        return [(bytes(m["member"]), float(m["score"])) for m in self._json(
            {"Cache": {"ZRange": {"namespace": namespace, "key": key, "start": start, "stop": stop,
                                  "rev": rev, "with_scores": True}}},
            database)["members"]]

    def cache_zrangebyscore(
        self,
        namespace: str,
        key: str,
        min: ScoreBound,
        max: ScoreBound,
        rev: bool = False,
        limit: Optional[tuple[int, int]] = None,
        database: str = "main",
    ) -> list[bytes]:
        """Members by score between two bounds: a number (inclusive) or
        ``(value, exclusive)``. ``float("-inf")`` and ``float("inf")`` leave an
        end open. ``limit`` is ``(offset, count)``, applied after the range is
        selected."""
        return [bytes(m) for m in self._json(
            _zrangebyscore(namespace, key, min, max, rev, limit, False), database)["members"]]

    def cache_zrangebyscore_with_scores(
        self,
        namespace: str,
        key: str,
        min: ScoreBound,
        max: ScoreBound,
        rev: bool = False,
        limit: Optional[tuple[int, int]] = None,
        database: str = "main",
    ) -> list[tuple[bytes, float]]:
        """:meth:`cache_zrangebyscore`, as ``(member, score)`` pairs."""
        return [(bytes(m["member"]), float(m["score"])) for m in self._json(
            _zrangebyscore(namespace, key, min, max, rev, limit, True), database)["members"]]

    def cache_lock_acquire(self, namespace: str, key: str, owner: str, ttl_ms: int,
                           database: str = "main") -> CacheLock:
        """Take a lease on a lock, or refresh one ``owner`` already holds (same
        token). Pass the fencing ``token`` to the resource the lock protects."""
        body = self._json(
            {"Cache": {"LockAcquire": {"namespace": namespace, "key": key, "owner": owner,
                                       "ttl_ms": ttl_ms}}},
            database)
        return CacheLock(bool(body.get("acquired")), body.get("token"), body.get("holder"),
                         body.get("expiresAtMs"))

    def cache_compare_and_swap(
        self,
        namespace: str,
        key: str,
        expected: Optional[bytes],
        value: Optional[bytes],
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Write only if the key still holds ``expected`` (``None``: must be
        absent). ``value`` ``None`` deletes the key.

        Returns ``{"swapped", "current", "current_is_binary"}``. On a mismatch
        ``current`` is what the key held, when that is valid UTF-8; a binary
        value sets ``current_is_binary`` instead and is read with :meth:`cache_get`."""
        body = self._json(
            {"Cache": {"CompareAndSwap": {
                "namespace": namespace, "key": key,
                "expected": None if expected is None else _bytes(expected, "expected"),
                "value": None if value is None else _bytes(value, "value"),
                "ttl_ms": ttl_ms}}},
            database)
        current = body.get("current")
        return {"swapped": bool(body.get("swapped")),
                "current": current.encode("utf-8") if isinstance(current, str) else None,
                "current_is_binary": bool(body.get("currentIsBinary"))}

    def cache_blpop(self, namespace: str, keys: Sequence[str], timeout_ms: int,
                    database: str = "main") -> Optional[tuple[str, bytes]]:
        """Pop the head of the first non-empty list among ``keys``, waiting up
        to ``timeout_ms``. Returns ``(key, value)``, or ``None`` when the wait
        ran out. A ``read_timeout`` shorter than the wait closes the connection
        first."""
        return self._blocking_pop("BLPop", namespace, keys, timeout_ms, database)

    def cache_brpop(self, namespace: str, keys: Sequence[str], timeout_ms: int,
                    database: str = "main") -> Optional[tuple[str, bytes]]:
        """:meth:`cache_blpop` from the tail."""
        return self._blocking_pop("BRPop", namespace, keys, timeout_ms, database)

    def _blocking_pop(self, variant: str, namespace: str, keys: Sequence[str], timeout_ms: int,
                      database: str) -> Optional[tuple[str, bytes]]:
        values = self._cache_values(
            {"Cache": {variant: {"namespace": namespace, "keys": list(keys),
                                 "timeout_ms": timeout_ms}}},
            database)
        if len(values) != 2 or values[0] is None or values[1] is None:
            return None
        return values[0].decode("utf-8"), values[1]

    def cache_set_fresh(
        self,
        namespace: str,
        key: str,
        value: bytes,
        fresh_ms: int,
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Write a value that reads as fresh for ``fresh_ms``, then as stale until its TTL (if any)
        ends. Returns ``{"set", "freshUntilMs"}``."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "value": _bytes(value, "value"),
            "fresh_ms": fresh_ms,
            "ttl_ms": ttl_ms,
        }
        return dict(self._json({"Cache": {"SetFresh": op}}, database))

    def cache_set_missing(
        self,
        namespace: str,
        key: str,
        ttl_ms: int,
        database: str = "main",
    ) -> None:
        """Negative caching: remember for ``ttl_ms`` that the source has no value for ``key``."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "ttl_ms": ttl_ms}
        self._json({"Cache": {"SetMissing": op}}, database)

    def cache_warm(
        self,
        namespace: str,
        entries: Sequence[tuple[str, bytes]],
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Write the ``(key, value)`` entries that are not already cached, leaving live values alone.
        Returns ``{"written", "alreadyCached"}``."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "entries": _entries(entries, "entries"),
            "ttl_ms": ttl_ms,
        }
        return dict(self._json({"Cache": {"Warm": op}}, database))

    def cache_mset(
        self,
        namespace: str,
        entries: Sequence[tuple[str, bytes]],
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> int:
        """Write ``(key, value)`` entries as one batch and return how many. A repeated key is refused."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "entries": _entries(entries, "entries"),
            "ttl_ms": ttl_ms,
        }
        return int(self._json({"Cache": {"MSet": op}}, database)["set"])

    def cache_set_if(
        self,
        namespace: str,
        key: str,
        value: bytes,
        condition: str,
        expiry: Any = "Clear",
        database: str = "main",
    ) -> bool:
        """Write under ``condition`` (``Always``, ``IfAbsent``, ``IfPresent``) with explicit control of
        the expiry (see :class:`Expiry`). ``False`` means the condition was not met."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "value": _bytes(value, "value"),
            "condition": condition,
            "expiry": expiry,
        }
        return bool(self._json({"Cache": {"SetIf": op}}, database)["set"])

    def cache_zadd(
        self,
        namespace: str,
        key: str,
        members: Sequence[tuple[bytes, float]],
        database: str = "main",
    ) -> dict[str, Any]:
        """Add ``(member, score)`` pairs to a sorted set, or re-score ones already there. Returns
        ``{"added", "updated"}``."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "members": _scored(members, "members"),
        }
        return dict(self._json({"Cache": {"ZAdd": op}}, database))

    def cache_zrem(
        self,
        namespace: str,
        key: str,
        members: Sequence[bytes],
        database: str = "main",
    ) -> int:
        """Remove members from a sorted set."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "members": _byte_arrays(members, "members"),
        }
        return int(self._json({"Cache": {"ZRem": op}}, database)["removed"])

    def cache_zcard(self, namespace: str, key: str, database: str = "main") -> int:
        """How many members the sorted set holds."""
        op: dict[str, Any] = {"namespace": namespace, "key": key}
        return int(self._json({"Cache": {"ZCard": op}}, database)["cardinality"])

    def cache_zincrby(
        self,
        namespace: str,
        key: str,
        member: bytes,
        by: float,
        database: str = "main",
    ) -> float:
        """Add ``by`` to a member's score, creating it at ``by`` when absent."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "member": _bytes(member, "member"),
            "by": by,
        }
        return float(self._json({"Cache": {"ZIncrBy": op}}, database)["score"])

    def cache_lock_renew(
        self,
        namespace: str,
        key: str,
        owner: str,
        ttl_ms: int,
        database: str = "main",
    ) -> dict[str, Any]:
        """Extend a lease still held: ``{"renewed", "token", "expiresAtMs"}``. Not renewed once it has
        lapsed."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "owner": owner, "ttl_ms": ttl_ms}
        return dict(self._json({"Cache": {"LockRenew": op}}, database))

    def cache_lock_release(
        self,
        namespace: str,
        key: str,
        owner: str,
        database: str = "main",
    ) -> bool:
        """Give up a lock. Only the current, live holder can; ``False`` otherwise."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "owner": owner}
        return bool(self._json({"Cache": {"LockRelease": op}}, database)["released"])

    def cache_set_bit(
        self,
        namespace: str,
        key: str,
        offset: int,
        value: bool = False,
        database: str = "main",
    ) -> int:
        """Set one bit, numbered from the most significant bit of byte 0, and return its old value (0
        or 1)."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "offset": offset, "value": value}
        return int(self._json({"Cache": {"SetBit": op}}, database)["previous"])

    def cache_get_bit(self, namespace: str, key: str, offset: int, database: str = "main") -> int:
        """One bit (0 or 1). Past the end of the value, and on a missing key, every bit is 0."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "offset": offset}
        return int(self._json({"Cache": {"GetBit": op}}, database)["bit"])

    def cache_bit_count(
        self,
        namespace: str,
        key: str,
        range: Optional[tuple[int, int]] = None,
        database: str = "main",
    ) -> int:
        """Count the set bits, optionally within a ``(start, end)`` range of bytes."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "range": None if range is None else list(range),
        }
        return int(self._json({"Cache": {"BitCount": op}}, database)["count"])

    def cache_bit_pos(
        self,
        namespace: str,
        key: str,
        bit: bool = False,
        range: Optional[tuple[int, int]] = None,
        database: str = "main",
    ) -> int:
        """The position of the first bit equal to ``bit``, optionally within a byte range, or ``-1``
        when there is none."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "bit": bit,
            "range": None if range is None else list(range),
        }
        return int(self._json({"Cache": {"BitPos": op}}, database)["position"])

    def cache_bit_op(
        self,
        namespace: str,
        op: str,
        dest: str,
        keys: Sequence[str],
        database: str = "main",
    ) -> int:
        """Combine values bitwise (``And``, ``Or``, ``Xor``, ``Not``) into ``dest`` and return the
        result's length in bytes."""
        body: dict[str, Any] = {"namespace": namespace, "op": op, "dest": dest, "keys": list(keys)}
        return int(self._json({"Cache": {"BitOp": body}}, database)["length"])

    def cache_pfadd(
        self,
        namespace: str,
        key: str,
        elements: Sequence[bytes],
        database: str = "main",
    ) -> bool:
        """Add elements to a HyperLogLog; returns whether its estimate may have moved."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "elements": _byte_arrays(elements, "elements"),
        }
        return bool(self._json({"Cache": {"PfAdd": op}}, database)["changed"])

    def cache_pfcount(self, namespace: str, keys: Sequence[str], database: str = "main") -> int:
        """Estimated distinct elements; with several keys, of their union."""
        op: dict[str, Any] = {"namespace": namespace, "keys": list(keys)}
        return int(self._json({"Cache": {"PfCount": op}}, database)["count"])

    def cache_pfmerge(
        self,
        namespace: str,
        dest: str,
        sources: Sequence[str],
        database: str = "main",
    ) -> None:
        """Merge several HyperLogLogs into ``dest``, which is included as a source when it already
        exists."""
        op: dict[str, Any] = {"namespace": namespace, "dest": dest, "sources": list(sources)}
        self._json({"Cache": {"PfMerge": op}}, database)

    def cache_lmove(
        self,
        namespace: str,
        source: str,
        destination: str,
        from_: str,
        to: str,
        database: str = "main",
    ) -> Optional[bytes]:
        """Atomically move one element between list ends (``Left`` / ``Right``); ``None`` when
        ``source`` is empty."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "source": source,
            "destination": destination,
            "from": from_,
            "to": to,
        }
        return self._cache_value({"Cache": {"LMove": op}}, database)

    def cache_expire_at(
        self,
        namespace: str,
        key: str,
        at_ms: int,
        database: str = "main",
    ) -> dict[str, Any]:
        """Set the absolute instant (Unix epoch ms) a live key dies: ``{"updated", "deleted"}``. A
        deadline already passed deletes the key."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "at_ms": at_ms}
        return dict(self._json({"Cache": {"ExpireAt": op}}, database))

    def cache_stats(self, database: str = "main") -> dict[str, Any]:
        """Lookup hits and misses, the memory budget and the eviction policy of the node reached."""
        return dict(self._json({"Cache": "Stats"}, database))

    def cache_flush_database(self, database: str = "main") -> int:
        """Delete every cache key in ``database``, across every namespace, and return how many."""
        return int(self._json({"Cache": "FlushDatabase"}, database)["cleared"])

    def cache_append(self, namespace: str, key: str, value: bytes, database: str = "main") -> int:
        """Concatenate bytes onto a key (created when missing) and return the new length."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "value": _bytes(value, "value")}
        return int(self._json({"Cache": {"Append": op}}, database)["length"])

    def cache_get_del(self, namespace: str, key: str, database: str = "main") -> Optional[bytes]:
        """Read a key and delete it in one atomic step."""
        op: dict[str, Any] = {"namespace": namespace, "key": key}
        return self._cache_value({"Cache": {"GetDel": op}}, database)

    def cache_get_set(
        self,
        namespace: str,
        key: str,
        value: bytes,
        ttl_ms: Optional[int] = None,
        database: str = "main",
    ) -> Optional[bytes]:
        """Write a value and return the one it replaced. The old TTL is dropped."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "value": _bytes(value, "value"),
            "ttl_ms": ttl_ms,
        }
        return self._cache_value({"Cache": {"GetSet": op}}, database)

    def cache_get_ex(
        self,
        namespace: str,
        key: str,
        expiry: Any,
        database: str = "main",
    ) -> Optional[bytes]:
        """Read a key and change its expiry (see :class:`Expiry`) in the same atomic step."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "expiry": expiry}
        return self._cache_value({"Cache": {"GetEx": op}}, database)

    def cache_ltrim(
        self,
        namespace: str,
        key: str,
        start: int,
        stop: int,
        database: str = "main",
    ) -> dict[str, Any]:
        """Keep only the inclusive index range of a list: ``{"length", "removed"}``."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "start": start, "stop": stop}
        return dict(self._json({"Cache": {"LTrim": op}}, database))

    def cache_sunion(
        self,
        namespace: str,
        keys: Sequence[str],
        database: str = "main",
    ) -> list[bytes]:
        """Every member of every named set. A missing key is the empty set."""
        op: dict[str, Any] = {"namespace": namespace, "keys": list(keys)}
        return [bytes(v) for v in self._json({"Cache": {"SUnion": op}}, database)["members"]]

    def cache_sinter(
        self,
        namespace: str,
        keys: Sequence[str],
        database: str = "main",
    ) -> list[bytes]:
        """The members present in every named set."""
        op: dict[str, Any] = {"namespace": namespace, "keys": list(keys)}
        return [bytes(v) for v in self._json({"Cache": {"SInter": op}}, database)["members"]]

    def cache_sdiff(
        self,
        namespace: str,
        keys: Sequence[str],
        database: str = "main",
    ) -> list[bytes]:
        """The members of the first set that are in none of the rest."""
        op: dict[str, Any] = {"namespace": namespace, "keys": list(keys)}
        return [bytes(v) for v in self._json({"Cache": {"SDiff": op}}, database)["members"]]

    def cache_srandmember(
        self,
        namespace: str,
        key: str,
        count: Optional[int] = None,
        database: str = "main",
    ) -> list[bytes]:
        """Random members, without removing them. ``count`` ``None``: at most one; positive: up to that
        many distinct; negative: exactly that many, repeats allowed."""
        op: dict[str, Any] = {"namespace": namespace, "key": key, "count": count}
        return [bytes(v) for v in self._json({"Cache": {"SRandMember": op}}, database)["members"]]

    def cache_hincrby(
        self,
        namespace: str,
        key: str,
        field: bytes,
        by: int = 1,
        database: str = "main",
    ) -> int:
        """Add ``by`` to one hash field (ASCII decimal; a missing field starts at 0) and return the new
        value."""
        op: dict[str, Any] = {
            "namespace": namespace,
            "key": key,
            "field": _bytes(field, "field"),
            "by": by,
        }
        return int(self._json({"Cache": {"HIncrBy": op}}, database)["value"])

    def cache_pipeline(self, ops: Sequence[Any], database: str = "main") -> list[Any]:
        """Run cache operations in order in one round trip, each as if sent alone; a failing one does
        not stop the rest. Operations are in the server's wire form, e.g. ``{"Get": {"namespace": n,
        "key": k}}``; each result is ``{"ok": data}`` or ``{"error": text}``."""
        op: dict[str, Any] = {"ops": list(ops)}
        return list(self._json({"Cache": {"Pipeline": op}}, database)["results"] or [])

    def cache_transaction(self, ops: Sequence[Any], database: str = "main") -> list[Any]:
        """``cache_pipeline`` with no other writer interleaving. Every operation is checked before any
        runs; after that there is no rollback."""
        op: dict[str, Any] = {"ops": list(ops)}
        return list(self._json({"Cache": {"Transaction": op}}, database)["results"] or [])

    def cache_script_load(
        self,
        name: str,
        ops: Sequence[Any],
        database: str = "main",
    ) -> dict[str, Any]:
        """Store a script: operations run as one transaction, with ``$1``, ``$2``, ... replaced by its
        arguments."""
        op: dict[str, Any] = {"name": name, "ops": list(ops)}
        return dict(self._json({"Cache": {"ScriptLoad": op}}, database))

    def cache_script_run(
        self,
        name: str,
        args: Optional[Sequence[str]] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Run a stored script with ``args`` as one transaction: ``{"results", "ops"}``."""
        op: dict[str, Any] = {"name": name}
        if args is not None:
            op["args"] = list(args)
        return dict(self._json({"Cache": {"ScriptRun": op}}, database))

    def cache_hot_keys(self, limit: Optional[int] = None, database: str = "main") -> Any:
        """The most frequently addressed keys on the node. The server refuses this unless ``[cache]
        hot_keys`` is set, and the response is returned as is."""
        op: dict[str, Any] = {}
        if limit is not None:
            op["limit"] = limit
        return self._json({"Cache": {"HotKeys": op}}, database)

    def cache_purge_expired(self, database: str = "main") -> int:
        """Delete every expired cache key in ``database`` now and return how many."""
        return int(self._json({"Cache": "PurgeExpired"}, database)["purged"])

    def cache_set_namespace_limit(
        self,
        namespace: str,
        max_keys: Optional[int] = None,
        max_bytes: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Cap a namespace at ``max_keys`` live keys and ``max_bytes`` of values. Neither given removes
        the limit."""
        op: dict[str, Any] = {"namespace": namespace}
        if max_keys is not None:
            op["max_keys"] = max_keys
        if max_bytes is not None:
            op["max_bytes"] = max_bytes
        return dict(self._json({"Cache": {"SetNamespaceLimit": op}}, database))

    def cache_get_namespace_limit(self, namespace: str, database: str = "main") -> dict[str, Any]:
        """A namespace's limit and what it holds now."""
        op: dict[str, Any] = {"namespace": namespace}
        return dict(self._json({"Cache": {"GetNamespaceLimit": op}}, database))

    def cache_publish(self, channel: str, message: str, database: str = "main") -> int:
        """Append a message to a channel and return its id."""
        op: dict[str, Any] = {"channel": channel, "message": message}
        return int(self._json({"Cache": {"Publish": op}}, database)["id"])

    def cache_poll(
        self,
        channels: Sequence[str],
        after: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """The messages after id ``after`` on ``channels`` (a trailing ``*`` is a pattern):
        ``{"messages", "next"}``. Never blocks."""
        op: dict[str, Any] = {"channels": list(channels)}
        if after is not None:
            op["after"] = after
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Cache": {"Poll": op}}, database))

    # -- cache: geospatial (sorted-set backed) --

    def cache_geo_add(
        self,
        namespace: str,
        key: str,
        members: Sequence[tuple[Any, float, float]],
        database: str = "main",
    ) -> dict[str, Any]:
        """Place ``(member, lon, lat)`` triples on the globe, storing each as a
        geohash score. Re-adding a member moves it. Returns ``{"added",
        "updated"}``, as ``cache_zadd`` does. A longitude or latitude outside the
        Web Mercator bounds is refused and nothing is written."""
        items = list(members)
        if not items:
            raise TriCoreError("members must be a non-empty sequence of (member, lon, lat) triples")
        wire = []
        for m in items:
            if not isinstance(m, (tuple, list)) or len(m) != 3:
                raise TriCoreError("each member must be a (member, lon, lat) triple")
            wire.append({"member": _bytes(m[0], "member"),
                         "lon": _score(m[1], "lon"), "lat": _score(m[2], "lat")})
        return dict(self._json(
            {"Cache": {"GeoAdd": {"namespace": namespace, "key": key, "members": wire}}}, database))

    def cache_geo_pos(
        self, namespace: str, key: str, members: Sequence[Any], database: str = "main",
    ) -> list[Optional[GeoPosition]]:
        """Each member's position in order; ``None`` where the member is absent."""
        body = self._json(
            {"Cache": {"GeoPos": {"namespace": namespace, "key": key,
                                  "members": _byte_arrays(members, "members")}}}, database)
        out: list[Optional[GeoPosition]] = []
        for p in body.get("positions", []):
            out.append(GeoPosition(float(p["lon"]), float(p["lat"])) if isinstance(p, dict) else None)
        return out

    def cache_geo_dist(
        self, namespace: str, key: str, from_member: Any, to_member: Any, database: str = "main",
    ) -> Optional[float]:
        """Metres between two members, or ``None`` when either is absent."""
        body = self._json(
            {"Cache": {"GeoDist": {"namespace": namespace, "key": key,
                                   "from": _bytes(from_member, "from_member"),
                                   "to": _bytes(to_member, "to_member")}}}, database)
        d = body.get("distance_m")
        return float(d) if isinstance(d, (int, float)) else None

    def cache_geo_search(
        self,
        namespace: str,
        key: str,
        from_: dict[str, Any],
        within: dict[str, Any],
        farthest_first: bool = False,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> list[GeoHit]:
        """Members within a shape around a centre. Build ``from_`` with
        :meth:`Geo.member`/:meth:`Geo.point` and ``within`` with
        :meth:`Geo.radius`/:meth:`Geo.box`. Hits come nearest-first unless
        ``farthest_first`` is set; ``limit`` caps the count."""
        body = self._json(
            {"Cache": {"GeoSearch": {"namespace": namespace, "key": key, "from": from_,
                                     "within": within, "farthest_first": bool(farthest_first),
                                     "limit": limit}}}, database)
        return [GeoHit(bytes(m["member"]), float(m["distance_m"]), float(m["lon"]), float(m["lat"]))
                for m in body.get("members", [])]

    # -- cache: stream consumer groups --

    def cache_xgroup_create(
        self, namespace: str, key: str, group: str, start: str = "$", database: str = "main",
    ) -> dict[str, Any]:
        """Create a consumer group reading from ``start`` (an id, ``0`` for the
        whole stream, or ``$`` for only entries added after now). Returns
        ``{"created", "group", "last"}``."""
        body = self._json(
            {"Cache": {"XGroupCreate": {"namespace": namespace, "key": key,
                                        "group": group, "start": start}}}, database)
        return {"created": bool(body.get("created")), "group": body.get("group"),
                "last": body.get("last")}

    def cache_xreadgroup(
        self, namespace: str, key: str, group: str, consumer: str,
        count: Optional[int] = None, database: str = "main",
    ) -> list[StreamEntry]:
        """Deliver entries not yet handed to this group to ``consumer``; they stay
        pending until acknowledged with :meth:`cache_xack`."""
        return stream_entries(self._json(
            {"Cache": {"XReadGroup": {"namespace": namespace, "key": key, "group": group,
                                      "consumer": consumer, "count": count}}}, database))

    def cache_xack(
        self, namespace: str, key: str, group: str, ids: Sequence[str], database: str = "main",
    ) -> int:
        """Acknowledge delivered entries, removing them from the group's pending set."""
        return int(self._json(
            {"Cache": {"XAck": {"namespace": namespace, "key": key, "group": group,
                                "ids": list(ids)}}}, database)["acknowledged"])

    def cache_xpending(
        self, namespace: str, key: str, group: str, database: str = "main",
    ) -> dict[str, Any]:
        """The group's pending entries: ``{"group", "pending": [{"id", "consumer",
        "deliveries"}], "count"}``."""
        body = self._json(
            {"Cache": {"XPending": {"namespace": namespace, "key": key, "group": group}}}, database)
        return {"group": body.get("group"), "pending": list(body.get("pending", [])),
                "count": body.get("count")}
