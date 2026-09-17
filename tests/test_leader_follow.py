"""Following the leader: what the driver does with ``not_leader`` by default.

Two in-process peers stand in for a follower and a leader. A real follower's
refusal was applied nowhere, which is what makes sending the request again
safe.
"""

from __future__ import annotations

import socket
from typing import Any

import pytest
from _peers import EnvelopePeer
from test_leader_redirect import not_leader_envelope, ok_envelope

from tricoredb import NOT_LEADER, OUTCOME_UNKNOWN, Pool, TriCore, TriCoreError

FAST = {"leader_retry_delay": 0.001}


def test_a_refused_request_goes_to_the_leader_and_stays_there() -> None:
    with EnvelopePeer(lambda rid, n, body: ok_envelope(rid, {"served": "leader"})) as leader:
        hint = f"127.0.0.1:{leader.port}"
        with EnvelopePeer(lambda rid, n, body: not_leader_envelope(rid, hint)) as follower:
            db = TriCore.connect(port=follower.port, user="u", secret="s", **FAST)
            assert db.execute("INSERT INTO t VALUES (1)").data == {"Json": {"served": "leader"}}
            assert db.address == hint
            assert (follower.requests, leader.requests, leader.connections) == (1, 1, 1)
            db.execute("INSERT INTO t VALUES (2)")
            assert (follower.requests, leader.requests) == (1, 2)
            assert leader.auth_users == ["u"], "the new connection authenticated as the old one"
            assert leader.request_ids[0] == follower.request_ids[0], "the same request, not a new one"
            db.close()


def test_with_no_leader_named_the_driver_waits_and_asks_again() -> None:
    def reply(rid: str, n: int, body: Any) -> dict[str, Any]:
        return not_leader_envelope(rid, None) if n < 3 else ok_envelope(rid, {"ok": True})

    with EnvelopePeer(reply) as peer:
        db = TriCore.connect(port=peer.port, **FAST)
        db.execute("INSERT INTO t VALUES (1)")
        assert (peer.requests, peer.connections) == (3, 1)
        db.close()


def test_retries_are_bounded_and_reported() -> None:
    with EnvelopePeer(lambda rid, n, body: not_leader_envelope(rid, None)) as peer:
        db = TriCore.connect(port=peer.port, leader_retries=2, **FAST)
        with pytest.raises(TriCoreError) as ei:
            db.execute("INSERT INTO t VALUES (1)")
        assert ei.value.code == NOT_LEADER
        assert "sent it again 2 time(s)" in str(ei.value)
        assert peer.requests == 3
        db.close()


def test_an_unreachable_leader_leaves_the_connection_where_it_was() -> None:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    nowhere = f"127.0.0.1:{s.getsockname()[1]}"
    s.close()

    def reply(rid: str, n: int, body: Any) -> dict[str, Any]:
        return not_leader_envelope(rid, nowhere) if n == 1 else ok_envelope(rid, {"ok": True})

    with EnvelopePeer(reply) as peer:
        db = TriCore.connect(port=peer.port, **FAST)
        db.execute("INSERT INTO t VALUES (1)")
        assert peer.requests == 2
        assert db.address == f"127.0.0.1:{peer.port}"
        db.close()


def test_nothing_is_sent_again_inside_a_session_transaction() -> None:
    def reply(rid: str, n: int, body: Any) -> dict[str, Any]:
        return ok_envelope(rid, {"transaction": "began"}) if n == 1 else not_leader_envelope(rid, None)

    with EnvelopePeer(reply) as peer:
        db = TriCore.connect(port=peer.port, **FAST)
        db.begin()
        with pytest.raises(TriCoreError) as ei:
            db.execute("INSERT INTO t VALUES (1)")
        assert ei.value.code == NOT_LEADER
        assert peer.requests == 2
        db.close()


def test_outcome_unknown_is_never_sent_again() -> None:
    def reply(rid: str, n: int, body: Any) -> dict[str, Any]:
        env = not_leader_envelope(rid, None)
        env["diagnostics"]["error_code"] = OUTCOME_UNKNOWN
        return env

    with EnvelopePeer(reply) as peer:
        db = TriCore.connect(port=peer.port, **FAST)
        with pytest.raises(TriCoreError) as ei:
            db.execute("INSERT INTO t VALUES (1)")
        assert (ei.value.code, ei.value.is_redirect, peer.requests) == (OUTCOME_UNKNOWN, False, 1)
        db.close()


def test_pooled_connections_follow_the_leader() -> None:
    with EnvelopePeer(lambda rid, n, body: ok_envelope(rid, {"ok": True})) as leader:
        hint = f"127.0.0.1:{leader.port}"
        with EnvelopePeer(lambda rid, n, body: not_leader_envelope(rid, hint)) as follower:
            pool = Pool(port=follower.port, size=2, leader_retry_delay=0.001)
            for i in range(2):
                with pool.get() as db:
                    db.execute(f"INSERT INTO t VALUES ({i})")
            assert (follower.requests, leader.requests) == (1, 2)
            pool.close()
