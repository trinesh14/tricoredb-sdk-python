"""The request funnel shared by every data-model mixin."""

from __future__ import annotations

from typing import Any, Optional

from .errors import ProtocolError, TriCoreError
from .types import Response, kind


class ClientBase:
    """Payload unwrapping on top of :meth:`request`.

    A payload arm the caller did not ask for raises ``ProtocolError`` rather
    than reading as an empty result.
    """

    #: The open document or graph transaction, or ``None``. While it is set,
    #: every request on this connection carries it as ``options.txn`` and so
    #: runs inside that transaction. ``doc_begin_transaction`` and
    #: ``graph_begin_transaction`` set it; the matching commit and rollback
    #: clear it.
    txn: Optional[str] = None

    def request(self, op: dict[str, Any], database: str = "main") -> Response:
        raise NotImplementedError

    def _refuse_second_txn(self) -> None:
        """``txn`` holds one transaction at a time; a second begin would lose track of the first."""
        if self.txn is None:
            return
        err = TriCoreError(
            f"transaction `{self.txn}` is already open on this connection; commit it or roll "
            "it back first, or set `txn = None` to leave it open and begin another"
        )
        err.not_sent = True
        raise err

    def _end_txn(self, op: dict[str, Any], database: str) -> Any:
        """Send a rollback. Whatever the server answers, the transaction is over here."""
        try:
            body = self._json(op, database)
        except BaseException as e:
            if not getattr(e, "not_sent", False):
                self.txn = None
            raise
        self.txn = None
        return body

    def _json(self, op: dict[str, Any], database: str) -> Any:
        data = self.request(op, database).data
        if isinstance(data, dict) and "Json" in data:
            return data["Json"]
        raise ProtocolError(f"expected Json, got {kind(data)}")

    def _documents(self, op: dict[str, Any], database: str) -> list[Any]:
        data = self.request(op, database).data
        if isinstance(data, dict) and "Documents" in data:
            return list(data["Documents"] or [])
        raise ProtocolError(f"expected Documents, got {kind(data)}")

    def _cache_value(self, op: dict[str, Any], database: str) -> Optional[bytes]:
        """``CacheValue``: bytes, or ``None`` on a miss (presence, not truthiness)."""
        data = self.request(op, database).data
        if isinstance(data, dict) and "CacheValue" in data:
            v = data["CacheValue"]
            return None if v is None else bytes(v)
        raise ProtocolError(f"expected CacheValue, got {kind(data)}")

    def _cache_values(self, op: dict[str, Any], database: str) -> list[Optional[bytes]]:
        """``CacheValues``: one entry per position, ``None`` where there is no value."""
        data = self.request(op, database).data
        if isinstance(data, dict) and "CacheValues" in data:
            return [None if v is None else bytes(v) for v in data["CacheValues"] or []]
        raise ProtocolError(f"expected CacheValues, got {kind(data)}")
