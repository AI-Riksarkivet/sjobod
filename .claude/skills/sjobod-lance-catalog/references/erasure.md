# Erasure

Erasing a subject from a table, its verification, and the release of what pins the residual.

## An erasure is an obligation a job fulfils and the catalog verifies

An erasure is an obligation a bring-your-own job fulfils and the catalog verifies (ADR 0163).
`POST /management/v1/table/{id}/erasure` (`can_drop`) plans the predicate (400 with nothing recorded when Lance
refuses it), disarms every ref and records the obligation (`catalog.services.erasure_obligations`, a row of
`sjobod.erasure_obligations`: the predicate's SHA-256, never the predicate, `retain_days`, each ref with its head
version then, the requester and a deadline, chart `catalog.erasure.deadlineDays`), answering 202; it commits no data.

A job holding `writer` and `maintainer` deletes the subject by row id, drops every user index (a stock `drop_index` is
a `CreateIndex` removing it) and compacts with deletions materialised, each commit judged at `version/create`, and
rebuilds its indexes after the release. The drop comes before the compaction: a compaction rewrites a BTREE index it
finds, and on a branch that inherited one pylance 14.0.3 commits the rewritten index naming the parent's base path
while its files lie under the branch, which no reader can open and `version/create` refuses.

## The verification

`POST .../erasure/{obligation_id}/verify` (`can_maintain`) refuses a predicate whose digest differs (400) and another
table's or a released obligation (409), then `erasure.verify` judges every head on bytes (`main`/`branch:<b>`,
`compact:<ref>`, `index:<ref>` are what the job owes). It reads `CreateIndex` provenance only up to each ref's
recorded head: a segment committed since is the job's own claim (a copied or crafted one could hold the subject's key)
and is never proof. It proves each clean head's segments BEFORE any reclaim (a reclaim deletes the transactions that
prove them), drops the tags pinning the subject once every head is clean, reclaims each clean ref deepest first and
verifies every retained version.

Every predicate probe reads the data with `use_scalar_index=False`: measured on pylance 13.0.0, a BTREE rebuilt after
the delete answers 0 rows behind the deletion vector where the data answers 1. The obligation is released (digest
wiped) only when every head is clean and every residual is held by `pinned_by` alone; else it stays open naming each
open surface. The verification settles the row under its lock, so a released obligation never goes back to open and of
two verifications at once one releases it.

`GET /management/v1/erasures` lists them to `can_maintain` holders with `overdue`, a keyset read by deadline whose
page token a malformed value refuses 400; nothing acts on a missed deadline. The job rewrites a branch head through
branch commits (ADR 0164) exactly as it rewrites main. Pinned by
`services/catalog/tests/test_an_erasure_is_an_obligation_the_catalog_verifies.py` and the stock job in
`test_a_stock_client_commits_every_operation_through_version_create.py`.

## An erasure waits for every derived table

An erasure is held until every table derived from its table holds an obligation following it (ADR 0178, ADR 0183, ADR
0231). A table is derived when a commit writing it declared the source, or a table derived from it. The verification's
step 5 (`catalog.services.erasure_derived`) walks the provenance rows downstream from the source's uuid,
`sjobod.provenance_links` and `sjobod.provenance_declared` together (`provenance.derived_to_the_last`: one query a
level, to the last table, each table once), so a table is named the moment its door declared it, whether its commit
was announced or not, through `Database.read_blocking` from the verification's thread.

A declaration whose commit did not land holds the erasure too, the safe direction. A release stays final: the commit
reconciler's tick lists a late derived table (found after the release, first declared before it) in the obligation's
`late_derived` and counts `catalog.erasure.late_derived`, which pages (`ErasureDerivedAfterRelease`). Each derived
table is a `derived:<uuid>` surface: `followed` while an obligation recorded on it names this one in `follows`,
directly or through a chain (`erasure_obligations.followed_tables`); `failed` while its row stands (live or in the
trash) and none does, which keeps the obligation open, as an unreadable walk or row does; `held` once deregistered
with a dataset still at the location provenance last saw it at and no other table's row there
(`objectfs.is_lance_dataset_root`, at `base_refs.key_uri`), or destroyed with its bytes still waiting for the purge (a
residue row), open until those bytes are deleted; `gone` once dropped with its bytes, or with no row and its last
location held by another table's row (`table_rows.of_uuids` and `at_path`, read in the walk's one transaction).

The source's predicate never judges a derived table. A reader is shown a derived table (its uuid, and its recorded
name in the detail) only while holding `can_get_metadata` on it; the rest are counted in one `derived` surface, in the
report and the obligation views alike (`erasure.shown`). Each tag the verification drops is announced as an untargeted
`table_tag_deleted` control event naming the tag, the ref it pinned (`tables.versions.tag_event_ref`, the tag door's
own) and the obligation, and listed in `report.untagged`.

A `follows` naming no recorded obligation is refused 400. Pinned by
`tests/integration/test_an_erasure_finds_every_table_derived_from_a_source.py` (the catalog's doors) and
`services/catalog/tests/test_an_erasure_is_an_obligation_the_catalog_verifies.py` (the refusal, and the governed
reader matrix).

## An erasure's pins are released on a schedule

An erasure's pins are released on a schedule, not on request (ADR 0138). When a verification settles an obligation and
`ErasureReport.pinned_by` is non-empty, the verification door writes the release under the obligation's id
(`catalog.services.erasure_release`, a row of `sjobod.erasure_releases`) and owes one targeted
`erasure_release_scheduled` per person (the obligation's requester, table owners) in the transaction that releases the
obligation, and sends them once it commits.

The `catalog-erasure-release` timer's tick reads what is due, the release attempted longest ago first, ends one whose
location holds no object, and takes each over in one conditional `UPDATE` (a token and the instant on the database's
clock; another tick's claim is taken over once a request's lease has passed) that answers the row as the last tick
left it, plans from that row, and records the plan, advances and deletes it only while it holds it. It RECORDS each
branch's recreate reference before deleting any, deletes the tags and the branch subtree leaf-first (re-read live, so
a branch cut during the grace period goes too) and recreates it top-down from main's head.

No door cancels or extends one, and protection does not block it (ADR 0150). With every head clean, what a settled
release names is tags: a branch head standing on a residual's files would hold the subject itself. Pinned by
`services/catalog/tests/test_erasure_releases_a_pinning_branch_after_its_notice.py`.
