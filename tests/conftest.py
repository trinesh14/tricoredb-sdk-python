from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any, Optional

import pytest
from _server import ServerProcess, find_server_binary

from tricoredb import TriCore


class ExternalServer:
    """An already-running server to test against instead of starting one, e.g.
    a TriCoreDB container: ``TRICORE_TEST_HOST`` (and optionally ``_PORT``,
    ``_USER``, ``_SECRET``)."""

    def __init__(self, host: str) -> None:
        self.host = host
        self.port = int(os.environ.get("TRICORE_TEST_PORT", "8427"))


def external_server() -> Optional[ExternalServer]:
    host = os.environ.get("TRICORE_TEST_HOST")
    return ExternalServer(host) if host else None


USER = os.environ.get("TRICORE_TEST_USER", "admin") if external_server() else "admin"
SECRET = os.environ.get("TRICORE_TEST_SECRET", "") if external_server() else "pw"


@pytest.fixture(scope="session")
def server_binary() -> str:
    binary = find_server_binary()
    if binary is None:
        pytest.skip("no tricore-server binary found; set TRICORE_SERVER_BIN to run live tests")
    return binary


@pytest.fixture(scope="session")
def server(request: pytest.FixtureRequest) -> Iterator[Any]:
    external = external_server()
    if external is not None:
        yield external
        return
    with ServerProcess(request.getfixturevalue("server_binary"), "sdk-python-tests") as s:
        yield s


@pytest.fixture
def db(server: Any) -> Iterator[TriCore]:
    conn = TriCore.connect(server.host, server.port, user=USER, secret=SECRET)
    try:
        yield conn
    finally:
        conn.close()
