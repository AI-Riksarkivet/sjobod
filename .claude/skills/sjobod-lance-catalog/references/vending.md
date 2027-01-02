# Vended credentials, external bases and classified columns

What a credential may do, who is vended one, and what is never vended.

## Each vend is a session of its own

Each vend is a session of its own (ADR 0170): the catalog exchanges its OWN projected ServiceAccount token through STS
`AssumeRoleWithWebIdentity` with that session policy, named for the verified caller (`vending.role_session_name`: the
subject made readable, ending with a digest of it, so two callers never share a name), and a refused or unanswered
exchange answers 503 code 17 (`vending.vend_or_refuse`). The catalog holds no store key: its own IO signs with an
hour's session of the same token, renewed at half life (`lakehouse.storage.store_session`), so a running catalog never
needs a restart for its credential.

## What each tier may do

A vend's tier is one FGA rung's allow-list over the Lance layout (`vending.build_session_policy`). Every tier lists
and gets `<prefix>/*`. `write` (`can_write_data`) is a managed-versioning writer (ADR 0157): put on what a commit
needs under the ref it writes (`lakehouse.lancekit.table_layout.WRITER_PUT_GLOBS`: `data/`, `_transactions/`,
`_deletions/`, `_indices/` and a staged `_versions/<n>.manifest-<uuid>`) and an explicit Deny on every final manifest
under it at any depth (`*.manifest`); nothing under `_refs/`, no version hint, no delete.

The table's own write credential also puts under `tree/*` (ADR 0164): a stock client opens a branch with the table's
`DescribeTable` and stages the branch's commits with it, and `can_write_data` writes every branch. Measured on MinIO
`RELEASE.2025-04-22T22-12-26Z`, that grant leaves a write credential fitting a table prefix of 89 characters at a
63-character bucket, inside a 2,048-byte session policy; RustFS enforces the same 2,048-byte limit, counted after it
re-serialises the policy, and its boundary is unmeasured (`sjobod-rustfs` §2).

The catalog sends the policy as compact JSON and refuses one past 2,048 characters before any exchange, 500 code 18
titled `SessionPolicyTooLongError` with its length and the limit as extension members; with `vending.encryption`
naming an SSE-KMS key (its key ARN, refused at boot otherwise) every tier's session may `kms:Decrypt` with that key,
and write, maintain and probe also `kms:GenerateDataKey`, only through S3 (`kms:ViaService`). The warehouse create
door's probe then writes and reads back an object encrypted with it (`encrypted_write`), so a store whose role holds
no grant on the key is refused 400 code 13.

The Deny is load-bearing, measured on MinIO and enforced by RustFS's Deny-first evaluation (R3): the staged Allow also
matches `<n>.manifest-<uuid>.manifest`, which pylance reads as a final manifest, and `tree/*` reaches every branch's
`_versions/`. The catalog finalizes what the writer staged (`version/create`, `version-create.md`).

## The spec doors vend the highest tier

The spec doors vend the highest tier FGA grants the caller (ADR 0156 C3, `write_doors.spec_vend_tier`):
`DescribeTable` and `DeclareTable` vend unless the request sets `vend_credentials` false (unset, the spec lets the
server decide), write on `can_vend_write` or on `can_vend_read` with `can_maintain` (a
compaction job's rungs, whose commits `version/create` admits for a compaction alone, ADR 0162, and whose puts can
overwrite a committed data file as a writer's can), read on `can_vend_read`, otherwise none. Under a permit read is the
highest tier and 900 seconds the lifetime, and none is vended that would outlive the permit (ADR 0244).

No client is vended a credential for a table that reads another table's files, as a clone reads its source's
(`VendableBases.reads_another_table`): whoever may read the clone may not therefore read the source, and the store would
open all of it. The spec doors answer without a key, also when one is asked for, and the management door answers
`mode: server_mediated`. Pinned by `test_no_credential_for_a_clone_opens_the_table_it_reads_through`. The settings refuse a
data base that holds the estate's root. One in a warehouse's bucket is logged at start (`data_base_in_a_warehouse`), since
tables may have files there already.

Every mint, at all three doors, writes the `vend_credentials` audit record with its `tier` and `door`. A stock client
opening through the namespace therefore signs with the vended credential, not its own
(`services/catalog/tests/test_a_stock_client_opens_on_the_vended_credential.py`). The endpoint a vend names is
`LANCE_S3_VENDED_ENDPOINT` (chart `vending.endpoint`), else the catalog's own `LANCE_S3_ENDPOINT`: pylance applies
vended options over the client's own, so an off-cluster writer reaches only what is vended. The dev estate vends the
RustFS fixture's node port (`DEV_VENDED_ENDPOINT`); the warehouse scope probe keeps the catalog's own address.

Under `web_identity` both spec doors name the store in an answer that holds no key too
(`CredentialVendor.store_options`), since a stock client that is not told it asks AWS for the bucket.

## The maintain and probe tiers

`maintain` (`can_vend_maintain`) gets and deletes on the whole prefix for cleanup and puts nothing of the table (ADR
0204: maintenance's commits are the catalog's, at its maintainer doors), with an explicit Deny of delete on
`<prefix>/_refs/*` (`lakehouse.lancekit.table_layout.REFS_GLOB`), plus get/delete on
the table's own data directories, those of its declared bases its base record holds as `data` entries
(`vending.VendableBases`); a base of another table is in the policy of no tier.

The warehouse scope probe signs with `probe` (`vending.SessionTier`): get, put and delete in its probe prefix, which
no door vends, since a door's `tier` query takes only `vending.Tier`. The management vend door admits by the one rung its
tier names, never either, and asks the tier's `rungs.VEND_FILES_RELATIONS` in the same call, which decides whether it answers a
key.

## Who holds the maintain tier

The maintain tier opens to `can_vend_maintain` alone, under a lock too (ADR 0156 C4): the model's `maintenance`
relation, which the catalog writes for `LANCE_FGA_MAINTAINERS` on every warehouse (`cascade_tuples`, backfilled at startup; on the
estate's own warehouse, which has no record, the declaration converge) and no door hands out: the raw tuple door refuses a
write of it (403), and the lock repair (`lock_repair._Repair.maintenance_on`, every 300 s) takes it with an alarm from whoever
is neither in the list nor an own account of the release, which only a start changes (two releases in a rollout would undo each
other). The list holds
principals, maintenance's service-account principal (`kubernetes~system:serviceaccount:<ns>:<release>-sa-maintenance`,
`lance.saSubject`), each written as the user it is (`fga_ids.user_object`); a bare name in it is refused when the
catalog's settings are read.

An owner is a maintainer and keeps the maintainer doors, and is not vended the tier. The tier gets and deletes on the
table's prefix but `_refs/` and puts nothing at all (its hold of the table's history is a row of the catalog's
database): maintenance's one commit is the catalog's, at the maintainer door `maintenance/disarm` (ADR 0204), and the
warehouse scope probe signs with a `probe` tier of its own, which no door vends.

The management door refuses the tier 409 code 19 for a table whose maintenance policy keeps its whole history
(`cleanup_enabled` false, `lakehouse.records.maintenance_policies.PolicyRecord.keeps_whole_history`, gate
`require_reclaimable_history` in `api/v1/endpoints/credentials.py`) or is there and cannot be read as a policy (it may
be the hold, and no retry reads it otherwise), and 503 code 17 when the store did not answer the policy read; and
maintenance's probe asks no vend for such a table.

## A locked table

`can_vend_read` and `can_vend_write` are the reader's and the writer's rung on a table no lock lies on or above, so under a
lock nobody holds them (ADR 0245). Whom the locks have cleared and do not name for upkeep still passes the door and is answered as for a classified
column: the spec doors name the store and give no key, also to one who asks, and the management door answers
`mode: server_mediated`. It reads and writes through the catalog's own doors. Whom a lock has not cleared is refused as
before, `can_read_data` or `can_write_data` named. A spec door asks `can_read_data` only after a request with
`vend_credentials` true that found no tier, to tell the two apart (`table_credentials._require_rows`).

`can_vend_upkeep` is the exception: a reader and maintainer that every lock on the table names for upkeep, and nobody on a
table without a lock. It gives the account what it would be given without the locks (`write_doors.tends_under_locks`, asked once
a request and never under a permit): at the spec doors the write tier, to compact with, and at the management door a read
credential. That door's write tier still asks `can_write_data`, which a compaction job lacks with or without a lock, and its
maintain tier `can_vend_maintain`. Such an account is a client like any other, so a classified column, a clone or an
unreachable base gets it no key, and every `vend_credentials` record of a key given this way carries the locks (`audit.lock`).

## External blob bases

An external blob base is per table, on request, and never vended. A create registers one only when the request names
it in the door's `external_blob_base` query parameter (never a schema or property key, which is refused), inside a
`LANCE_EXTERNAL_BLOB_BASES` entry approved for the table's warehouse and outside the governed root and buckets (the
catalog's root, reserved and warehouse-claimed buckets: `table_bases.requested_external_blob_base`); a
plain create registers none, so Lance refuses its `Blob.from_uri` rows. Each approved base names its warehouses, and
nothing admits a free pointer: `LANCE_EXTERNAL_BLOB_BASES` is a JSON object, base URI to warehouse ids (chart
`vending.externalBlobBases`, a map whose schema refuses an entry naming none), so a source approved for one tenant is
not one another tenant's creator registers a base over; the blob door reads a pointer with the catalog's own identity
and network position.

`version/create` accepts a kind-3 descriptor only through a base the table's RECORD holds as `external_blob`, never
one merely configured or in the manifest. A vend drops every pointer base (recorded `external_blob`) from the grant
and still vends direct; external bytes are served by the blob door.

The doors that read or vend judge a base by the table's record alone (`BaseJudge.from_settings`): an approved entry
admits a base only where a door records it, the create naming it or the register door, which asks the entries approved
for the table's warehouse. Neither an entry nor the record sanctions an external blob base that reaches governed storage,
asked at every judgement (`BaseJudge.judge`, `GovernedStorage.covers`), since a bucket can become a warehouse's after the
base was recorded; a bucket holding a table's recorded `data` base counts as governed too (`dependencies._holds`). A base planted inside an
approved entry past every door is therefore sanctioned by nothing and refuses the table (409 code 19); maintenance
keeps configuration's standing for protection.

A pipeline deriving a table from one names its upstream's base as `external_blob_base` on the create. The vendor's
allowlist is `LANCE_MULTIBASE_DATA_BASES` alone. Pinned by
`tests/integration/test_an_external_blob_base_is_authorized_per_table.py` and the planted-base case of
`test_a_forged_fragment_is_refused_and_the_table_is_unchanged.py`.

## An overwritten file is detected

A put over an existing key is the residue no session policy can refuse, so it is DETECTED (ADR 0184): every catalog
commit records each file it adds under the table's root (data files, blob sidecars, deletion files, index files and
its transaction file), with the ETag and size the store answers, before its version is announced (rows of
`sjobod.committed_files`, `lakehouse.records.committed_files`, one a file, written by `version/create` before it
judges a stock commit's files, by `commit_stamped` before its finalize, and by the create door's write of a new table
and an unkeyed append, which Lance commits itself, just after it lands, logging `committed_files_unrecorded` at ERROR
and counting `catalog.committed_files.unrecorded`, which warns, when that write fails or a create's outcome stays
unknown), and each pass of the table reads every recorded file again against one listing of the table's root
(`maintenance.services.committed_files`, `lakehouse.storage.stored_objects.listed_identities`: a request per thousand
objects rather than a HEAD per file), the table's rows read in one query (`committed_files.of_table`), and a reclaimed
commit's rows forgotten on maintenance's own role.

The store's event of a write under the table (on `store.events`, which the store's operator configures per bucket,
`objectStore.events`) holds that pass `commitPassDelaySeconds` out (`maintenance.services.store_events`, ADR 0198
decision 3); a delete is not acted on, and the table's daily recheck backs up an event that never arrives. A recorded
file held with another ETag or size, or gone while a retained version names it, is named in `overwritten_files`,
logged `committed_file_overwritten` and counted `maintenance.files.overwritten`, which pages
(`CommittedFileOverwritten`).

A record is forgotten only once no retained version names its files and the store holds none of them. The platform
store keeps object versions to restore it (`sjobod-rustfs` § 8). Prevention waits on upstream: stock pylance sends
`If-None-Match` only on manifests, and object_store has no conditional multipart. A file named through a base is not
recorded, since no vend puts there, and a registered table's files are recorded only from its first commit through the
catalog.

The table size door (`GET /management/v1/table/{id}/size`, `catalog.services.tables.sizes`) sums the same rows for the
files main's latest version names, and answers `complete: false` where one of them has none and the version has a blob
column or its manifest gives no size for the file.

## A classified column is never vended raw

A classified column is never vended raw. A label is field metadata `sjobod.classification`, set and cleared only
through `update_field_metadata` under `can_classify` (plus `can_apply` on each value). Classifying is not writing (ADR
0225): a body that changes `sjobod.*` keys and nothing else asks `can_classify` in `can_write_data`'s place (the
router's `write_doors._classifies_only`), so a classifier holds no writer rung; any ordinary key or a `replace` asks
`can_write_data` too. Both vend doors (`/management/v1/table/{id}/credentials`,
`DescribeTable(vend_credentials=true)`) answer server-mediated when `vending.classified_in_any_ref` finds a label on
any field, nested ones included, on main or on any branch: a credential for any ref reads every ref's files (a stock
client opens a branch with the table's credential; a branch reads its parent's fragments through a base,
`lance_docs/lance/format/table/layout.md` § Shallow Clone).

## A label never leaves a field another way

A label never leaves a field another way: `alter_columns` and `drop_columns` commit with `keeps_labels`
(`tables.commits.commit_stamped`), which refuses 400 a commit losing or changing a field's `sjobod.*` keys by Lance
field id (a same-type re-type re-mints the id with no metadata, measured on pylance 13.0.0), as `version/create`
already refuses for a stock commit; an `add_columns` or `update` expression asks `can_classify` unless Lance plans it
on an empty table without the labelled columns and every column whose name differs from one only in case, since Lance
falls back on such a name (`tables.commits.expressions_that_may_read_a_label`), so a mistyped one on a labelled table
asks it too, and so does one that is exactly a labelled column's name, which Lance reads as that column whatever it
means in SQL; judged on each version the write plans on, before it reads that version (`door_gates.label_copy_judge`);
and a create, through the door (on the parent namespace's `can_classify`) or a first `version/create` (on the
table's), that carries a label asks what labelling asks.

A vend whose table cannot be opened is refused, never read as unlabelled (`vending._open_vended_main`): an outage
answers 503 (code 17) and a committed version that does not open 500 (code 18); only a table holding no committed
version (`table_paths.holds_a_version`) has no labels. Pinned by
`services/catalog/tests/test_a_classified_column_is_never_vended_raw.py`. Nothing here judges a copy made outside the
catalog by a writer who reads the column.

## Tenant isolation tests

Tests attack the credential-level tenant isolation: `services/catalog/tests/test_vending.py` evaluates the
cross-tenant read/write against the session-policy document the vendor really builds (IAM semantics, per tier, with
two negative twins — B still reaches B's own table, and a read-tier credential cannot write its own), and
`tests/e2e-py/test_credential_isolation_e2e.py` drives the real attack with vended credentials at table scope (LIST
and PUT against a sibling table in the same bucket, and a read-tier PUT into its own table; env-gated).

The offline half deliberately mocks no store: moto does not enforce inline session policies. Byte-placement isolation
stays proven by `test_warehouse_routing.py` / `test_warehouses_e2e.py`.
