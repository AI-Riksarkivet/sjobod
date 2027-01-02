# `version/create`: a stock client's commit

What the catalog judges before it finalizes a version a client staged with vended credentials.

## Stock clients commit through `version/create`

Stock clients commit through `version/create` (ADR 0157). `DescribeTable` and `DeclareTable` answer
`managed_versioning=true`, so pylance stages `_versions/<n>.manifest-<uuid>` (its `manifest_path` is the object-store
path: the key, no scheme, no bucket) and asks `POST /v1/table/{id}/version/create`.
`catalog.services.managed_versions` copies the staged bytes to a DETACHED slot `_versions/d<id>.manifest` with the
manifest's own `version` field set to `id` (Lance refuses a manifest whose version is not the one asked for, and a
create has no committed version to `checkout_version` from; the copy is a one-field wire edit of
`Manifest.version = 3`), opens it with pylance, judges it against the version it follows, deletes the copy, and
finalizes through the `dir` backend's put-if-not-exists.

The catalog's own create makes version 1 through the same put (`tables.creation._FirstVersionNamespace`), so of two
writers of a table that is only declared, creates or stock clients, one lands and the other answers 409. The backend
finds the table by name, so the create first asks the row whether the table it was given still has that name
(`table_claims.require_still_named`, 409 code 14).

## Refusals a client meets

A refusal leaves the table at its version; pylance reports it as an unknown outcome and keeps its staged manifest. A
version another writer took since the writer staged it answers 409 code 14 before it is judged
(`managed_versions.VersionTakenError`, the spec's 409 for a version that exists) and hands the writer the ref's next
turn; a version beyond the next answers 400.

A read the judgment needs that the store cannot serve answers 503 code 17, in Lance's dialect and pyarrow's alike
(`lakehouse.storage.outage`), never the 400 code 13 a stock client drops as its own malformed commit, and an outage
once the version may have been written answers 500 (`CommitOutcomeUnknownError`, `table_claims._written_final`), since
a 503 says nothing was applied; only a ref `table_paths.holds_a_version` finds holding no committed version follows
version 0, and one whose latest committed version does not open answers 500 code 18
(`lance_docs/ns_catalog/namespace/operations/errors.md`).

## The rung of each operation

The door admits a writer or a maintainer (`can_create_version`), and the judge asks the operation's own rung
(`door_gates.require_staged_operation`: the writer operations and a table's first version `can_write_data`, restore
`can_restore`, rewrite `can_maintain`, an Overwrite after the first version `can_overwrite` (protection guards a drop, not
a write: ADR 0221), `Clone` and unknown operations refused).

## What the judge checks

`managed_versions.judge` asks the rules in `catalog/services/commit_rules/`, one module per thing they protect
(`table_settings`, `data_files`, `rows`, `operations`, `indices`), all of which read one `judged.Judged`. It checks:

- a create at 2.2 with stable row ids and no later change to either;
- reserved schema metadata, the provenance and key columns (the key read by Lance's own parser) and field-level
  `sjobod.*` metadata unchanged, judged by Lance field id so a rename keeps a label (by path for an Overwrite, whose
  ids Lance mints by position);
- no `lance.auto_cleanup.*` and no change to `sjobod.*` config;
- no `lance-encoding:*` key added or changed to a value Lance cannot honour, and no `lance-encoding:structural-encoding`
  added or changed at all;
- no field with `lance-encoding:packed` or `packed` (`encoding.PACKED_KEYS`), whatever its value and also when the
  followed version had it, so a branch or an older version that holds a packed struct takes only a write of rows or
  columns that leaves no field with the key: a drop of the column, an Overwrite (at the catalog's own doors `create` with
  `mode=Overwrite`, since `insert` with `mode=overwrite` keeps the key and is refused), or taking the key away
  from a struct that no file holds packed. Lance cannot read a packed file without the key, so over one the key stays,
  whatever its value: Lance refuses to take it away at 2.1 and later, and `encoding.require_no_new_invalid_encoding` does
  for 2.0 files, which Lance would let through. A commit that also replaces every packed file may take it away at 2.0; at
  2.1 and later `data_files._refuse_an_emptied_column` refuses that too, since a packed file names the struct's own
  field id and an unpacked one does not. The catalog's own doors judge the same, a plain insert before Lance
  commits it (`tables.writes._append`). A branch create and a hidden branch's restore keep a version as it is and are not judged;
- feature flags the commit adds;
- the base list unchanged and sanctioned, and no added file through a base;
- a new fragment naming a held file, no file, or (on an Append) an overlay, a deletion file or row ids below the
  table's `next_row_id`;
- each added file well formed, present at its declared size and agreeing with its footer, at the table's file version
  (`client_fragments`; a struct may be held in part but never packed, and a JSON column is stored as `large_binary`
  marked `lance.json`);
- each held file as the followed version describes it, a field id at most replaced by `-2`
  (`data_files.refuse_changed_held_files`, never by its footer, which keeps the columns it was written under),
  with its stable row ids and every column its files held;
- the versions each row says it was created and last updated at (`row_versions`);
- the id counters, which rise by no more than the commit adds (`rows.refuse_false_counters`);
- an added file's columns under the names of the version its writer opened, among the 100 up to the one its transaction
  read (`_versions_a_late_writer_opened`). Lance gives a dropped column's field id to the next one added and rebases an
  append over both (pylance 15.0.0), so a file written under older names is refused 409 code 14 where one of its ids was
  missing from a version since, such a version does not open, or there are more than 1,000 of them (`_versions_since`,
  one manifest read each); a rename keeps the id and passes, and an id that now belongs to a column of another type is
  refused 400 code 13;
- a field id the commit brings in that a held file still carries (a dropped column's), and a field turned not nullable
  over a null;
- another deletion file than the fragment had, by the rows it deletes and the number the fragment states;
- a `Restore` with the fragments, schema and index section of the version it names;
- a `DataReplacement` with `data_change=False` with the values it replaces, row by row;
- an index over fragments of the version it was built on or of its own earlier segments, and a held segment as it was
  described, whose bitmap gains only a new fragment of rows it covered and keeps none where the commit writes the
  indexed column anew (`held_indices`), and a new index with its files, except a vector index covering no fragment,
  which Lance writes until there is enough to train on;
- no index the followed version did not have, by name, that Lance misreads (`catalog.services.misread_indices`: FM over a
  nullable field, a field of type null, a field beneath a column named `null` in any case; `alter_columns` judges the
  same);
- an `UpdateConfig` planned on an older version: a replacement of config or metadata that has changed since, or a field's
  metadata where the field's id names another field now, is refused (`operations._refuse_a_stale_metadata_update`);
- what a new index's files hold is not judged, so whoever may commit an index can hide rows from the queries that use
  it;
- blob sidecars against the table's recorded external bases, every descriptor wherever its blob field lies beneath a
  Struct, List or LargeList, also one that an extension type wraps (`core.arrow_fields`, by which the catalog's
  checks of a schema descend; `lakehouse.arrow_ipc` judges a request's stream with a walk of its own);
- the primary key across new rows and carried rows (`primary_keys.refuse_repeats_in_version`, across every row when
  the commit names another key, over at most `MOST_ROWS_A_KEY_IS_NAMED_OVER` rows; every catalog door's commit meets
  it too, in `tables.commits.commit_stamped`);
- a rewrite's `require_compactable`.

## After the finalize

The finalize is announced with `emit_committed_write`. A lost answer is Lance's own to recover
(`verify_commit_outcome` in Lance's `rust/lance/src/io/commit.rs` at v13.0.0): it reads the version back and keeps the
commit only when the inline transaction there is the one it staged, so the finalize must land the writer's transaction
byte for byte (`test_a_commit_whose_answer_is_lost_lands_once_and_the_client_gets_its_version_back`).

## A branch commit

A branch commit is served the same way (ADR 0164): pylance stages it under `tree/<branch>/` and names `branch`; the
judge opens it at the branch's own location (`managed_versions.CommitRef`) against the branch version it follows,
judges its bases against the table's root, and finalizes with `branch`. A branch is created through
`CreateTableBranch` (`branches/create`), which writes its ref: Lance's own `create_branch` writes
`_refs/branches/<name>.json` itself before it commits a `Clone` (pylance 15.0.0), so it fails at the store, which no
writer's credential lets it write there. With a credential that does, `version/create` refuses the `Clone` with 400
(code 13).

The compaction gate (`lakehouse.compaction_gate`, shared with maintenance's due list) weighs only bases outside the
table, because a branch reads its parent through a dataset-root base on the table's own root. Pinned by
`services/catalog/tests/test_a_stock_client_commits_every_operation_through_version_create.py` and
`tests/integration/test_a_forged_fragment_is_refused_and_the_table_is_unchanged.py`. `register` still judges file
versions on its own door.

## A compaction or an index

A compaction or an index commits here too (ADR 0162). Lance's compaction protocol makes two commits,
`ReserveFragments` (which may only advance `max_fragment_id`) then `Rewrite` (every row kept, by stable row id or by
count; `require_compactable`), and both need `can_maintain` and no writer rung: the `maintainer` rung, which an owner
holds and the grant doors hand a job's own identity (`manage_grants`, or a maintainer holding `pass_grants`), with
`reader` to read what it rewrites; a service account is never an owner.

The bring-your-own compaction job compacts each table the due list names it this way. A `CreateIndex` changes no data
and needs the writer rung, except an UPDATE of indices the table already has, which a maintainer may stage too
(`INDEX_UPDATE_RELATION`, `can_create_version`): every index it adds keeps the name, fields and type url of an index
the version it follows has, and every segment it removes is theirs (`managed_versions.updates_existing_indices`, what
every `optimize_indices` commits, measured on pylance 15.0.0); a new index, a retyped one and a drop stay the
writer's. Each new segment lives under the table's own `_indices/<uuid>/` with its declared files present and the
index opening.

## What Lance itself lets through

Measured on pylance 13.0.0, Lance itself commits a rewrite that loses or duplicates rows and an index naming a base or
an empty directory, so the judge is what refuses them. Provenance travels in the spec Context: the staged manifest's
`sjobod.*` transaction properties name the run, `version/create` refuses a commit adding data under the run rule
without a run and inputs, and the finalize's lineage event names the inputs at their versions. See
`run-rule-labels-contracts.md`.
