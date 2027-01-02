# Erasure

Erasing a subject from a table, its verification, and the release of what pins the residual.

## An erasure is an obligation a job fulfils and the catalog verifies

An erasure is an obligation a bring-your-own job fulfils and the catalog verifies (ADR 0163).
`POST /management/v1/table/{id}/erasure` (`can_request_erasure`) plans the predicate (400 with nothing recorded when Lance
refuses it), disarms every ref and records the obligation (`catalog.services.erasure_obligations`, a row of
`sjobod.erasure_obligations`: the predicate's SHA-256, never the predicate, `retain_days`, each ref with its head
version then, the requester and a deadline, chart `catalog.erasure.deadlineDays`), answering 202; it commits no data.

A job holding `writer` and `maintainer` deletes the subject by row id, drops every user index (a stock `drop_index` is
a `CreateIndex` removing it) and compacts with deletions materialised, each commit judged at `version/create`, and
rebuilds its indexes after the release. The drop comes before the compaction: a compaction rewrites a BTREE index it
finds, and on a branch that inherited one pylance 14.0.3 commits the rewritten index naming the parent's base path
while its files lie under the branch, which no reader can open and `version/create` refuses.

A retyped, or dropped, column keeps its old values in the data file the version still reads its other columns from, and
no scan returns them. A default compaction rewrites a fragment only for its size or its deleted rows, so the job updates the
rows of such a fragment (`update({"id": "id"})` will do) before it compacts. On each ref these are the fragments with a data
file that names a field id the ref's newest version does not have (`-2` is one too):

```python
def ids(fields):
    return {i for f in fields for i in (f.id(), *ids(f.children()))}


known = ids(ds.lance_schema.fields())
old = [f.fragment_id for f in ds.get_fragments() if any(not known.issuperset(file.fields) for file in f.data_files())]
```

The verification names at most 20 of those that hold the subject. A filter on a field of a packed struct reads another field,
and misses rows, unless the whole struct is read before it (pylance 15.0.0). So the job finds the row ids with
`ds.scanner(columns=[<struct>], filter=<predicate>, with_row_id=True, late_materialization=False, use_scalar_index=False)`.
`version/create` refuses the job's delete while a field has the key, so the column is dropped
first, or the table replaced by a `create` with `mode=Overwrite`.

## The verification

`POST .../erasure/{obligation_id}/verify` (`can_maintain`) refuses a predicate whose digest differs (400) and another
table's or a released obligation (409), then `erasure.verify` judges every head on bytes (`main`/`branch:<b>`,
`compact:<ref>`, `index:<ref>` are what the job owes). It reads `CreateIndex` provenance only up to each ref's
recorded head: a segment committed since is the job's own claim (a copied or crafted one could hold the subject's key)
and is never proof. It proves each clean head's segments BEFORE any reclaim (a reclaim deletes the transactions that
prove them), drops the tags whose version answers the predicate or is damaged once every head is clean, reclaims each clean
ref deepest first and verifies every retained version. A store that does not answer never leads to a delete: the tag it
was asked about stays, its surface `failed`, and where files outside the table are looked up the door answers 503 before
anything is deleted, since the cleanup can delete the last version that names such a file.

`erasure.py` holds the steps. What they lean on stands beside it: `erasure_probe` judges one version, `erasure_history`
reads a table's refs and versions, `erasure_pins` says what keeps a version, `erasure_outside` looks past the table's own
files, and `erasure_report` is what the door answers.

Every predicate probe reads the data with `use_scalar_index=False`: measured on pylance 13.0.0, a BTREE rebuilt after
the delete answers 0 rows behind the deletion vector where the data answers 1. A predicate that names one of
Lance's own row columns (`lance_refusals.ROW_COLUMNS`) is refused 400 at both doors: a deleted row has a null `_rowid`.

What a query of a version returns is the requester's to name in the predicate, and what no query returns is the
check's to find. Old columns are `catalog.services.erasure_columns`' (`OldColumns.judge`). The predicate's columns are
the ones the ref's head has. In each version, a file's column is asked in the place of one of them when it has that
column's field id, when the version calls it so, when it was written so, or when the head has no column with its id,
name and type, at any depth, Lance can compare its type with that column's, and nothing shows that it was another
column all along (the predicate's own column stands beside it under its own name, in the same file or in an earlier
one with a smaller id). Lance scans these columns itself: an in-memory manifest names the table's own files, so
nothing is copied and deleted rows are read. A fragment without deleted rows whose files hold only columns of the head
opens no file, as long as the version calls the predicate's columns what the head does. A column that a version does
not have counts as null there, so `consent IS NOT TRUE` finds every row from before `consent` was added.

A version keeps the filter of the delete that made it, in its manifest and in its transaction file (pylance 15.0.0), so
one whose filter shares a value with the predicate (`expression_bounds.share_a_value`) counts as holding the subject.
Cleanup takes it like any old version, but a head stays: its delete surface is `failed` until the job has committed once
more there. The job therefore deletes by row id (`_rowid IN (...)`), whose filter names nobody.

A predicate Lance misreads is refused 400 when the erasure is requested (`doors-and-errors.md`). If a column was retyped
since, so that Lance misreads the predicate now, the verification answers 400 and the obligation stays open until the column
has its earlier type again. A branch with such a column stays open until the column has main's type or the branch is deleted.

A number in the predicate takes the type of a stored column and not of a cast, so `try_cast_to_type(old, float32) = 0.1`
finds nothing. A decimal that only gained digits is asked without the cast. Any other old column is asked under the cast only
where that is known to hide no value from the predicate (`expression_meaning.misses_cast_values`: between numbers, text and
booleans, never a time), and its version counts as holding the subject otherwise.

What cannot be read or afforded counts as holding the subject, and so does a column that is tied to the predicate's by its
id or a name and whose type Lance cannot cast to that column's, and an old column where the predicate names a field of a
packed struct. A list, struct or map with other fields cannot be cast. If it only gained fields since, at any depth, and the
version takes the predicate, the version's scan is believed and nothing stays open. If it lost a field, or one was retyped
or renamed, or the predicate needs a gained field, which the version refuses, the version counts as holding the subject
until the job has written those fragments anew (`OldColumns.lacks_only_later_fields`). After its values were updated in place
(`fragment.update_columns`), every version since counts as holding until then, the head included: the manifest blanks the ids of
the old file, and nothing ties its names to those of today. A field counts as renamed if the
file, the version and the head do not all call it the same, because a predicate finds it by its name and only its id tells
which one it is. If the version and the head agree, the scan is believed for that name, and the one in the file is not
asked. A store that does not answer makes the version `could not be read` instead, and only then does the surface say to
verify again: a damaged file, or a column whose type the predicate cannot be asked of, waits for the job.

It does not find:

- a column that had the predicate's name at another time than when its file was written, if the head has it as the version does
  or the predicate's own column stands beside it as above. A compaction writes files anew with the names of that day, so after
  `pii` is renamed to `pii_old`, a masked `pii` is added and the table is compacted, no file shows what `pii_old` was;
- a column that no name or id ties to the predicate's, and whose type Lance cannot compare with it. It counts as
  holding instead if an update in place blanked its ids, Lance can have made the one type of the other
  (`erasure_columns._may_have_become`) and nothing shows that it was another column;
- a value whose cast fails: it becomes null and matches only what null does (the old text `070-1234567` of a column
  that is a number now);
- a row that matched while a column of the predicate was null, in a fragment whose files have a value for it in that row now;
- a row from before a column was added, if the predicate asks that column for a value: `name = 'alice' AND city = 'Y1'` finds
  none in a version without `city`;
- in the versions before an overwrite, a column that the overwrite moved;
- a value in a packed struct that lost a field: every read of it returns another field's values (pylance 15.0.0).

`report.unasked_columns` names the columns of the first two kinds that remaining versions' files hold and the head
does not have with that id, name and type: one that was renamed since is listed under its old name, and one from
before an overwrite can have a name that the head has too. It keeps no erasure open: whoever knows that one of them
held the subject updates the rows of its fragments and verifies again, or records a new erasure once this one is
released.

`report.absent_columns` names the predicate's columns that a remaining version does not have and that no id or name ties to
anything in some of its files. It keeps no erasure open either. The check does not guess which condition names the person:
without the one on `city` every old tag with a row that fits the rest would be released. The requester decides, and records an
erasure whose predicate allows for it: `name = 'alice' AND (city = 'Y1' OR city IS NULL)`.

A dropped or renamed column with a chance match can cost a clean version its tag, and so can more old columns than the check
tries in one fragment (`_MOST_CHOICES`): such a version cannot be proved free of the subject, and counts as holding them.

A ref whose head lacks a column of the predicate stays open, since nobody can tell whether the subject's rows were deleted
there: add the column again, or delete the branch. On main the predicate is refused 400 until the column is back.

The obligation is released (digest wiped) only when every head is clean and every residual is held by `pinned_by` alone; else it stays open naming each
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
branch's recreate reference before deleting any, deletes the tags and the pinning branch with those forked from it,
leaf-first and each with its own files alone (`branch_refs.destroy_branch`; re-read live, so a branch cut during the
grace period goes too) and recreates it top-down from main's head.

No door cancels or extends one, and protection does not block it (ADR 0150). With every head clean, what a settled
release names is tags: a branch head standing on a residual's files would hold the subject itself. Pinned by
`services/catalog/tests/test_erasure_releases_a_pinning_branch_after_its_notice.py`.
