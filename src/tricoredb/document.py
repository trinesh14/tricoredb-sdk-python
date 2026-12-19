"""The document model: collections, filters, indexes, aggregation."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Optional, Union

from ._base import ClientBase


class Filter:
    """Builders for a document filter.

    ``field`` takes dot notation and a missing path never matches (``ne``
    included). These cover the server's full predicate vocabulary, including
    boolean composition (``and_``/``or_``/``not_``), regular expressions and the
    geospatial predicates.
    """

    @staticmethod
    def all() -> Any:
        return "All"

    @staticmethod
    def eq(field: str, value: Any) -> dict[str, Any]:
        return {"Eq": {"field": field, "value": value}}

    @staticmethod
    def ne(field: str, value: Any) -> dict[str, Any]:
        return {"Ne": {"field": field, "value": value}}

    @staticmethod
    def gt(field: str, value: Any) -> dict[str, Any]:
        return {"Gt": {"field": field, "value": value}}

    @staticmethod
    def gte(field: str, value: Any) -> dict[str, Any]:
        return {"Gte": {"field": field, "value": value}}

    @staticmethod
    def lt(field: str, value: Any) -> dict[str, Any]:
        return {"Lt": {"field": field, "value": value}}

    @staticmethod
    def lte(field: str, value: Any) -> dict[str, Any]:
        return {"Lte": {"field": field, "value": value}}

    @staticmethod
    def in_(field: str, values: Any) -> dict[str, Any]:
        return {"In": {"field": field, "values": list(values)}}

    @staticmethod
    def nin(field: str, values: Any) -> dict[str, Any]:
        """``field`` equals none of ``values``."""
        return {"Nin": {"field": field, "values": list(values)}}

    @staticmethod
    def contains(field: str, value: Any) -> dict[str, Any]:
        """Substring of a string field, or membership in an array field."""
        return {"Contains": {"field": field, "value": value}}

    @staticmethod
    def contains_all(field: str, values: Any) -> dict[str, Any]:
        """An array ``field`` contains every one of ``values``."""
        return {"ContainsAll": {"field": field, "values": list(values)}}

    @staticmethod
    def exists(field: str, exists: bool = True) -> dict[str, Any]:
        """``field`` is present (or, with ``False``, absent)."""
        return {"Exists": {"field": field, "exists": bool(exists)}}

    @staticmethod
    def regex(field: str, pattern: str, case_insensitive: bool = False) -> dict[str, Any]:
        """``field`` matches a regular expression."""
        return {"Regex": {"field": field, "pattern": pattern, "case_insensitive": bool(case_insensitive)}}

    @staticmethod
    def prefix(field: str, prefix: str, case_insensitive: bool = False) -> dict[str, Any]:
        """``field`` is a string starting with ``prefix``."""
        return {"Prefix": {"field": field, "prefix": prefix, "case_insensitive": bool(case_insensitive)}}

    @staticmethod
    def text(field: str, query: str, match_all: bool = False) -> dict[str, Any]:
        """A full-text match; ``match_all`` requires every term rather than any."""
        return {"Text": {"field": field, "query": query, "match_all": bool(match_all)}}

    @staticmethod
    def elem_match(field: str, filter: Any) -> dict[str, Any]:
        """An array ``field`` has an element matching ``filter``."""
        return {"ElemMatch": {"field": field, "filter": filter}}

    @staticmethod
    def size(field: str, size: int) -> dict[str, Any]:
        """An array ``field`` has exactly ``size`` elements."""
        return {"Size": {"field": field, "size": size}}

    @staticmethod
    def type(field: str, types: Sequence[str]) -> dict[str, Any]:
        """``field`` has one of the given JSON types (``String``, ``Number``,
        ``Integer``, ``Boolean``, ``Object``, ``Array``, ``Null``)."""
        return {"Type": {"field": field, "types": list(types)}}

    @staticmethod
    def geo_box(field: str, min: Sequence[float], max: Sequence[float]) -> dict[str, Any]:
        """A ``[lon, lat]`` ``field`` inside the box with the given corners."""
        return {"GeoBox": {"field": field, "min": [min[0], min[1]], "max": [max[0], max[1]]}}

    @staticmethod
    def geo_near(field: str, center: Sequence[float], radius_m: float) -> dict[str, Any]:
        """A ``[lon, lat]`` ``field`` within ``radius_m`` metres of ``center``."""
        return {"GeoNear": {"field": field, "center": [center[0], center[1]], "radius_m": radius_m}}

    @staticmethod
    def collated(collation: Mapping[str, Any], filter: Any) -> dict[str, Any]:
        """Apply ``filter`` under a collation, e.g.
        ``{"case_insensitive": True}`` or ``{"numeric": True}``."""
        return {"Collated": {"collation": dict(collation), "filter": filter}}

    @staticmethod
    def and_(*filters: Any) -> dict[str, Any]:
        """Every sub-filter must match. No arguments matches everything."""
        return {"And": list(filters)}

    @staticmethod
    def or_(*filters: Any) -> dict[str, Any]:
        """At least one sub-filter must match."""
        return {"Or": list(filters)}

    @staticmethod
    def not_(filter: Any) -> dict[str, Any]:
        """The sub-filter must not match."""
        return {"Not": filter}


class GroupBy:
    """The key half of an aggregation ``$group``."""

    @staticmethod
    def field(path: str) -> dict[str, Any]:
        """Group by a path; a document missing it groups under ``null``."""
        return {"Field": path}

    @staticmethod
    def constant(value: Any) -> dict[str, Any]:
        """One group for the whole collection."""
        return {"Constant": value}


class Acc:
    """Accumulators for ``$group``. Documents missing the field are ignored."""

    @staticmethod
    def sum(field: str) -> dict[str, Any]:
        return {"Sum": field}

    @staticmethod
    def avg(field: str) -> dict[str, Any]:
        return {"Avg": field}

    @staticmethod
    def min(field: str) -> dict[str, Any]:
        return {"Min": field}

    @staticmethod
    def max(field: str) -> dict[str, Any]:
        return {"Max": field}

    @staticmethod
    def count() -> Any:
        return "Count"


SortKey = Union[str, "tuple[str, bool]", "dict[str, Any]"]


class Stage:
    """Builders for one aggregation stage. Stages run strictly in order."""

    @staticmethod
    def match(filter: Any) -> dict[str, Any]:
        return {"Match": filter}

    @staticmethod
    def group(by: Any, accumulators: Optional[list[Any]] = None) -> dict[str, Any]:
        """``by`` is a ``GroupBy``; each accumulator comes from :meth:`Stage.acc`."""
        return {"Group": {"by": by, "accumulators": list(accumulators or [])}}

    @staticmethod
    def acc(output: str, op: Any) -> dict[str, Any]:
        """One accumulator writing into ``output`` (which must not be ``_id``)."""
        return {"output": output, "op": op}

    @staticmethod
    def sort(*keys: SortKey) -> dict[str, Any]:
        """Each key is ``"field"`` (ascending) or ``("field", descending)``."""
        out: list[Any] = []
        for k in keys:
            if isinstance(k, str):
                out.append({"field": k, "descending": False})
            elif isinstance(k, dict):
                out.append(k)
            else:
                name, descending = k
                out.append({"field": name, "descending": bool(descending)})
        return {"Sort": out}

    @staticmethod
    def skip(n: int) -> dict[str, Any]:
        return {"Skip": n}

    @staticmethod
    def limit(n: int) -> dict[str, Any]:
        return {"Limit": n}

    @staticmethod
    def project(fields: Any, include: bool = True) -> dict[str, Any]:
        """Keep or drop top-level fields. Nested projection is refused."""
        return {"Project": {"fields": list(fields), "include": include}}

    @staticmethod
    def count(field: str) -> dict[str, Any]:
        """Replace the stream with one document holding the input count."""
        return {"Count": {"field": field}}

    @staticmethod
    def set(fields: Mapping[str, Any]) -> dict[str, Any]:
        """Set or compute top-level fields; an expression reads the document as
        it entered the stage."""
        return {"Set": dict(fields)}

    @staticmethod
    def unwind(field: str) -> dict[str, Any]:
        """Emit one document per element of the array at ``field``."""
        return {"Unwind": field}

    @staticmethod
    def unset(fields: Sequence[str]) -> dict[str, Any]:
        """Drop the named top-level fields."""
        return {"Unset": list(fields)}

    @staticmethod
    def replace_root(field: str) -> dict[str, Any]:
        """Promote the sub-document at ``field`` to be the whole document."""
        return {"ReplaceRoot": field}

    @staticmethod
    def bucket(
        group_by: str,
        boundaries: Sequence[Any],
        default: Any = None,
        output: Optional[list[Any]] = None,
    ) -> dict[str, Any]:
        """Group documents into ranges of ``group_by`` by ``boundaries``;
        ``output`` accumulators come from :meth:`Stage.acc` (default: a count)."""
        return {"Bucket": {"group_by": group_by, "boundaries": list(boundaries),
                           "default": default, "output": list(output or [])}}

    @staticmethod
    def lookup(from_: str, local_field: str, foreign_field: str, as_: str) -> dict[str, Any]:
        """Left-join ``from_``, adding each document an array ``as_`` of the matching documents."""
        return {"Lookup": {"from": from_, "local_field": local_field,
                           "foreign_field": foreign_field, "as": as_}}

    @staticmethod
    def facet(branches: Mapping[str, Sequence[Any]]) -> dict[str, Any]:
        """Run several sub-pipelines over the same input; each named branch is an
        array in the output."""
        return {"Facet": {name: list(stages) for name, stages in branches.items()}}

    @staticmethod
    def graph_lookup(
        from_: str,
        start_with: str,
        connect_from_field: str,
        connect_to_field: str,
        as_: str,
        max_depth: Optional[int] = None,
        depth_field: Optional[str] = None,
        restrict_search_with_match: Any = None,
    ) -> dict[str, Any]:
        """Recursive join: follow ``connect_from_field`` -> ``connect_to_field``
        from ``start_with``, into array ``as_``."""
        return {"GraphLookup": {"from": from_, "start_with": start_with,
                                "connect_from_field": connect_from_field,
                                "connect_to_field": connect_to_field, "as": as_,
                                "max_depth": max_depth, "depth_field": depth_field,
                                "restrict_search_with_match": restrict_search_with_match}}


class Bulk:
    """Builders for the items of ``doc_bulk_write``.

    The items apply in order as one atomic batch, and a later item sees the
    effect of an earlier one. ``expected_version`` needs a versioned collection.
    """

    @staticmethod
    def insert(document: dict[str, Any], id: Optional[str] = None) -> dict[str, Any]:
        """Insert a document; the id is generated when omitted."""
        return {"Insert": {"id": id, "document": document}}

    @staticmethod
    def update_one(
        id: str,
        set: Optional[dict[str, Any]] = None,
        inc: Optional[dict[str, Any]] = None,
        upsert: bool = False,
        expected_version: Optional[int] = None,
    ) -> dict[str, Any]:
        return {"UpdateOne": {"id": id, "update": _document_update(set, inc), "upsert": upsert,
                              "expected_version": expected_version}}

    @staticmethod
    def replace(
        id: str,
        document: dict[str, Any],
        upsert: bool = False,
        expected_version: Optional[int] = None,
    ) -> dict[str, Any]:
        """Swap a document's whole body."""
        return {"Replace": {"id": id, "document": document, "upsert": upsert,
                            "expected_version": expected_version}}

    @staticmethod
    def delete(id: str, expected_version: Optional[int] = None) -> dict[str, Any]:
        return {"Delete": {"id": id, "expected_version": expected_version}}


def _document_update(
    set_: Optional[dict[str, Any]], inc: Optional[dict[str, Any]]
) -> dict[str, Any]:
    update: dict[str, Any] = {}
    if set_:
        update["set"] = set_
    if inc:
        update["inc"] = inc
    return update


class DocumentMixin(ClientBase):
    def doc_create_collection(self, collection: str, database: str = "main") -> None:
        self._json({"Document": {"CreateCollection": {"collection": collection}}}, database)

    def doc_drop_collection(self, collection: str, database: str = "main") -> None:
        self._json({"Document": {"DropCollection": {"collection": collection}}}, database)

    def doc_list_collections(self, database: str = "main") -> list[str]:
        return list(self._json({"Document": "ListCollections"}, database).get("collections") or [])

    def doc_insert(
        self,
        collection: str,
        document: dict[str, Any],
        id: Optional[str] = None,
        database: str = "main",
    ) -> str:
        """Insert and return the id (generated when omitted). Not an upsert."""
        body = self._json(
            {"Document": {"Insert": {"collection": collection, "id": id, "document": document}}},
            database,
        )
        return str(body.get("id", ""))

    def doc_get(self, collection: str, id: str, database: str = "main") -> Optional[dict[str, Any]]:
        """The document, or ``None`` when no document has that id."""
        docs = self._documents({"Document": {"Get": {"collection": collection, "id": id}}}, database)
        return docs[0] if docs else None

    def doc_find(
        self,
        collection: str,
        filter: Any = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> list[dict[str, Any]]:
        """Documents matching ``filter`` (see :class:`Filter`). ``None`` matches all."""
        return self._documents(
            {"Document": {"Find": {"collection": collection,
                                   "filter": Filter.all() if filter is None else filter,
                                   "limit": limit}}},
            database,
        )

    def doc_aggregate(
        self, collection: str, pipeline: list[Any], database: str = "main"
    ) -> list[dict[str, Any]]:
        """Run an aggregation pipeline (see :class:`Stage`). Read-only."""
        return self._documents(
            {"Document": {"Aggregate": {"collection": collection, "pipeline": pipeline}}},
            database,
        )

    def doc_update(
        self, collection: str, id: str, set: dict[str, Any], database: str = "main"
    ) -> None:
        """Set fields (dot paths allowed) on an existing document. Not an upsert."""
        self._json(
            {"Document": {"Update": {"collection": collection, "id": id, "set": set}}},
            database,
        )

    def doc_update_one(
        self,
        collection: str,
        id: str,
        set: Optional[dict[str, Any]] = None,
        inc: Optional[dict[str, Any]] = None,
        upsert: bool = False,
        database: str = "main",
    ) -> dict[str, Any]:
        """Apply ``set`` then ``inc`` to one document. ``inc`` never coerces."""
        return dict(self._json(
            {"Document": {"UpdateOne": {"collection": collection, "id": id,
                                        "update": _document_update(set, inc),
                                        "upsert": upsert}}},
            database,
        ))

    def doc_update_many(
        self,
        collection: str,
        filter: Any,
        set: Optional[dict[str, Any]] = None,
        inc: Optional[dict[str, Any]] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Apply ``set``/``inc`` to every match. Returns ``{"matched", "modified"}``."""
        return dict(self._json(
            {"Document": {"UpdateMany": {"collection": collection, "filter": filter,
                                         "update": _document_update(set, inc)}}},
            database,
        ))

    def doc_delete(self, collection: str, id: str, database: str = "main") -> None:
        self._json({"Document": {"Delete": {"collection": collection, "id": id}}}, database)

    def doc_create_index(
        self,
        collection: str,
        index_name: str,
        field: str,
        unique: bool = False,
        database: str = "main",
    ) -> None:
        """Index a top-level field. Only a top-level ``Filter.eq`` uses an index."""
        self._json(
            {"Document": {"CreateIndex": {"collection": collection, "index_name": index_name,
                                          "field": field, "unique": unique}}},
            database,
        )

    def doc_drop_index(self, collection: str, index_name: str, database: str = "main") -> None:
        self._json(
            {"Document": {"DropIndex": {"collection": collection, "index_name": index_name}}},
            database,
        )

    def doc_list_indexes(self, collection: str, database: str = "main") -> list[dict[str, Any]]:
        body = self._json({"Document": {"ListIndexes": {"collection": collection}}}, database)
        return list(body.get("indexes") or [])

    def doc_analyze(self, collection: str, database: str = "main") -> dict[str, Any]:
        """Approximate statistics the optimizer uses."""
        return dict(self._json({"Document": {"Analyze": {"collection": collection}}}, database))

    # -- document: server 0.1.0-rc.3 and later --

    def doc_begin_transaction(self, serializable: bool = False, database: str = "main") -> str:
        """Open a document transaction and make it this connection's ``txn``.

        Every later request reads and writes inside it until it is committed
        or rolled back. Snapshot isolation, or with ``serializable`` its reads
        are validated at commit. Returns the transaction id."""
        self._refuse_second_txn()
        txn = str(self._json(
            {"Document": {"BeginTransaction": {"serializable": serializable}}}, database)["txn"])
        self.txn = txn
        return txn

    def doc_commit_transaction(self, database: str = "main") -> dict[str, Any]:
        """Commit this connection's ``txn``: every write lands as one batch, or
        a conflict is raised and nothing lands. After a refusal the transaction
        is still open on the server; roll it back. Returns ``{"committed", "writes"}``."""
        body = dict(self._json({"Document": "CommitTransaction"}, database))
        self.txn = None
        return body

    def doc_rollback_transaction(self, database: str = "main") -> None:
        """Discard this connection's ``txn``."""
        self._end_txn({"Document": "RollbackTransaction"}, database)

    def doc_replace(
        self,
        collection: str,
        id: str,
        document: Any,
        upsert: Optional[bool] = None,
        return_: Optional[str] = None,
        expected_version: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Swap a document's whole body: anything not in ``document`` is gone. ``return_`` is
        ``"Before"`` or ``"After"`` to get the document back; ``expected_version`` needs a versioned
        collection."""
        op: dict[str, Any] = {"collection": collection, "id": id, "document": document}
        if upsert is not None:
            op["upsert"] = upsert
        if return_ is not None:
            op["return"] = return_
        if expected_version is not None:
            op["expected_version"] = expected_version
        return dict(self._json({"Document": {"Replace": op}}, database))

    def doc_insert_many(
        self,
        collection: str,
        documents: Sequence[Any],
        database: str = "main",
    ) -> list[Any]:
        """Insert several documents as one atomic batch and return their ids in order."""
        op: dict[str, Any] = {"collection": collection, "documents": list(documents)}
        return list(self._json({"Document": {"InsertMany": op}}, database)["ids"] or [])

    def doc_delete_many(self, collection: str, filter: Any, database: str = "main") -> int:
        """Delete every document matching ``filter`` and return how many."""
        op: dict[str, Any] = {"collection": collection, "filter": filter}
        return int(self._json({"Document": {"DeleteMany": op}}, database)["deleted"])

    def doc_rename_collection(
        self,
        collection: str,
        to: str,
        database: str = "main",
    ) -> dict[str, Any]:
        """Move a collection, its documents and its indexes to a new name. Refused when ``to`` exists."""
        op: dict[str, Any] = {"collection": collection, "to": to}
        return dict(self._json({"Document": {"RenameCollection": op}}, database))

    def doc_purge_expired(self, collection: str, database: str = "main") -> dict[str, Any]:
        """Delete the documents a TTL index says have expired, now: ``{"purged", "more"}``."""
        op: dict[str, Any] = {"collection": collection}
        return dict(self._json({"Document": {"PurgeExpired": op}}, database))

    def doc_explain(
        self,
        collection: str,
        filter: Any = None,
        limit: Optional[int] = None,
        sort: Optional[Sequence[Any]] = None,
        skip: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Run a find and describe how it ran instead of returning its documents.
        ``None`` matches all; ``sort`` holds ``{"field", "descending"}`` keys."""
        op: dict[str, Any] = {"collection": collection,
                              "filter": Filter.all() if filter is None else filter}
        if limit is not None:
            op["limit"] = limit
        if sort is not None:
            op["sort"] = list(sort)
        if skip is not None:
            op["skip"] = skip
        return dict(self._json({"Document": {"Explain": op}}, database))

    def doc_rebuild_index(
        self,
        collection: str,
        index_name: str,
        database: str = "main",
    ) -> dict[str, Any]:
        """Rebuild one index from the stored documents."""
        op: dict[str, Any] = {"collection": collection, "index_name": index_name}
        return dict(self._json({"Document": {"RebuildIndex": op}}, database))

    def doc_set_collection_options(
        self,
        collection: str,
        options: Mapping[str, Any],
        database: str = "main",
    ) -> dict[str, Any]:
        """Set a collection's options (``schema``, ``defaults``, ``versioned``), replacing any it had.
        Refused when an existing document would break the new schema."""
        op: dict[str, Any] = {"collection": collection, "options": dict(options)}
        return dict(self._json({"Document": {"SetCollectionOptions": op}}, database))

    def doc_get_collection_options(self, collection: str, database: str = "main") -> dict[str, Any]:
        """A collection's options: ``schema``, ``defaults`` and ``versioned``."""
        op: dict[str, Any] = {"collection": collection}
        return dict(self._json({"Document": {"GetCollectionOptions": op}}, database)["options"] or {})

    def doc_bulk_write(
        self,
        collection: str,
        ops: Sequence[Any],
        database: str = "main",
    ) -> dict[str, Any]:
        """Many inserts, updates, replaces and deletes on one collection (see :class:`Bulk`), applied
        in order as one atomic batch."""
        op: dict[str, Any] = {"collection": collection, "ops": list(ops)}
        return dict(self._json({"Document": {"BulkWrite": op}}, database))
