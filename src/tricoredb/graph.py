"""The graph model: nodes, edges, traversal, paths and a read-only Cypher subset."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Optional

from ._base import ClientBase
from .types import CypherRows, GraphPath, Page, Traversal


class GraphMixin(ClientBase):
    def graph_create(self, graph: str, database: str = "main") -> None:
        self._json({"Graph": {"CreateGraph": {"graph": graph}}}, database)

    def graph_drop(self, graph: str, database: str = "main") -> None:
        self._json({"Graph": {"DropGraph": {"graph": graph}}}, database)

    def graph_list(self, database: str = "main") -> list[str]:
        return list(self._json({"Graph": "ListGraphs"}, database).get("graphs") or [])

    def graph_add_node(
        self,
        graph: str,
        id: str,
        labels: Optional[list[str]] = None,
        properties: Any = None,
        database: str = "main",
    ) -> str:
        return str(self._json(
            {"Graph": {"AddNode": {"graph": graph, "id": id, "labels": list(labels or []),
                                   "properties": properties}}},
            database,
        ).get("id", ""))

    def graph_get_node(self, graph: str, id: str, database: str = "main") -> Optional[dict[str, Any]]:
        """``{"id", "labels", "properties"}``, or ``None``."""
        result = self._json({"Graph": {"GetNode": {"graph": graph, "id": id}}}, database)
        return None if result is None else dict(result)

    def graph_delete_node(self, graph: str, id: str, database: str = "main") -> None:
        self._json({"Graph": {"DeleteNode": {"graph": graph, "id": id}}}, database)

    def graph_add_edge(
        self,
        graph: str,
        id: str,
        from_: str,
        to: str,
        label: str,
        properties: Any = None,
        database: str = "main",
    ) -> str:
        """Both endpoints must exist. ``from_`` is the wire's ``from``."""
        return str(self._json(
            {"Graph": {"AddEdge": {"graph": graph, "id": id, "from": from_, "to": to,
                                   "label": label, "properties": properties}}},
            database,
        ).get("id", ""))

    def graph_get_edge(self, graph: str, id: str, database: str = "main") -> Optional[dict[str, Any]]:
        """``{"id", "from", "to", "label", "properties"}``, or ``None``."""
        result = self._json({"Graph": {"GetEdge": {"graph": graph, "id": id}}}, database)
        return None if result is None else dict(result)

    def graph_delete_edge(self, graph: str, id: str, database: str = "main") -> None:
        self._json({"Graph": {"DeleteEdge": {"graph": graph, "id": id}}}, database)

    def graph_neighbors(
        self,
        graph: str,
        node_id: str,
        direction: str = "outgoing",
        label: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> list[dict[str, Any]]:
        """One entry per incident edge: ``{"edge_id", "node_id", "label", "direction"}``."""
        return list(self._json(
            {"Graph": {"Neighbors": {"graph": graph, "node_id": node_id,
                                     "direction": direction, "label": label, "limit": limit}}},
            database,
        ).get("neighbors") or [])

    def graph_degree(
        self, graph: str, node_id: str, direction: str = "outgoing", database: str = "main"
    ) -> int:
        """Edges incident to a node. ``"both"`` counts each edge once."""
        return int(self._json(
            {"Graph": {"Degree": {"graph": graph, "node_id": node_id, "direction": direction}}},
            database,
        ).get("degree", 0))

    def graph_traverse(
        self,
        graph: str,
        start: str,
        direction: str = "outgoing",
        label: Optional[str] = None,
        max_depth: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> Traversal:
        """Bounded BFS. The server clamps ``max_depth`` (to 10) and ``limit`` (to 1000)."""
        return Traversal(self._json(
            {"Graph": {"Traverse": {"graph": graph, "start": start, "direction": direction,
                                    "label": label, "max_depth": max_depth, "limit": limit}}},
            database,
        ))

    def graph_shortest_path(
        self,
        graph: str,
        from_: str,
        to: str,
        direction: str = "outgoing",
        label: Optional[str] = None,
        max_depth: Optional[int] = None,
        database: str = "main",
    ) -> GraphPath:
        """Fewest-hops path. No path is ``found = False``, not an error."""
        return GraphPath(self._json(
            {"Graph": {"ShortestPath": {"graph": graph, "from": from_, "to": to,
                                        "direction": direction, "label": label,
                                        "max_depth": max_depth}}},
            database,
        ))

    def graph_weighted_shortest_path(
        self,
        graph: str,
        from_: str,
        to: str,
        direction: str = "outgoing",
        label: Optional[str] = None,
        weight_property: Optional[str] = None,
        database: str = "main",
    ) -> GraphPath:
        """Least-cost path (Dijkstra). ``weight_property`` defaults to ``weight``;
        a missing or non-numeric weight counts as 1.0; negative weights are refused."""
        return GraphPath(self._json(
            {"Graph": {"WeightedShortestPath": {"graph": graph, "from": from_, "to": to,
                                                "direction": direction, "label": label,
                                                "weight_property": weight_property}}},
            database,
        ))

    def graph_list_nodes(
        self,
        graph: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        database: str = "main",
    ) -> Page:
        body = self._json(
            {"Graph": {"ListNodes": {"graph": graph, "limit": limit, "offset": offset}}}, database
        )
        return Page(body.get("nodes") or [], body.get("total", 0), bool(body.get("truncated")))

    def graph_list_edges(
        self,
        graph: str,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
        database: str = "main",
    ) -> Page:
        body = self._json(
            {"Graph": {"ListEdges": {"graph": graph, "limit": limit, "offset": offset}}}, database
        )
        return Page(body.get("edges") or [], body.get("total", 0), bool(body.get("truncated")))

    def graph_query(self, graph: str, cypher: str, database: str = "main") -> CypherRows:
        """Run a read-only Cypher-subset query. Write clauses and unsupported
        clauses are refused by name."""
        return CypherRows(self._json({"Graph": {"Query": {"graph": graph, "cypher": cypher}}}, database))

    # -- graph: server 0.1.0-rc.3 and later --

    def graph_begin_transaction(self, graph: str, database: str = "main") -> str:
        """Open a transaction on ``graph`` and make it this connection's ``txn``.

        Each later :meth:`graph_execute` is queued until the commit; other
        graph writes are not queued. Returns the transaction id."""
        self._refuse_second_txn()
        txn = str(self._json(
            {"Graph": {"BeginTransaction": {"graph": graph}}}, database)["transaction"])
        self.txn = txn
        return txn

    def graph_commit_transaction(self, graph: str, database: str = "main") -> dict[str, Any]:
        """Apply every queued statement of this connection's ``txn``: all of
        them or none. Returns what they did, with ``committed`` the number of
        statements."""
        body = dict(self._json({"Graph": {"CommitTransaction": {"graph": graph}}}, database))
        self.txn = None
        return body

    def graph_rollback_transaction(self, graph: str, database: str = "main") -> int:
        """Discard this connection's ``txn``; returns how many queued
        statements were dropped."""
        return int(self._end_txn(
            {"Graph": {"RollbackTransaction": {"graph": graph}}}, database)["rolled_back"])

    def graph_add_many(
        self,
        graph: str,
        nodes: Optional[Sequence[Mapping[str, Any]]] = None,
        edges: Optional[Sequence[Mapping[str, Any]]] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Write many nodes and edges as one unit: every record lands or none does. Nodes are written
        first, so an edge may join nodes of the same batch."""
        op: dict[str, Any] = {"graph": graph}
        if nodes is not None:
            op["nodes"] = [dict(i) for i in nodes]
        if edges is not None:
            op["edges"] = [dict(i) for i in edges]
        return dict(self._json({"Graph": {"AddMany": op}}, database))

    def graph_remove_many(
        self,
        graph: str,
        nodes: Optional[Sequence[str]] = None,
        edges: Optional[Sequence[str]] = None,
        detach: Optional[bool] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Delete many nodes and edges as one unit. With ``detach``, every edge touching a removed node
        goes too."""
        op: dict[str, Any] = {"graph": graph}
        if nodes is not None:
            op["nodes"] = list(nodes)
        if edges is not None:
            op["edges"] = list(edges)
        if detach is not None:
            op["detach"] = detach
        return dict(self._json({"Graph": {"RemoveMany": op}}, database))

    def graph_update_node(
        self,
        graph: str,
        id: str,
        properties: Optional[Any] = None,
        add_labels: Optional[Sequence[str]] = None,
        remove_labels: Optional[Sequence[str]] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Change an existing node in place and return it. ``properties`` is a JSON merge patch: a key
        set to ``None`` is removed."""
        op: dict[str, Any] = {"graph": graph, "id": id}
        if properties is not None:
            op["properties"] = properties
        if add_labels is not None:
            op["add_labels"] = list(add_labels)
        if remove_labels is not None:
            op["remove_labels"] = list(remove_labels)
        return dict(self._json({"Graph": {"UpdateNode": op}}, database))

    def graph_update_edge(
        self,
        graph: str,
        id: str,
        properties: Optional[Any] = None,
        label: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Change an existing edge in place and return it: ``properties`` merges, ``label`` changes its
        type."""
        op: dict[str, Any] = {"graph": graph, "id": id}
        if properties is not None:
            op["properties"] = properties
        if label is not None:
            op["label"] = label
        return dict(self._json({"Graph": {"UpdateEdge": op}}, database))

    def graph_copy(self, graph: str, to: str, database: str = "main") -> dict[str, Any]:
        """Copy a graph, with its nodes, edges and schema, to a new name. Refused when ``to`` exists."""
        op: dict[str, Any] = {"graph": graph, "to": to}
        return dict(self._json({"Graph": {"CopyGraph": op}}, database))

    def graph_dfs(
        self,
        graph: str,
        start: str,
        direction: Optional[str] = None,
        label: Optional[str] = None,
        max_depth: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> Traversal:
        """Bounded depth-first walk: the same nodes as ``graph_traverse``, in DFS preorder."""
        op: dict[str, Any] = {"graph": graph, "start": start}
        if direction is not None:
            op["direction"] = direction
        if label is not None:
            op["label"] = label
        if max_depth is not None:
            op["max_depth"] = max_depth
        if limit is not None:
            op["limit"] = limit
        return Traversal(self._json({"Graph": {"Dfs": op}}, database))

    def graph_connected_components(
        self,
        graph: str,
        kind: Optional[str] = None,
        label: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Partition the nodes into connected components, largest first. ``kind`` is ``weak`` (default)
        or ``strong``."""
        op: dict[str, Any] = {"graph": graph}
        if kind is not None:
            op["kind"] = kind
        if label is not None:
            op["label"] = label
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"ConnectedComponents": op}}, database))

    def graph_detect_cycle(
        self,
        graph: str,
        directed: Optional[bool] = None,
        label: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Whether the graph contains a cycle, and one cycle as evidence."""
        op: dict[str, Any] = {"graph": graph}
        if directed is not None:
            op["directed"] = directed
        if label is not None:
            op["label"] = label
        return dict(self._json({"Graph": {"DetectCycle": op}}, database))

    def graph_stats(self, graph: str, database: str = "main") -> dict[str, Any]:
        """Counts describing a graph."""
        op: dict[str, Any] = {"graph": graph}
        return dict(self._json({"Graph": {"GraphStats": op}}, database))

    def graph_subgraph(
        self,
        graph: str,
        seeds: Sequence[str],
        direction: Optional[str] = None,
        label: Optional[str] = None,
        max_depth: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """The nodes within ``max_depth`` hops of ``seeds`` and every edge joining two of them."""
        op: dict[str, Any] = {"graph": graph, "seeds": list(seeds)}
        if direction is not None:
            op["direction"] = direction
        if label is not None:
            op["label"] = label
        if max_depth is not None:
            op["max_depth"] = max_depth
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"Subgraph": op}}, database))

    def graph_schema(self, graph: str, database: str = "main") -> dict[str, Any]:
        """The node labels and edge types in the data, each with a count and the property keys seen on
        it."""
        op: dict[str, Any] = {"graph": graph}
        return dict(self._json({"Graph": {"GraphSchema": op}}, database))

    def graph_k_shortest_paths(
        self,
        graph: str,
        from_: str,
        to: str,
        k: Optional[int] = None,
        direction: Optional[str] = None,
        label: Optional[str] = None,
        weight_property: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """The ``k`` cheapest loopless paths, cheapest first. Without ``weight_property`` every edge
        costs 1."""
        op: dict[str, Any] = {"graph": graph, "from": from_, "to": to}
        if k is not None:
            op["k"] = k
        if direction is not None:
            op["direction"] = direction
        if label is not None:
            op["label"] = label
        if weight_property is not None:
            op["weight_property"] = weight_property
        return dict(self._json({"Graph": {"KShortestPaths": op}}, database))

    def graph_all_paths(
        self,
        graph: str,
        from_: str,
        to: str,
        direction: Optional[str] = None,
        label: Optional[str] = None,
        max_depth: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Every simple path of at most ``max_depth`` edges, up to ``limit`` paths. ``complete`` says
        whether it finished."""
        op: dict[str, Any] = {"graph": graph, "from": from_, "to": to}
        if direction is not None:
            op["direction"] = direction
        if label is not None:
            op["label"] = label
        if max_depth is not None:
            op["max_depth"] = max_depth
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"AllPaths": op}}, database))

    def graph_centrality(
        self,
        graph: str,
        measure: str,
        directed: Optional[bool] = None,
        label: Optional[str] = None,
        limit: Optional[int] = None,
        iterations: Optional[int] = None,
        tolerance: Optional[float] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """``betweenness``, ``closeness`` or ``eigenvector`` centrality, top ``limit`` nodes."""
        op: dict[str, Any] = {"graph": graph, "measure": measure}
        if directed is not None:
            op["directed"] = directed
        if label is not None:
            op["label"] = label
        if limit is not None:
            op["limit"] = limit
        if iterations is not None:
            op["iterations"] = iterations
        if tolerance is not None:
            op["tolerance"] = tolerance
        return dict(self._json({"Graph": {"Centrality": op}}, database))

    def graph_communities(
        self,
        graph: str,
        label: Optional[str] = None,
        iterations: Optional[int] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Communities by Louvain modularity optimisation, direction ignored, largest first."""
        op: dict[str, Any] = {"graph": graph}
        if label is not None:
            op["label"] = label
        if iterations is not None:
            op["iterations"] = iterations
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"Communities": op}}, database))

    def graph_triangle_count(
        self,
        graph: str,
        label: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Triangles and clustering coefficients, direction ignored."""
        op: dict[str, Any] = {"graph": graph}
        if label is not None:
            op["label"] = label
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"TriangleCount": op}}, database))

    def graph_node_similarity(
        self,
        graph: str,
        node: str,
        direction: Optional[str] = None,
        label: Optional[str] = None,
        metric: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """The nodes whose neighbour sets most resemble ``node``'s."""
        op: dict[str, Any] = {"graph": graph, "node": node}
        if direction is not None:
            op["direction"] = direction
        if label is not None:
            op["label"] = label
        if metric is not None:
            op["metric"] = metric
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"NodeSimilarity": op}}, database))

    def graph_check_consistency(self, graph: str, database: str = "main") -> dict[str, Any]:
        """Check a graph's stored records against each other and against the in-memory mirror."""
        op: dict[str, Any] = {"graph": graph}
        return dict(self._json({"Graph": {"CheckConsistency": op}}, database))

    def graph_create_node_index(
        self,
        graph: str,
        name: str,
        properties: Sequence[str],
        label: Optional[str] = None,
        database: str = "main",
    ) -> None:
        """Index node properties for ``graph_find_nodes``. Several properties make a composite index."""
        op: dict[str, Any] = {"graph": graph, "name": name, "properties": list(properties)}
        if label is not None:
            op["label"] = label
        self._json({"Graph": {"CreateNodeIndex": op}}, database)

    def graph_create_constraint(
        self,
        graph: str,
        name: str,
        label: str,
        property: str,
        kind: str,
        target: Optional[str] = None,
        database: str = "main",
    ) -> None:
        """Enforce ``unique`` or ``required`` on a property of every node (or, with ``target="edge"``,
        every relationship) labelled ``label``."""
        op: dict[str, Any] = {
            "graph": graph,
            "name": name,
            "label": label,
            "property": property,
            "kind": kind,
        }
        if target is not None:
            op["target"] = target
        self._json({"Graph": {"CreateConstraint": op}}, database)

    def graph_drop_schema_object(self, graph: str, name: str, database: str = "main") -> None:
        """Drop an index or a constraint by name."""
        op: dict[str, Any] = {"graph": graph, "name": name}
        self._json({"Graph": {"DropSchemaObject": op}}, database)

    def graph_list_schema_objects(self, graph: str, database: str = "main") -> dict[str, Any]:
        """A graph's indexes and constraints."""
        op: dict[str, Any] = {"graph": graph}
        return dict(self._json({"Graph": {"ListSchemaObjects": op}}, database))

    def graph_find_nodes(
        self,
        graph: str,
        label: Optional[str] = None,
        properties: Optional[Mapping[str, Any]] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Nodes with ``label`` whose ``properties`` equal the given values, in id order. ``plan`` says
        how it was answered."""
        op: dict[str, Any] = {"graph": graph}
        if label is not None:
            op["label"] = label
        if properties is not None:
            op["properties"] = dict(properties)
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"FindNodes": op}}, database))

    def graph_import_csv(
        self,
        graph: str,
        nodes: Optional[str] = None,
        edges: Optional[str] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """Import nodes and edges from CSV text as one atomic batch. Constraints apply."""
        op: dict[str, Any] = {"graph": graph}
        if nodes is not None:
            op["nodes"] = nodes
        if edges is not None:
            op["edges"] = edges
        return dict(self._json({"Graph": {"ImportCsv": op}}, database))

    def graph_page_rank(
        self,
        graph: str,
        damping: Optional[float] = None,
        iterations: Optional[int] = None,
        tolerance: Optional[float] = None,
        label: Optional[str] = None,
        limit: Optional[int] = None,
        database: str = "main",
    ) -> dict[str, Any]:
        """PageRank over edge direction: the top ``limit`` nodes by rank."""
        op: dict[str, Any] = {"graph": graph}
        if damping is not None:
            op["damping"] = damping
        if iterations is not None:
            op["iterations"] = iterations
        if tolerance is not None:
            op["tolerance"] = tolerance
        if label is not None:
            op["label"] = label
        if limit is not None:
            op["limit"] = limit
        return dict(self._json({"Graph": {"PageRank": op}}, database))

    def graph_execute(self, graph: str, cypher: str, database: str = "main") -> dict[str, Any]:
        """A Cypher write: ``CREATE``, ``MERGE``, ``SET``, ``REMOVE``, ``[DETACH] DELETE``. Inside a
        graph transaction it is queued rather than applied."""
        op: dict[str, Any] = {"graph": graph, "cypher": cypher}
        return dict(self._json({"Graph": {"Execute": op}}, database))
