# Feature flags, branches, tags and clones as Lance stores them

What a dataset holds besides `main`'s files, which gate refuses what, and what keeps a version alive.

## What a manifest scan does not reach

Five things live in a Lance dataset that a manifest scan does not reach. Branches (`tree/`), multi-base files
(`base_paths`), MemWAL shards (`_mem_wal/` — WAL + SSTable datasets, and the spec warns that GC'ing WAL files WEAKENS
writer fencing, since fencing detects a stalled writer by a put-if-not-exists COLLISION), data overlays
(`data/overlay-*.lance`, referenced from `DataFragment.overlays` not `data_files()`), and blob sidecars
(`data/<stem>/*.blob`). The first four are REFUSED by `maintenance/services/orphans.py`; refusing overlays is what
feature flag 64 requires, not a shortcut.

Overlays ARE writable on pylance 9.0.0 via `LanceOperation.DataOverlay`; pylance just refuses to reopen the result,
which is why the refusal is driven by the feature flags rather than by that seam.

## Files outside the dataset's prefix

A dataset's files do not necessarily all live under its prefix. A named BRANCH is a whole parallel dataset under
`tree/{branch}/` (its own `_versions`/`_transactions`/`_deletions`/ `_indices`; branch names may contain `/`), and
`lance.dataset(uri)` opens only the MAIN branch. A SHALLOW CLONE's data resolves through the manifest's `base_paths[]`
to another dataset root entirely (feature flag 16). Any "list the prefix, subtract what is referenced" logic reports
both as garbage.

Branches are caught by the `tree/` directory probe; base_paths by TWO checks, and both are needed — the consequence (a
referenced path not present locally) plus the MANIFEST FLAG.

## The feature flags are the refusal gate

The manifest's feature flags ARE reachable, and they are the refusal gate.
`packages/lakehouse/src/lakehouse/lancekit/features.py` reads `reader_feature_flags`/`writer_feature_flags` as varints
at protobuf fields 9/10 of `LanceDataset._ds.serialized_manifest()` — pylance exposes neither field but its own pickle
path uses that blob. The masks live in `lakehouse/lancekit/features.py` because `services/maintenance` and
`catalog/services/maintenance.py` both consume them, and a mask widened for one must not silently widen for the other.
Measured on pylance 9.0.0: plain `(0,0)`, `delete()` `(1,1)`, `enable_stable_row_ids` `(2,2)`,
`add_bases`/`shallow_clone` set 16, a committed `LanceOperation.DataOverlay` sets 64.

## Two gates, each asked per verb

TWO GATES, NOT ONE, each asked per verb. `describe_gc_unsupported_flags` against `SUPPORTED_FOR_GC` (= `SUPPORTED` | 16)
gates version reclamation: maintenance's expiry pass and the catalog's `maintenance/run` (`require_reclaimable`; a
version a registered clone reads is kept by the clone's tag, ADR 0198 §1). `describe_compaction_unsupported_flags`
gates compaction alone: the due list will not list a table it refuses, and `version/create` refuses a client's
`Rewrite` through `require_compactable` (the evidence gate). So flag 16 is NOT refused outright: such a dataset is
still expired, because root-scoped operations are safe on a shallow clone while compacting one silently materialises
the base into it. The ORPHAN scan keeps the narrow flags-only `describe_unsupported_flags`/`SUPPORTED` mask, where the
refusal is genuinely required.

## The compaction gate asks about the bases

The COMPACTION gate asks about the BASES, not about the flag — it is the one gate here that is not flags-only.
Refusing every flag-16 dataset would be over-broad by exactly the shape of a table with one external blob prefix:
`initial_bases` registers one external blob prefix, which sets 16 while every data file stays under the dataset's own
root — measured on pylance 10.0.0, compacting that is a merge and nothing more (4 fragments -> 1, 9,445 -> 14,366
bytes locally, base byte-identical, 20/20 payloads still resolving).

A refusal would let such a table gather fragments without end. `features.gather_compaction_bases` therefore takes
three readings and `describe_compaction_unsupported_flags` weighs them; it permits only when all three say no, and
every unknown refuses:

1. `BasePath.is_dataset_root` — the manifest's self-report. A true positive and a useless negative: it is what the
   base's writer declared (`shallow_clone` sets it; `add_bases` writes its caller's value, measured on pylance
   13.0.0), so `add_bases` pointed at a live Lance root may report False. A gate reading this bit alone waves the
   clone shape through.
2. The object store's own answer — `objectfs.is_lance_dataset_root`, i.e. does `<base>/_versions/` exist. Ground
   truth, and the load-bearing signal.
3. `DataFile.base_id` — is OUR data living over there. The only signal that catches
   `write_dataset(..., target_bases=[...])`, where the base is a dataset root by neither reading yet compaction pulls
   the files home (measured: local root 3,540 -> 5,991 bytes, the base's three files orphaned). A
   registered-but-unused bare prefix may be compacted (`add_bases` at an empty prefix); the "the next write may land
   under that base" worry is answered by reading (3) again at the next commit, not by refusing today.

## What a refused table shows

A table the compaction gate refuses is left off the due list, logged `maintenance_compaction_not_due_refused_layout`
at DEBUG (`due.compaction_due`). A pass reports each refusal of its own on the dataset's `maintenance_dataset_outcome`
line and counts it on `maintenance.datasets.refused` by `lance.maintenance.refused_by`
(`table_pass._record_dataset_metrics`) — never inside `error` or `skipped`. A 403, a 404 or a 409 at the credential
door also counts the table on `maintenance.tables.parked`, which `MaintenanceTableParked` pages on, but only while the
table's row still stands as the pass read it: a table dropped, deregistered or renamed while its pass ran is logged at
INFO (`maintenance_table_changed_mid_pass`) and tried again after `retrySeconds`.

## The orphan scan stays flags-only

The ORPHAN scan stays flags-only, and that is not an oversight. Its own consequence check cannot stand in for the
flag: `add_bases` registers a base no `DataFile` resolves through yet, every `base_id` stays `None`, and the scan
passed such a dataset as `checked=True` with orphans named. A scan that names live data as garbage is a different and
worse failure than a rewrite it declined. Flag 64 was only ACCIDENTALLY safe: pylance refuses that open itself, and
the untyped `open:` error it produced is exactly what a pass's lineage layer drops as noise (`table_pass._lane_of`).

Widening `SUPPORTED` is a deliberate edit — it is a whitelist, so a pylance upgrade adding a legitimate flag silently
stops maintaining every dataset that sets it, which is why the refusal counter has to be loud.

## A clone's source is held by a tag

A clone's SOURCE is held by a tag, not a flag (ADR 0198 §1): compacting the source and cleaning up after it deletes
files only the clone references (reproduced), and the source's own manifest carries no flag, so no per-dataset check
can see it. The tag a registered clone holds on the version it reads keeps those files, since cleanup exempts a tagged
version (measured on pylance 13.0.0, `lakehouse.records.clone_sources`); a clone never registered keeps its own tag
through the tag door, as Lance's contract asks.

## A registered clone holds a tag on its source

A compaction of a table a registered clone reads is judged as any other: the clone's tag keeps the version it reads,
whatever the compaction and the cleanup after it remove (ADR 0198 §1, `lakehouse.records.clone_sources`). The register
door takes that tag, `sjobod.clone.<sha256 of the clone's location>`, on the source version the clone's first
transaction (a shallow `Clone`) names, under the source's history fence (`table_bases.admit_clone`,
`clone_sources.take`). It takes one on EVERY table the clone reads through: a clone of a clone reads the first
source's files where they are (measured on pylance 13.0.0), so it tags that source too, at the version its own
source's record pins, and the end of the clone between them releases only that clone's tag.

A clone of a source branch names `<source>/tree/<branch>` and `Clone.ref_name`, and is tagged `(branch, version)` on
the source table. Each `derived_from` entry of the clone's base record keeps the version and branch it pins, because
the clone's own version expiry removes the transaction that says so: a later registration of it tags from the record,
and a recorded root with no pin is refused (400), never admitted untagged.

## Who may register a clone

The caller who registers a clone must hold `can_read_data` and `can_create_tag` on each source, asked in that order
and in the order the clone reads through them (`table_bases.CLONE_RELATIONS`: the clone's owner reads the source's
rows, and the model's `tagger`, who may tag, is no reader; with the read rung alone, any reader would pin the owner's
table), BEFORE the native register (`table_register._require_clone_sources`), so a refused caller leaves no row, mark or
claim: 403 code 15, and for a caller holding nothing on a source one sentence
(`can_read_data required on <source root>`) whether a governed table is at the source's root or not, naming only that
root; 400 when the source no longer keeps that version, 409 code 14 while a reclaim holds its history, or where a chain of
clones would be longer than 8 or a ring.

The clone's `source` edges in OpenFGA, over which the locks of its sources reach it, are written with its row, before its
grants, and again with its base record (`source_edges.stand`; `run-rule-labels-contracts.md`). When a source ends, its locks get
places of their own on the clones that read it (`catalog.services.ended_sources`).

## Ending a clone releases its tag

Every door that ends the clone releases the tag BEFORE it ends the table's row (`base_registry.release_clone_sources`,
`forget_base_record`), and keeps a tag while another table's row holds the location (a clone registered there since
holds one of the same name); a deregister that cannot delete it answers 503 PartiallyAppliedError with the location
still held.

While a tag stands, a destructive drop of the source refuses 409 code 19 (`tables.destroy.require_no_clone_reading`),
a destroying cascade removes each source after the clones it removes with it and refuses 409 code 19 while a clone
outside it reads one of its tables (`clone_sources.destroy_order`), and the trash credentials door vends no session to
delete a trashed source's bytes.

## A failed end is finished by the record its door filed

A failed end is finished by the record its door filed (ADR 0198): each of the four doors ending a clone (deregister, a
destructive drop, a namespace's destroying cascade, a warehouse cascade) files the clone's ending, a row of
`sjobod.clone_endings` keyed by the digest of its decoded location and the filing token (revision 0017;
`catalog.services.clone_ending_records`, `catalog.services.clone_endings`), naming its location, uuid, sources and
whether its base record goes, in the transaction of its mark on the clone's row (a destructive drop and a destroying
cascade through `destroy_table`'s `before_removal`, once every judgement has passed; a deregister and a warehouse
cascade through `table_claims.mark`'s `then`), so a refused mark files none, and deletes it last; a door whose native
call failed leaves it, since no describe tells the clone's row from a same-name registration's; a store that will not
delete a tag leaves it standing, and maintenance's audit asks `GET /management/v1/clone-endings` and
`POST /management/v1/clone-endings/{digest}/{filing}/finish` (rung `can_reclaim_trash`, as the trash doors; audited
`clone_ending_finish`).

The finish acts once a request's lease (`request_lease.LEASE`) has passed since the filing and no other finish has
held it for less than that, both on the database's clock, and takes it over in one conditional `UPDATE`
(`clone_ending_records.take_over`: the finish that loses answers 409 code 14), judged on the row holding the location
as it reads it (`table_rows.at_path`):

- another table's, it releases nothing and leaves the ending (409 code 19);
- the clone's, marked residue by a destroying drop, it releases the tags and leaves the base record and the row to the
  table's purge, whether bytes are left or not: only they name the files in its data directories;
- the clone's, filed by its own registration, it releases the tags only where the clone's base record names fewer
  sources than the ending;
- the clone's otherwise (its door never removed it, or is still at work), it releases nothing and leaves the ending
  (409 code 19), removing it with nothing released only once the clone has stood a day past the filing
  (`STANDING_BOUND`);
- no row, it releases each source's tag and the base record where the bytes went, and deletes the ending last while it
  still holds it.

A registration at a location where an ending stands is refused 409 code 14 in the transaction that writes its row
(`clone_endings.refuse_registration_while_ending`), so no finish can release a new clone's tags and no row is left.

## A door ends only the row it marked

No request ends a row another request's step holds: `table_claims.end` and `settle` land only on the row the request's
own step is owed on (`owed_by`), so the register undo, the deregister, the warehouse cascade and the create and
declare undos end only the row they marked; a drop ends nothing by name, and the trash's end
(`object_endings.end_trashed`) ends the trashed table's row by its uuid; a table's `sjobod.data_directories` rows go
with its row.

The finish forgets a base record only where the door meant the bytes to go and no dataset stands there. No reader
judges a clone gone.

## A branch's directory holds only its own files

A branch's directory holds only that branch's files, and that is Sjöbod's rule, not Lance's
(`lakehouse.lancekit.branch_layout`). The format joins the name verbatim, so `a/b` lives inside `tree/a/` and
`a/_versions` inside `a`'s own version directory, and Lance reads whatever lies under a branch's directory as that
branch's (measured on pylance 12.0.0: a reclaim of `a` deleted `a/_versions`'s manifests; deleting `a/_versions`
deleted `a`'s history). So the create door refuses a layout segment (400) and a name that nests with an existing
branch (409, code 19); a branch-maintain vend grants only
`tree/<b>/{_versions,_transactions,_deletions,_indices,data}/*` and a branch-write vend only what a commit stages
under `tree/<b>/` (`table_layout.WRITER_PUT_GLOBS`); delete goes through nested branches deepest first, announcing
each it removes as `table_branch_deleted` with its incarnation, refused whole (409) when a branch outside them is
forked from one; every reclaim (expiry's `nested_branch` gate, `maintenance/run`, `version/delete`) refuses a branch
with another inside it; and a table's pass lists its branches from its refs (`table_pass._datasets_of`,
`branches.list()`), never by walking `tree/`.

## A deleted branch is hidden until its deadline

A deleted branch is hidden whole until its deadline (ADR 0229, ADR 0230). Where the table's warehouse keeps drops for
a while (its delete profile, else `LANCE_TRASH_GRACE_DAYS`), `branches/delete` writes a row of
`sjobod.hidden_branches` (`catalog.services.hidden_branch_rows`, a child of the table's `sjobod.governed_objects` row
under `ON DELETE CASCADE`) owing the hide and holding the reference file's text, tags the version the branch was cut
from (`sjobod.trash.<digest>`, refused at the tag doors as `sjobod.clone.*` is), deletes the reference file, and only
then clears the row's step (`tables.hidden_branches.hide`; the file's name is `branch_layout.ref_file_name`).

A destroyed branch's files are gone, and a branch recreated where it was cut holds none of its commits;
without the tag the parent's cleanup deletes files the hidden branch reads (both measured on pylance 14.0.3; the
format says nothing of a directory without its reference file). A hidden branch has no reference file, so Lance
refuses its checkout ("Ref not found", measured on pylance 15.0.0) wherever a door opens it (404 code 22), and a
create under its name, around it or inside it answers 409. A branch it was cut from is not deleted meanwhile (409
naming it).

## Restoring, listing and purging a hidden branch

`POST /management/v1/table/{id}/branches/restore` (`can_drop`) claims the rows in one statement (owing nothing, inside
the deadline) and puts each back with each hidden branch inside it.
`POST /management/v1/table/{id}/branches/deleted/list` (a metadata read, by its last segment) lists the rows owing
nothing inside their deadline, with the cut point and the deadline and no person's id, and answers as `grace_days` how
long a branch deleted now is kept, 0 where it is deleted for good.

The `catalog-branch-trash` timer (`catalog.api.branch_trash`) completes or undoes a step a request left owed past its
lease (`hidden_branches.settle`), then destroys the branch of each row past its deadline, under the
table's history fence for hidden-branch work (`hidden_branches.purge`), which excludes every other holder, a reclaim
included. An undrop returns a table's row to a live object's instead of deleting it, so its hidden branches stay; the
table's ending deletes them with its row.

Every door that ends a branch destroys it through `catalog.core.branch_refs.destroy_branch`, never Lance's
`branches.delete`: that removes the highest directory under `tree/` that no listed branch uses, and with it the hidden
branches beside and inside the ended one (pylance 15.0.0). The helper refuses a branch that a tag names or another is
forked from, as Lance does, deletes the branch's own files and no other's, and then its reference, so a delete that stops
before that is finished by the next, whether that one hides or destroys. It then deletes the files once more, for a writer
that committed meanwhile; if that fails on a listed branch, such files stay.

`?purge=true` on the delete destroys at once, and `catalog.branchTrash.enabled=false` (`LANCE_BRANCH_TRASH_ENABLED`)
makes every branch delete final without touching the table trash. Recording an erasure deletes every hidden branch of
the table at once (`hidden_branches.purge_all`), and until its release has run a branch delete on that table destroys
and no restore is served (`erasure_release.in_flight`, one read of both tables); a deregister purges them too, and
answers 409 while maintenance reclaims the table or a branch step holds its history.

A hidden branch's `table_branch_deleted`, and its `table_branch_created` with `restored: true`, is owed in the
transaction of the row write that makes it true (`hidden_branches.Telling`, `sjobod.events_owed`), whoever writes it
(a door, the timer, an erasure or a deregister), named on the loop before the step enters the threadpool. Pinned by
`tests/integration/test_a_deleted_branch_is_kept_whole_until_its_deadline.py`.

## A tag names a version within one branch

A tag names a version within ONE branch's history, so no reader takes its version alone. A tag file records `branch`
beside `version` (`lance_docs/lance/format/table/branch_tag.md` § Tag File Format), branch histories are numbered
independently, and pylance's `tags.get_version` answers the version alone (measured on pylance 13.0.0: a tag on
`("work", 3)` answers 3). Every catalog reader resolves a tag through `tables.refs.tag_reference`, which reads both.
DescribeTable refuses a tag on a branch with the code `branch` gets (406, code 0), since DescribeTableResponse has no
field to name the branch. Pinned by
`tests/integration/test_moto_s3.py::test_describe_at_tag_resolves_via_the_catalog`.
