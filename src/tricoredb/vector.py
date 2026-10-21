"""The vector model: fixed-dimension collections and similarity search."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any, Optional

from ._base import ClientBase
from .types import Page, SearchOptions, VectorHits


def _example(example: Any) -> Any:
    """A by-example search takes a stored vector's id, or a vector."""
    return example if isinstance(example, str) else [float(x) for x in example]


class VectorMixin(ClientBase):
    def vector_create_collection(
        self,
        collection: str,
        dimension: int,
        metric: str = "cosine",
        quantization: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """``metric`` is ``cosine``, ``dot``, ``l2``, ``l1`` or ``linf``;
        ``quantization`` is ``none``, ``int8`` or ``binary``. Both are validated by
        the server, which refuses by name."""
        op: dict[str, Any] = {"collection": collection, "dimension": dimension, "metric": metric}
        if quantization is not None:
            op["quantization"] = quantization
        return dict(self._json({"Vector": {"CreateCollection": op}}, database))

    def vector_drop_collection(self, collection: str, database: str = "main") -> None:
        self._json({"Vector": {"DropCollection": {"collection": collection}}}, database)

    def vector_list_collections(self, database: str = "main") -> list[str]:
        return list(self._json({"Vector": "ListCollections"}, database).get("collections") or [])

    def vector_describe_collection(self, collection: str, database: str = "main") -> dict[str, Any]:
        """Dimension, metric, quantization and stored count."""
        return dict(self._json({"Vector": {"DescribeCollection": {"collection": collection}}}, database))

    def vector_upsert(
        self,
        collection: str,
        id: str,
        vector: Iterable[float],
        metadata: Any = None,
        database: str = "main",
    ) -> str:
        """Store a vector, replacing any under ``id``. The dimension must match."""
        return str(self._json(
            {"Vector": {"Upsert": {"collection": collection, "id": id,
                                   "vector": [float(x) for x in vector],
                                   "metadata": metadata}}},
            database,
        ).get("id", ""))

    def vector_get(self, collection: str, id: str, database: str = "main") -> Optional[dict[str, Any]]:
        """``{"id", "vector", "metadata"}``, or ``None``. Always full ``f32`` precision."""
        result = self._json({"Vector": {"Get": {"collection": collection, "id": id}}}, database)
        return None if result is None else dict(result)

    def vector_delete(self, collection: str, id: str, database: str = "main") -> None:
        self._json({"Vector": {"Delete": {"collection": collection, "id": id}}}, database)

    def vector_search(
        self,
        collection: str,
        vector: Iterable[float],
        top_k: int = 10,
        filter: Optional[dict[str, Any]] = None,
        database: str = "main",
        options: Optional[SearchOptions | Mapping[str, Any]] = None,
    ) -> VectorHits:
        """Nearest neighbours, best first. ``filter`` is a flat object of
        top-level metadata field to required value (exact equality only).

        ``options`` holds the server's search options by their wire names
        (``using`` for a named vector, ``offset``, ``exact``, ``namespace``,
        ...); they need server 0.1.0-rc.3 or later."""
        op: dict[str, Any] = {"collection": collection, "vector": [float(x) for x in vector],
                              "top_k": top_k, "filter": filter}
        op.update(options or {})
        return VectorHits(self._json({"Vector": {"Search": op}}, database))

    def vector_list_vectors(
        self,
        collection: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        database: str = "main",
    ) -> Page:
        """One page of stored vectors, ordered by id."""
        body = self._json(
            {"Vector": {"ListVectors": {"collection": collection, "limit": limit, "offset": offset}}},
            database,
        )
        return Page(body.get("vectors") or [], body.get("total", 0), bool(body.get("truncated")))

    # -- vector: server 0.1.0-rc.3 and later --

    def vector_search_batch(
        self,
        collection: str,
        vectors: Sequence[Iterable[float]],
        top_k: int = 10,
        filter: Optional[dict[str, Any]] = None,
        min_score: Optional[float] = None,
        include_vectors: Optional[bool] = None,
        options: Optional[SearchOptions | Mapping[str, Any]] = None,
        database: str = "main",
    ) -> list[list[dict[str, Any]]]:
        """Several query vectors in one request: one hit list per query, in the
        order asked. ``options`` holds the server's search options by their
        wire names (``offset``, ``include_metadata``, ``exact``, ``using``,
        ``namespace``, ``explain``, ...)."""
        op: dict[str, Any] = {"collection": collection,
                              "vectors": [[float(x) for x in v] for v in vectors],
                              "top_k": top_k}
        if filter is not None:
            op["filter"] = filter
        if min_score is not None:
            op["min_score"] = min_score
        if include_vectors is not None:
            op["include_vectors"] = include_vectors
        op.update(options or {})
        return [list(hits) for hits in
                self._json({"Vector": {"SearchBatch": op}}, database).get("results") or []]

    def vector_search_by_examples(
        self,
        collection: str,
        positive: Sequence[Any],
        top_k: int = 10,
        negative: Optional[Sequence[Any]] = None,
        filter: Optional[dict[str, Any]] = None,
        min_score: Optional[float] = None,
        include_vectors: Optional[bool] = None,
        exclude_examples: Optional[bool] = None,
        options: Optional[Mapping[str, Any]] = None,
        database: str = "main",
    ) -> VectorHits:
        """Search with a query built from examples: the sum of the ``positive``
        ones minus the sum of the ``negative`` ones. An example is a stored
        vector's id or a vector. Examples named by id are left out of the
        results unless ``exclude_examples`` is false. ``options`` is as in
        :meth:`vector_search_batch`."""
        op: dict[str, Any] = {"collection": collection,
                              "positive": [_example(e) for e in positive],
                              "negative": [_example(e) for e in negative or []],
                              "top_k": top_k}
        if filter is not None:
            op["filter"] = filter
        if min_score is not None:
            op["min_score"] = min_score
        if include_vectors is not None:
            op["include_vectors"] = include_vectors
        if exclude_examples is not None:
            op["exclude_examples"] = exclude_examples
        op.update(options or {})
        return VectorHits(self._json({"Vector": {"SearchByExamples": op}}, database))

    def vector_embed(
        self,
        texts: Sequence[str],
        dimension: int,
        database: str = "main",
    ) -> dict[str, Any]:
        """Embed texts with the server's built-in embedder (feature hashing: lexical, no model).
        Nothing is stored."""
        op: dict[str, Any] = {"texts": list(texts), "dimension": dimension}
        return dict(self._json({"Vector": {"Embed": op}}, database))

    def vector_upsert_text(
        self,
        collection: str,
        items: Sequence[Mapping[str, Any]],
        database: str = "main",
    ) -> int:
        """Embed each ``{"id", "text", "metadata"}`` item at the collection's dimension and upsert them
        as one atomic batch. Returns how many."""
        op: dict[str, Any] = {"collection": collection, "items": [dict(i) for i in items]}
        return int(self._json({"Vector": {"UpsertText": op}}, database)["upserted"])

    def vector_set_alias(
        self,
        alias: str,
        collection: Optional[str] = None,
        database: str = "main",
    ) -> None:
        """Point an alias at a collection; ``collection`` ``None`` removes it."""
        op: dict[str, Any] = {"alias": alias}
        if collection is not None:
            op["collection"] = collection
        self._json({"Vector": {"SetAlias": op}}, database)

    def vector_list_aliases(self, database: str = "main") -> list[Any]:
        """Every alias and the collection it names."""
        return list(self._json({"Vector": "ListAliases"}, database)["aliases"] or [])

    def vector_add_named_vector(
        self,
        collection: str,
        name: str,
        dimension: int,
        metric: str = "cosine",
        database: str = "main",
    ) -> None:
        """Declare a second vector per item, with its own dimension and metric, searched with
        ``using``."""
        op: dict[str, Any] = {
            "collection": collection,
            "name": name,
            "dimension": dimension,
            "metric": metric,
        }
        self._json({"Vector": {"AddNamedVector": op}}, database)

    def vector_upsert_named(
        self,
        collection: str,
        id: str,
        vectors: Mapping[str, Iterable[float]],
        metadata: Optional[Any] = None,
        database: str = "main",
    ) -> str:
        """Write an item's vectors by name (``default`` is the collection's own) and return its id."""
        op: dict[str, Any] = {
            "collection": collection,
            "id": id,
            "vectors": {k: [float(x) for x in v] for k, v in vectors.items()},
        }
        if metadata is not None:
            op["metadata"] = metadata
        return str(self._json({"Vector": {"UpsertNamed": op}}, database)["id"])

    def vector_upsert_many(
        self,
        collection: str,
        items: Sequence[Mapping[str, Any]],
        database: str = "main",
    ) -> int:
        """Write many ``{"id", "vector", "metadata"}`` items as one atomic batch and return how many. A
        repeated id is refused."""
        op: dict[str, Any] = {"collection": collection, "items": [
            {"id": i["id"], "vector": [float(x) for x in i["vector"]], "metadata": i.get("metadata")}
            for i in items]}
        return int(self._json({"Vector": {"UpsertMany": op}}, database)["upserted"])

    def vector_delete_many(
        self,
        collection: str,
        ids: Sequence[str],
        database: str = "main",
    ) -> int:
        """Delete many vectors by id as one atomic batch and return how many were present."""
        op: dict[str, Any] = {"collection": collection, "ids": list(ids)}
        return int(self._json({"Vector": {"DeleteMany": op}}, database)["deleted"])

    def vector_delete_by_filter(self, collection: str, filter: Any, database: str = "main") -> int:
        """Delete every vector whose metadata matches ``filter`` and return how many. An empty filter
        is refused."""
        op: dict[str, Any] = {"collection": collection, "filter": filter}
        return int(self._json({"Vector": {"DeleteByFilter": op}}, database)["deleted"])

    def vector_update_by_filter(
        self,
        collection: str,
        filter: Any,
        set: Mapping[str, Any],
        database: str = "main",
    ) -> int:
        """Merge ``set`` into the metadata of every vector matching ``filter`` and return how many."""
        op: dict[str, Any] = {"collection": collection, "filter": filter, "set": dict(set)}
        return int(self._json({"Vector": {"UpdateByFilter": op}}, database)["updated"])

    def vector_count(
        self,
        collection: str,
        filter: Optional[Any] = None,
        database: str = "main",
    ) -> int:
        """How many vectors a collection holds or, with a ``filter``, how many match it. An exact
        count."""
        op: dict[str, Any] = {"collection": collection}
        if filter is not None:
            op["filter"] = filter
        return int(self._json({"Vector": {"Count": op}}, database)["count"])

    def vector_list_partitions(
        self,
        collection: str,
        field: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Each distinct value of ``field`` (``_namespace``, the default, or ``_tenant``) with its
        vector count."""
        op: dict[str, Any] = {"collection": collection}
        if field is not None:
            op["field"] = field
        return dict(self._json({"Vector": {"ListPartitions": op}}, database))

    def vector_rename_collection(
        self,
        collection: str,
        to: str,
        database: str = "main",
    ) -> dict[str, Any]:
        """Rename a collection with every vector in it. Refused when ``to`` exists."""
        op: dict[str, Any] = {"collection": collection, "to": to}
        return dict(self._json({"Vector": {"RenameCollection": op}}, database))

    def vector_rebuild_index(self, collection: str, database: str = "main") -> dict[str, Any]:
        """Rebuild the collection's ANN index from its stored vectors and persist it."""
        op: dict[str, Any] = {"collection": collection}
        return dict(self._json({"Vector": {"RebuildIndex": op}}, database))

    def vector_index_stats(self, collection: str, database: str = "main") -> dict[str, Any]:
        """The shape of the collection's ANN index."""
        op: dict[str, Any] = {"collection": collection}
        return dict(self._json({"Vector": {"IndexStats": op}}, database))

    def vector_measure_recall(
        self,
        collection: str,
        sample: Optional[int] = None,
        top_k: Optional[int] = None,
        ef_search: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Measure the ANN index's recall."""
        op: dict[str, Any] = {"collection": collection}
        if sample is not None:
            op["sample"] = sample
        if top_k is not None:
            op["top_k"] = top_k
        if ef_search is not None:
            op["ef_search"] = ef_search
        return dict(self._json({"Vector": {"MeasureRecall": op}}, database))

    def vector_search_multi(
        self,
        collection: str,
        vectors: Sequence[Iterable[float]],
        top_k: int,
        fusion: Optional[str] = None,
        filter: Optional[Any] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Search with several query vectors and return one fused ranking (``rrf`` by default, or
        ``max``, ``mean``)."""
        op: dict[str, Any] = {
            "collection": collection,
            "vectors": [[float(x) for x in v] for v in vectors],
            "top_k": top_k,
        }
        if fusion is not None:
            op["fusion"] = fusion
        if filter is not None:
            op["filter"] = filter
        return dict(self._json({"Vector": {"SearchMulti": op}}, database))

    def vector_set_collection_config(
        self,
        collection: str,
        normalize: Optional[bool] = None,
        m: Optional[int] = None,
        ef_construction: Optional[int] = None,
        multi_tenant: Optional[bool] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Change a collection's configuration. ``normalize`` can only change on an empty collection;
        ``m`` and ``ef_construction`` force an index rebuild."""
        op: dict[str, Any] = {"collection": collection}
        if normalize is not None:
            op["normalize"] = normalize
        if m is not None:
            op["m"] = m
        if ef_construction is not None:
            op["ef_construction"] = ef_construction
        if multi_tenant is not None:
            op["multi_tenant"] = multi_tenant
        return dict(self._json({"Vector": {"SetCollectionConfig": op}}, database))

    def vector_copy_collection(self, collection: str, to: str, database: str = "main") -> int:
        """Copy a collection, configuration and vectors, to a new name and return how many vectors."""
        op: dict[str, Any] = {"collection": collection, "to": to}
        return int(self._json({"Vector": {"CopyCollection": op}}, database)["copied"])
