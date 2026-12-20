# Changelog

All notable changes to this package are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-12-20

### Added

- `query_cached` and `query_cache_invalidate`: cache-aside over `query()`. A hit
  returns the rows from the cache without running the SQL; a miss runs the query
  once and stores the result for `ttl_ms` (required — no implicit
  "cache for ever"). The default key is a length-framed hash of the database,
  SQL, bound args and `scope`. `scope` binds an entry to an identity or tenant
  so a result cached for one is never served to another — set it for any query
  whose result depends on who is asking. `stampede` switches to
  stale-while-revalidate with lease-based stampede protection; `force`
  recomputes and overwrites. A cached entry that is not a rows payload is
  rejected rather than served (a namespace writer could plant one). A
  convenience layer over existing cache ops — no server change.
- Cache geospatial methods `cache_geo_add`, `cache_geo_pos`, `cache_geo_dist`
  and `cache_geo_search`, with a `Geo` helper (`member`, `point`, `radius`,
  `box`) for the search centre and shape; results are `GeoPosition` / `GeoHit`.
- Cache stream consumer groups: `cache_xgroup_create`, `cache_xreadgroup`,
  `cache_xack`, `cache_xpending`.
- Document filter builders for the server's full predicate vocabulary: `nin`,
  `contains_all`, `exists`, `regex`, `prefix`, `text`, `elem_match`, `size`,
  `type`, `geo_box`, `geo_near`, `collated`, `or_` and `not_` (joining `and_`).
- Aggregation stage builders: `set`, `unwind`, `unset`, `replace_root`,
  `bucket`, `lookup`, `facet` and `graph_lookup`.
- These need a server that supports the operations; an older server answers
  them with an error.

### Changed

- Against server 0.1.0-rc.3 and later, a `begin()` inside an open session
  transaction opens a nested block (a savepoint) instead of being refused: its
  `commit()` releases it and its `rollback()` undoes only that block. Those
  calls answer with `nested_depth` instead of `transaction`. `in_transaction`
  stays true until the outermost block ends; before this, ending a nested
  block made it report false while the outer block was still open, which would
  have let a pool hand the connection on mid-transaction.

## [0.3.0] - 2026-10-13

### Added

- A typed method for each of the 116 operations added in TriCoreDB server
  0.1.0-rc.3. **They need server 0.1.0-rc.3 or later: an older server answers
  them with an error.** Methods from earlier releases are unchanged.
  - Cache (53): multi get and set, conditional and compare-and-swap writes,
    stale-while-revalidate reads, sorted sets, fencing locks, bitmaps,
    HyperLogLog, list moves and blocking pops, set algebra, pipelines,
    transactions and scripts, publish and poll, namespace limits, statistics,
    whole-database purge and flush.
  - Document (13): replace, insert many, delete many, bulk write, transactions,
    collection options (schema, defaults, versioning), rename, explain, index
    rebuild, TTL purge.
  - Vector (21): batch upsert and delete, text upsert and embedding, named
    vectors, aliases, batch, multi-query and by-example search, filtered
    update, delete and count, partitions, collection copy, rename and
    configuration, index rebuild, statistics and recall.
  - Graph (29): bulk add and remove, in-place updates, CSV import, Cypher
    writes, transactions, depth-first walks, subgraphs, k-shortest and all
    paths, PageRank, centrality, communities, components, triangles,
    similarity, cycle detection, indexes and constraints, statistics, schema
    and consistency checks.
- `Bulk`: builders for the items of `doc_bulk_write`.
- `Expiry`: what `cache_set_if` and `cache_get_ex` do with a key's deadline.
- `FreshRead` and `CacheLock`: the answers of `cache_get_fresh` and
  `cache_lock_acquire`.
- `TriCore.txn`: the open document or graph transaction. While it is set every
  request carries it as `options.txn`. The begin methods set it; commit and
  rollback clear it. A pooled connection left with one is closed rather than
  handed to the next borrower, and a request inside one is not sent to another
  node on `not_leader`.
- `vector_search(options=...)`: the server's search options (`using`,
  `offset`, `exact`, `namespace`, ...). A call without them sends what it
  always sent.

### Notes

- `cache_zrangebyscore` sends an infinite bound as the largest finite float,
  because JSON has no infinity and the server stores no infinite score.
- `cache_hot_keys` returns the server's response as is: the operation is
  refused unless the server sets `[cache] hot_keys`.

## [0.2.0] - 2026-09-17

### Added

- Following the leader: a request refused with `not_leader` is sent again,
  to the leader the refusal names (over a new connection that replaces the
  current one) or, while no leader is known, to the same node after a pause.
  On by default for `TriCore.connect` and `Pool`; `follow_leader=False`
  restores the previous behaviour. `leader_retries` (5) and
  `leader_retry_delay` (0.25 s) bound it. Never inside a session transaction.
- `OUTCOME_UNKNOWN`: the code of a request a follower handed to the leader
  and lost the answer to. It is never resent.
- `TriCore.address`: the `host:port` a connection talks to.
- `TlsOptions.for_server()`: the same options for another server name.

### Changed

- A `not_leader` error message now says whether the driver already retried.

## [0.1.0] - 2026-09-15

First release on PyPI.

### Added

- Native TriCoreDB protocol client for Python, using only the standard library:
  no runtime dependencies.
- Fully typed (`py.typed`), checked with `mypy --strict`.
- SQL: `query()` and `execute()` with server-side `?` parameters. `Decimal`,
  `datetime`, `UUID` and binary values are converted exactly.
- Transactions: one-request scripts (`transaction`) and session blocks
  (`begin`, `commit`, `rollback`, `transaction_block`).
- Connection pool (`Pool`) that never returns a connection with an open
  transaction.
- Documents, vectors, graphs, cache (keys, lists, sets, hashes, streams), LLM
  context and admin operations.
- Typed errors with stable codes (`e.code`) and cluster redirect hints
  (`e.is_redirect`, `e.leader_hint`).
- TLS and mutual TLS through `TlsOptions`.

### Security

- Operations that need a server capability which was not granted (server-side
  parameters, session transactions) fail with a clear error before anything is
  sent, instead of silently falling back.
- With TLS and no `ca_file`, the trust store is empty: the client never falls
  back to operating-system root certificates.

[Unreleased]: https://github.com/trinesh14/tricoredb-sdk-python/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/trinesh14/tricoredb-sdk-python/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/trinesh14/tricoredb-sdk-python/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/trinesh14/tricoredb-sdk-python/releases/tag/v0.1.0
