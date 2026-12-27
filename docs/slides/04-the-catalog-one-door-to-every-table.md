---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 4 of 13" -->

# The catalog: one door to every table

## The ordinary Lance library works, and every commit passes the catalog

<!--
How the catalog answers, names, stores and guards tables, and how a Lance library that knows nothing of Sjöbod writes through it. Assumes
deck 3: a version is a manifest file, and the writer that creates that file first has committed.

Requests, answers, rows and call traces were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA, with
pylance 15.0.0 as the client. The object store and the bus were the test suite's stand-ins. The stand-in store issues credentials and does
not enforce their policies. The milliseconds show order and proportion on one machine, not what a cluster does. Ids are shortened with …

Sources: `docs/architecture/catalog.md`, `docs/API.md`, `services/catalog/src/catalog/main.py`
-->

---

# One request, and what it settles

<div class="cols">
<div>

<pre><code>POST /v1/table/research$bronze$recordings/describe<i>1</i>
Authorization: Bearer eyJ…<i>2</i>

{}</code></pre>

<ol class="marks">
<li>Object, whole name, action: the grammar of nearly every door. <code>$</code> separates, and any other <code>delimiter</code> is refused, 400.</li>
<li>Alice's own token. Alice holds no key to the store.</li>
<li>Where the table is. The name is not in the path.</li>
<li>A credential for that directory alone, made for this answer.</li>
<li>The id everything else is kept under.</li>
<li>Tells a Lance library to commit through the catalog.</li>
</ol>

</div>
<div>

<pre><code>200
{ "table": "recordings",
  "namespace": ["research", "bronze"],
  "location": "s3://research-2202544f/
               77d3b941-86d5-4718-…",<i>3</i>
  "storage_options": {
    "aws_endpoint": "http://…",
    "aws_region": "us-east-1",
    "aws_access_key_id": "ASIA…",<i>4</i>
    "aws_secret_access_key": "…",
    "aws_session_token": "…",
    "expires_at_millis": "17983…" },
  "properties": {
    "sjobod.uuid": "77d3b941-…" },<i>5</i>
  "managed_versioning": true }<i>6</i></code></pre>

</div>
</div>

**The door is Lance's own, not Sjöbod's.** A Lance library that is given a `namespace_client` sends this request by itself, and nothing of Sjöbod's is installed in Alice's job. After it, the library reads and writes the files in the store directly.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/tables.py · describe_table</p>

<!--
Captured; six of the storage options and `table_uri` are left out, and the key is not shown.

DescribeTable is an operation of Lance Namespace, the specification the Lance project wrote for how a client talks to a catalog. Sjöbod
ships no client library: pylance and lancedb speak this already.

The credential comes without being asked for, because a Lance library that is given none signs with whatever its environment holds.
`"vend_credentials": false` leaves it out. If one cannot be issued and the caller did not ask, the answer still comes, without it.

The delimiter is fixed because the permission is asked for the object that the name splits into. Two readings of one name would let a caller
be judged on one table and act on another.

Sources: `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `lance_docs/ns_catalog/spec.yaml`, `docs/adr/0020-feature-gap-minor-deviations-1-7-the-spec-deviation-register.md`
-->

---

# 54 operations, and eight it refuses

<table class="plain tight">
<tr><td><strong>the specification's</strong></td><td></td><td><strong>answered</strong></td><td><strong>refused, 406 code 0</strong></td></tr>
<tr><td>namespaces</td><td><code>/v1/namespace/{id}/…</code></td><td>create, list, describe, drop, exists, table/list</td><td></td></tr>
<tr><td>tables</td><td><code>/v1/table/{id}/…</code></td><td>declare, register, describe, exists, rename, drop, deregister, restore, stats, 2 for metadata, and the list of all</td><td>batch-commit</td></tr>
<tr><td>rows</td><td></td><td>create, insert, merge_insert, update, delete, query, count_rows, 2 for plans</td><td></td></tr>
<tr><td>columns</td><td></td><td>add, alter, drop</td><td>backfill_column</td></tr>
<tr><td>versions, tags, branches</td><td></td><td>4, 5 and 3</td><td>version/batch-create</td></tr>
<tr><td>indices</td><td></td><td>list, stats, drop</td><td>create_index, create_scalar_index</td></tr>
<tr><td>the rest</td><td></td><td>transaction/describe</td><td>transaction/alter, 2 for materialized views</td></tr>
</table>

**A refusal says what to do instead.** For an index: *"the catalog builds no index. Build it on your own compute: open the table through this catalog and call pylance's create_index or create_scalar_index"*.

<p class="src">lance_docs/ns_catalog/spec.yaml · docs/catalog-openapi.json, compared path by path</p>

<!--
Counted for this deck by comparing the two files. A test does the same comparison, so an operation the specification gains is noticed.

Beside these stand 149 operations of Sjöbod's own under `/management/v1/`: projects, grants, credentials, provenance, erasure and more. A
Lance library calls none of them. The two families are kept apart so that nobody takes an addition of Sjöbod's for something another catalog also answers.

Where Sjöbod does otherwise than the specification says, ADR 0020 has a register: six open entries. One more is outside it, in
ADR 0148: a client that asks for a credential on a table with a classified column gets none.

Why a catalog of one's own? ADR 0107 compared the existing ones in July 2026. The table was a pointer to them, or they served a part of the
operations, and none judged a Lance commit. That has not been measured again for this deck.

Sources: `lance_docs/ns_catalog/spec.yaml`, `docs/catalog-openapi.json`, `tests/integration/test_spec_conformance.py`, `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`
-->

---

# A name, a directory and an id

<div class="cols">
<div>

<p class="filename">s3://research-2202544f/__manifest, a Lance table</p>

```text
object_id                    type       location
research                     namespace
research$bronze              namespace
research$silver              namespace
research$bronze$recordings   table      77d3b941-…
```

Lance's own directory catalog: one row for each name in the warehouse. **It answers "which directory?"**

</div>
<div>

<p class="filename">Postgres, sjobod.governed_objects</p>

```text
object_uuid        77d3b941-86d5-4718-a1d2-…
kind               table
name               research$bronze$recordings
claimed_path       research-2202544f/77d3b941-…
catalog_laid_out   t
revision           1
owed_step
```

Sjöbod's own: one row for each table. **It answers "which table is that, and is anybody changing it?"**

</div>
</div>

<table class="plain tight">
<tr><td><strong>if the name were the key</strong></td><td><strong>what breaks</strong></td></tr>
<tr><td>in the path</td><td>pylance writes it one way and answers it percent-encoded</td></tr>
<tr><td>in the credential's policy</td><td>an encoded prefix matches no file, and a long name does not fit in 2 048 characters</td></tr>
<tr><td>in a permission</td><td>OpenFGA refuses an object with a space in it</td></tr>
</table>

<p class="src">docs/adr/0173 · packages/lakehouse/src/lakehouse/records/table_rows.py · TableRow</p>

<!--
Both captured. The namespaces' ids are in the `metadata` column of `__manifest`, as `sjobod.uuid`; that column and an empty one are left out.
Of the Postgres row about twenty columns are left out, for protection, trash and the like.

The first part of a name is its warehouse, and a warehouse is a bucket. So two warehouses can use the same names, and `__manifest` lies in the
bucket it describes. The project stands above the warehouse and is not in the name.

A table made again under a dropped name has a new id, so a right given on the old one does not open it. Rights on the namespace above still hold.

Turned down in ADR 0173: a column of `__manifest` for the id, since pylance's own writes drop the column; an id inside the dataset; ids in the
order of time, since tables made together would share the start of their paths.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`, `packages/lakehouse/src/lakehouse/records/table_rows.py`, `lance_docs/ns_catalog/catalog/dir/index.md`
-->

---

# From the name to the credential

![w:1130](assets/04-describe.svg)

**The name is read once, and all the rest goes by the id.** Were the table replaced meanwhile, the second look at the row finds another id: 409.

<p class="src">services/catalog/src/catalog/services/table_claims.py · resolve · one describe of Alice's, traced</p>

<!--
Captured. The last question went out 37 ms after the request came in. The table had been described just before, so its newest manifest was in the catalog's
cache and only the listing was asked for again.

Nothing in the catalog remembers that a name led to a table: each request reads `__manifest` and the row. That is what lets any replica answer.

`can_write_data` is asked beside `can_get_metadata` because the credential is the strongest the caller has a right to. Both are asked with
HIGHER_CONSISTENCY, past OpenFGA's cache (deck 6).

The branches are listed because one credential reads the files of them all, so a classified column on any branch counts.

Sources: `services/catalog/src/catalog/services/table_claims.py`, `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/authz/write_doors.py`
-->

---

# One place, one table

<div class="cols">
<div>

<p class="filename">register asks before it writes a row</p>

<pre><code>SELECT pg_advisory_xact_lock_shared(…),<i>1</i>
       …,
       pg_advisory_xact_lock(…);

SELECT name FROM sjobod.governed_objects
WHERE claimed_path = ANY ('{b,
          b/import,
          b/import/field-day}')<i>2</i>
   OR (claimed_path &gt;= 'b/import/field-day/'
  AND claimed_path &lt; 'b/import/field-day0')<i>3</i>
…</code></pre>

<ol class="marks">
<li>Shared on <code>b</code> and <code>b/import</code>, exclusive on the place itself. Overlapping claims wait for each other, others do not.</li>
<li>The place, or one that contains it.</li>
<li>Anything inside: <code>0</code> is the byte after <code>/</code>.</li>
</ol>

</div>
<div>

<table class="plain tight">
<tr><td><strong><code>register</code> with location</strong></td><td><strong>answer</strong></td></tr>
<tr><td><code>import/field-day</code></td><td>200</td></tr>
<tr><td>the same, under another name</td><td>400 another table's</td></tr>
<tr><td><code>import/field-day/data</code></td><td>400 another table's</td></tr>
<tr><td><code>import</code></td><td>400 another table's</td></tr>
<tr><td><code>import/field*</code></td><td>400 a wildcard in a policy</td></tr>
<tr><td><code>import/../import/x</code></td><td>400 no such spelling</td></tr>
<tr><td><code>77d3b941-…</code></td><td>400 the catalog's own layout</td></tr>
<tr><td>a table without stable row ids</td><td>400 Lance cannot add them</td></tr>
<tr><td>a table in file format 2.1</td><td>200, it stays 2.1</td></tr>
</table>

</div>
</div>

**Registering gives existing files a name and copies nothing.** So the place must be nobody else's: Lance's directory catalog lets two names hold one directory, and dropping one of them would delete the other's rows.

<p class="src">services/catalog/src/catalog/services/table_rows.py · _hold_prefixes, _overlapping_holder</p>

<!--
All nine answers were captured, the seventh with another id. The SQL is what the catalog sent, with its parameters filled in, `b` for the bucket, and the lock
statement written out; the second half, left out, asks the same of `sjobod.data_directories`.

Measured before the rule existed (ADR 0097): eight renames of one table at once all succeeded, and left eight names on one directory.

A unique index alone would stop two tables at the same place. It cannot stop one inside another, hence the locks.

A place that holds no dataset is accepted too, as a name that is declared and has no version yet.

A shallow clone reads another table's files. Registering one needs the right to read that table and to tag it, and the catalog puts a tag on
the version it reads.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `services/catalog/src/catalog/services/table_bases.py`, `docs/adr/0097-one-dataset-location-has-one-holder-and-the-purge-spares.md`
-->

---

# A rename touches none of the table's files

<div class="cols wide-left">
<div>

<pre><code>UPDATE sjobod.governed_objects<i>1</i>
   SET owed_step = 'rename', owed_by = '5b47df8d…',
       revision = revision + 1,
       owed_detail = '{"destination": ["research",
         "bronze", "pier_recordings"], …}'
 WHERE object_uuid = '77d3b941-…' AND revision = 1
   AND owed_step IS NULL AND dropped_at IS NULL
   AND protected IS false;

PUT __manifest/_versions/…609.manifest   -- name out<i>2</i>
PUT __manifest/_versions/…608.manifest   -- name in

UPDATE sjobod.governed_objects<i>3</i>
   SET owed_step = NULL, revision = revision + 1,
       name = 'research$bronze$pier_recordings', …
 WHERE object_uuid = '77d3b941-…'
   AND owed_step = 'rename' AND owed_by = '5b47df8d…';</code></pre>

</div>
<div>

<ol class="marks">
<li>The judgement. Of two renames at once, one finds <code>revision = 1</code>; the other changes no row and is told 409.</li>
<li>Two Lance commits. Between them <strong>neither name leads anywhere</strong>, and a reader is told 404.</li>
<li>Only the request that marked the row clears it.</li>
</ol>

<table class="plain tight">
<tr><td><strong>after it</strong></td><td></td></tr>
<tr><td>uuid, directory</td><td>the same</td></tr>
<tr><td>names, sizes, checksums of the files</td><td>the same</td></tr>
<tr><td>Bob's grant</td><td>opens the new name</td></tr>
<tr><td>the old name</td><td>404, code 4</td></tr>
</table>

</div>
</div>

**It takes as long for a terabyte as for three rows.** Moving to another namespace of the warehouse works the same way, and first moves whom the table inherits its rights from.

<p class="src">services/catalog/src/catalog/services/tables/rename.py · rename_table</p>

<!--
The statements were captured and are shortened. The catalog is asked for `can_drop` on the table and `can_create_table` on the namespace first,
and the rename is announced on the bus after the last statement.

Why not one transaction? `__manifest` is a Lance table in the bucket, and the row is in Postgres. No transaction covers both, so the row
says what is owed until both agree. The next slide is what happens when nobody finishes.

Lance's directory catalog has no rename. It has "deregister" and "register", and two deregisters of one name both succeed there, which is why it
cannot be the judge.

The inheritance moves before the name does. In the other order, everyone with access to the old namespace could read the table under its new
name for a moment.

Sources: `services/catalog/src/catalog/services/tables/rename.py`, `services/catalog/src/catalog/services/table_claims.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# When a rename stops half-way

![w:1130](assets/04-rename.svg)

**The row says that something is owed, and `__manifest` says how far it came.** A timer in the catalog looks every 30 seconds for steps older than 15 minutes, and needs nothing from the request that died.

<table class="plain tight">
<tr><td><strong>what the timer meets</strong></td><td><strong>what it does</strong></td></tr>
<tr><td>another table took the new name meanwhile</td><td>registers the old one again</td></tr>
<tr><td>both names are taken</td><td>logs <code>name_step_rename_without_a_name</code> and fails every tick, until an operator frees one</td></tr>
<tr><td>the request was only slow, and comes back</td><td>its own last <code>UPDATE</code> finds the step gone: 409, "describe it"</td></tr>
</table>

<p class="src">services/catalog/src/catalog/api/name_steps.py · _settle_a_rename</p>

<!--
Read from the code, not captured: the lease is 15 minutes. The timer does the same as in the first row when the new name's namespace is gone.

15 minutes is `request_lease.LEASE`. It is far longer than a rename takes, so a request that is alive is not overtaken.

The same scheme carries create, register, deregister, drop and undrop. Deck 10 has the timer itself, and how the replicas agree on which of
them runs it.

A rename whose new name was refused after it was registered records `undoing` in the detail, and then the timer takes it back even where the new
name stands.

Sources: `services/catalog/src/catalog/api/name_steps.py`, `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/services/request_lease.py`
-->

---

# An append by a library that knows nothing of Sjöbod

![w:1100](assets/04-append.svg)

**The rows go straight to the store, and the version is made by the catalog.** `lance.write_dataset(rows, namespace_client=catalog, table_id=[…], mode="append")` is all the client wrote.

<p class="src">pylance 15.0.0 against the catalog, both ends recorded</p>

<!--
Captured with a recording proxy in front of the catalog and two in front of the store. Left out: one listing of `_versions/` by the client, and
the catalog's reads and deletes.

"Commit through me" is the one field `managed_versioning`. It is in the specification, and pylance acts on it by itself.

The bold step is the conditional write of deck 3. It was a multipart copy inside the store here, with the condition on its last request.

A create is the same with `declare` in place of `describe`. A first write that leaves out `data_storage_version="2.2"` or
`enable_stable_row_ids=True` is refused at version/create, and the message says which one is missing. pylance shows it badly: "Commit result for version 1 is unknown".

The other way to append is to send the rows to `/insert`, and then the catalog writes the files. Deck 5 follows that one.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`, `lance_docs/ns_catalog/spec.yaml`
-->

---

# The client wrote the manifest, so nothing in it is believed

<div class="cols wide-left">
<div>

<pre><code>def judge(staged, so, *, base_judge, external_bases, contract):
    proposed = _open(staged, so)
    current = … open_dataset(…, version=staged.version - 1)
    _refuse_changed_invariants(proposed, current)<i>1</i>
    _refuse_changed_schema_governance(proposed, current, …)<i>2</i>
    contracts.require_kept(contract, …, proposed.schema, …)<i>3</i>
    …
    _refuse_bases(version, base_judge)<i>4</i>
    …
    _refuse_changed_held_files(version)<i>5</i>
    _refuse_forged_files(version)
    _refuse_a_false_count_of_deleted_rows(version)<i>6</i>
    _refuse_false_rows(version)
    …
    _refuse_beyond_the_operation(version)<i>7</i>
    …
    return Verdict(adds_data=…, files=files)</code></pre>

</div>
<div>

<ol class="marks">
<li>Format 2.2 and stable row ids at the first version, and never changed after.</li>
<li><code>sjobod.*</code> marks are changed at a door that asks for the right.</li>
<li>The columns the data contract names (deck 5).</li>
<li>No file read from a place the catalog has not recorded.</li>
<li>A fragment that stays must stay as it was, file by file.</li>
<li>Rows said to be gone are counted in the deletion file.</li>
<li>A <code>Rewrite</code> that changes a row is no compaction.</li>
</ol>

</div>
</div>

**Without this, "may append" would mean "may do anything".** A manifest lists the whole table, so an append with a forged one could drop rows, or name another table's files and read them.

<p class="src">services/catalog/src/catalog/services/managed_versions.py · judge</p>

<!--
Shortened: 22 checks, nine of them shown. The door asks the permission and the run rule around this call, on the operation the staged transaction
names: `can_write_data` for an append, for a compaction `can_maintain` is enough.

Only what the version adds or changes is checked, by comparing it with the version before. The new files are opened and parts of them read; how much
is bounded. A staged manifest over 64 MiB is refused.

The obvious alternative was to give the client a credential that can commit and to look afterwards. Then a bad version would have been readable
in between, and every reader would have to know which versions had been looked at.

The refused files stay in the bucket, named by no version, until maintenance removes them (deck 8).

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

# What is judged is what is committed

![w:1130](assets/04-copies.svg)

**The client's credential can write over its own staged manifest, at any moment.** Judge that file and then commit it, and the two may differ. So the catalog reads it once, writes two copies the client cannot touch, judges one and commits the other.

<table class="plain tight">
<tr><td><strong>name in <code>_versions/</code></strong></td><td><strong>may Alice put it?</strong></td><td><strong>does a reader see it?</strong></td></tr>
<tr><td><code>18446744073709551613.manifest-33b39303-…</code></td><td>yes</td><td>no, Lance ignores it</td></tr>
<tr><td><code>d11674464779197664261.manifest</code></td><td>no, it ends in <code>.manifest</code></td><td>no, a detached version is opened only by its number</td></tr>
<tr><td><code>18446744073709551613.manifest</code></td><td>no</td><td>yes, this is version 2</td></tr>
</table>

<p class="src">services/catalog/src/catalog/services/managed_versions.py · stage, finalize</p>

<!--
Captured, for the append of the slide before the last. The proxies add some 40 ms to every request, so read the order and not the length.

The judged copy differs from the other in one field: it says that it is version 11674464779197664261, so that Lance opens it as a detached one. The
copy that is kept is byte for byte the client's. It must be: a client that lost its answer reads the version back and
compares the transaction in it with its own.

If the catalog stops between staging and committing, the copies are left behind. No version names them.

The data files are not copied. A client can put other bytes over one of them even after the commit, since a store's policy cannot say "only if it is not
there". The catalog records each file at the commit and maintenance compares later (ADR 0184, deck 8).

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `packages/lakehouse/src/lakehouse/lancekit/table_layout.py`
-->

---

# Two clients want version 4

![w:1080](assets/04-race.svg)

**Both appends landed, and neither client wrote a line of code for it.** The 409 is the store's refusal passed on: two judged manifests, one name. Code 14 tells the library to look and to try again.

<p class="src">two pylance clients, one table, captured · POST …/version/create</p>

<!--
Captured. The second client had been judged and accepted as well: it lost at the store, not at the judge.

"Is it mine?" matters because a 409 can also mean that the first try did succeed and its answer was lost. The library compares the
transaction in version 4 with the one it staged.

Then it plans on version 4, as deck 3 showed for a plain bucket, and it did not send its rows again: only a transaction file and a manifest.

The catalog also keeps the next turn at this branch for the writer that lost, so that a slow one is not beaten for ever. That is the
commit turn, deck 5.

A version that does not follow the latest is refused before anything is judged: "version 9 does not follow the latest version 2".

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`
-->

---

# The credential, as the store is asked for it

<div class="cols">
<div>

<p class="filename">the catalog to the store's STS</p>

<pre><code>Action=AssumeRoleWithWebIdentity
RoleArn=arn:aws:iam::…:role/lance-vend
WebIdentityToken=…<i>1</i>
RoleSessionName=dex-alice-efd3fc21<i>2</i>
DurationSeconds=900
Policy={"Version":"2012-10-17",…}<i>3</i></code></pre>

<ol class="marks">
<li>The pod's own ServiceAccount token. Alice's token is never sent to the store.</li>
<li>For the store's log: Alice's name, and a digest of it.</li>
<li>The store allows what this <strong>and</strong> the catalog's role allow.</li>
<li>A staged manifest, by its pattern.</li>
<li>The pattern also matches <code>9.manifest-x.manifest</code>, which Lance would read as final. A Deny wins.</li>
</ol>

</div>
<div>

<pre><code>[{ "Sid": "ListTablePrefix", "Effect": "Allow",
   "Action": ["s3:ListBucket"], …
   "Condition": {"StringLike":
     {"s3:prefix": ["77d3b941-…/*"]}} },
 { "Sid": "TableObjects", "Effect": "Allow",
   "Action": ["s3:GetObject"],
   "Resource": "…/77d3b941-…/*" },
 { "Sid": "StagedCommit", "Effect": "Allow",
   "Action": ["s3:PutObject", …],
   "Resource": [
     "…/77d3b941-…/data/*",
     "…/77d3b941-…/_versions/*.manifest-*",<i>4</i>
     "…/_transactions/*", "…/_deletions/*",
     "…/_indices/*", "…/tree/*" ] },
 { "Sid": "NeverAFinalManifest", "Effect": "Deny",<i>5</i>
   "Action": ["s3:PutObject"],
   "Resource": "…/77d3b941-…/*.manifest" }]</code></pre>

</div>
</div>

**Alice can write files, and cannot make a version of them.** The store itself refuses, whatever library is used.

<p class="src">services/catalog/src/catalog/core/vending.py · build_session_policy</p>

<!--
Captured from the request; the account number and the bucket are left out. This policy is 1 151 characters. STS takes 2 048 at most, and an extra data
directory adds two statements. A registered location that would not fit is refused at registration.

That a real store enforces this is not shown by the capture, whose store is a stand-in. It is tested against RustFS. When a warehouse is made, the catalog
also probes its store: it tries to put a final manifest and a tag with such a credential, and refuses the warehouse if the store lets it.

Turned down in ADR 0170: a user's key rotated through the secret store, since the key outlives the sessions it signs; and Alice's own token as
the identity, since then the store would have to trust the people's sign-in.

Sources: `services/catalog/src/catalog/core/vending.py`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`, `tests/e2e-py/test_the_storage_probe_finds_rustfs_refusing_a_writer_the_final_manifest.py`
-->

---

# What each credential opens

<table class="plain tight">
<tr><td><strong>an object of the table</strong></td><td><strong>read</strong></td><td><strong>write</strong></td><td><strong>write, branch <code>try</code></strong></td><td><strong>maintain</strong></td></tr>
<tr><td><code>data/x.lance</code>, <code>_transactions/…</code>, <code>_indices/…</code></td><td>get</td><td>get, put</td><td>get</td><td>get, delete</td></tr>
<tr><td><code>_versions/9.manifest-x</code>, staged</td><td>get</td><td>get, put</td><td>get</td><td>get, delete</td></tr>
<tr><td><code>_versions/9.manifest</code>, final</td><td>get</td><td>get</td><td>get</td><td>get, delete</td></tr>
<tr><td><code>_refs/tags/vetted.json</code></td><td>get</td><td>get</td><td>get</td><td>get</td></tr>
<tr><td><code>tree/try/data/x.lance</code></td><td>get</td><td>get, put</td><td>get, put</td><td>get, delete</td></tr>
<tr><td><code>tree/two/data/x.lance</code></td><td>get</td><td>get, put</td><td>get</td><td>get, delete</td></tr>
<tr><td>any object of another table</td><td>no</td><td>no</td><td>no</td><td>no</td></tr>
<tr><td><strong>the right it needs</strong></td><td><code>can_read_data</code></td><td><code>can_write_data</code></td><td><code>can_write_data</code></td><td><code>can_vend_maintain</code></td></tr>
</table>

**No credential both puts and deletes, and none can commit or move a tag.** `describe` gives the stronger of read and write that the caller has a right to. The other two are asked for at the credentials door.

Alice administers the project, and is still answered `403 can_vend_maintain required on table:research$bronze$recordings`. Only maintenance's own identity has that right: whoever deletes files can destroy a table without any of the checks a drop makes.

<p class="src">POST /management/v1/table/{id}/credentials?tier=…&amp;branch=… · build_session_policy, evaluated per object</p>

<!--
The table was made by calling `build_session_policy` for each kind and evaluating the policies for these objects, a Deny before an Allow. The 403 was captured.

A write credential can also be had with `can_read_data` and `can_maintain` together: a compaction on your own compute writes files too.

The plain write credential reaches every branch, because a stock Lance library opens a branch with the table's own describe and never says which one
it is for (ADR 0164). The narrow one is for a job you hand a branch to.

Two more policies are not in the table. The probe's has put and delete, on an empty prefix with no table in it, and no request can ask for it. The
other may list and delete what a dropped table left, once its entry in the trash is released. Maintenance asks for it at a door of its own (deck 8).

Sources: `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0164-a-stock-client-commits-on-a-branch-through-create-table-version.md`
-->

---

# Fifteen minutes

![w:1130](assets/04-lifetimes.svg)

**A credential that is out cannot be called back.** Take Bob's right away, and the next request to the catalog is refused, while the credential in their hands opens this one table until it ends. 900 seconds is the shortest a store's STS gives.

<table class="plain tight">
<tr><td><strong>who renews</strong></td><td><strong>when</strong></td><td><strong>if it fails</strong></td></tr>
<tr><td>pylance, by a new describe</td><td>60 s before the end</td><td>the job's next read or write of the store fails</td></tr>
<tr><td>the catalog, its own session</td><td>at half its life, in the background</td><td>nobody notices for half an hour; then 503</td></tr>
<tr><td>Kubernetes, the pod's token</td><td>before its 10 minutes end</td><td>no new session or credential: 503</td></tr>
</table>

<p class="src">chart/values.yaml · vending.ttlSeconds 900, objectStore.identity.sessionSeconds 3600</p>

<!--
Measured on pylance 15.0.0 with a catalog that only hands out expiry times: with 58 s left it asked again at the next read, with 63 s left it did not,
and five seconds later it did.

The drawing is made from the settings, not captured. When Kubernetes replaces the pod's token is up to it; the drawing takes 8 minutes of the 10.

There is no store key in the catalog's settings or in the secret store, and a process that is set up with a token and a key pair refuses to
start. What is in a pod ends by itself. That limits a break-in in time and not in reach: the catalog must be able to open every table.

A longer life means fewer describes and a longer wait after a right is taken away. It also makes maintenance keep more: a version that was current
within the life of a credential is not deleted.

Sources: `chart/values.yaml`, `chart/templates/_helpers.tpl`, `packages/lakehouse/src/lakehouse/storage/store_session.py`, `services/catalog/src/catalog/core/config.py`
-->

---

# A classified column keeps the files in

<div class="cols">
<div>

<p class="filename">1 · the owner marks a column</p>

```text
POST …/research$bronze$speakers/update_field_metadata
{"updates": [{"path": "name", "metadata":
    {"sjobod.classification": "personal"}}]}
```

<p class="filename">2 · the same describe, before and after</p>

```diff
  "storage_options": {
    "aws_endpoint": "http://…",
    "aws_region": "us-east-1",
-   "aws_access_key_id": "ASIA…",
-   "aws_secret_access_key": "…",
-   "aws_session_token": "…",
-   "expires_at_millis": "17983…" }
```

<p class="filename">3 · POST …/credentials?tier=read</p>

```json
{ "mode": "server_mediated", "file_format": … }
```

</div>
<div>

**A credential is for whole files.** Which columns share a file depends on how the table was written, so no policy can say "all but this column".

**So the rows leave through `/query`, never the files.** Each read is checked and recorded, and has a largest size.

<table class="plain tight">
<tr><td><strong>also answered so</strong></td><td><strong>why</strong></td></tr>
<tr><td>a mark on any branch</td><td>one credential reads the files of all</td></tr>
<tr><td>a branch that cannot be read</td><td>it might have a mark</td></tr>
<tr><td>files in a place no policy may name</td><td>the client would see half a table</td></tr>
<tr><td><code>vending.mode: mode_b</code></td><td>a store without STS</td></tr>
</table>

</div>
</div>

**It hides nothing from whoever may read the table.** `/query` answers the marked column like any other. There is no right to a single column.

<p class="src">services/catalog/src/catalog/core/vending.py · classified_in_any_ref</p>

<!--
Captured, with Alice asking both times; the write to the mark made version 2 of the table.

Here Sjöbod leaves the specification on purpose: a server should give a credential when it is asked to with `vend_credentials: true`. It
answers with the store's address and no key, because a Lance library that is told nothing asks AWS for the bucket.

Why no right to a column? ADR 0148: it would have to hold in queries, filters, full text search, query plans and index statistics, each of
which can tell something about a value. Hiding it in the answer alone would look like protection and be none.

Maintenance's own credential is given all the same, or the table could never be cleaned up.

A credential given out before the mark works until it ends.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`, `services/catalog/src/catalog/core/vending.py`
-->

---

# An error a program can act on

<div class="cols wide-right">
<div>

<p class="filename">409, application/problem+json</p>

<pre><code>{ "type": "https://lance.org/problems/…",
  "title": "ConcurrentModificationError",
  "status": 409,
  "detail": "Concurrent modification:
     Version 4 already exists for
     table at 's3://…' with
     different content",
  "code": 14,<i>1</i>
  "error": "…",<i>2</i>
  "instance": "9c3e7d2ee3f4a833…" }<i>3</i></code></pre>

<ol class="marks">
<li>The specification's number, the same in every Lance catalog. pylance raises an exception by it.</li>
<li>The detail again: the member Lance's clients read.</li>
<li>The request's trace id. A 5xx says only its status in <code>detail</code>; this finds the reason in the log.</li>
</ol>

</div>
<div>

<table class="plain tight">
<tr><td><strong>code</strong></td><td><strong>status</strong></td><td><strong>what to do</strong></td></tr>
<tr><td>0 Unsupported</td><td>406</td><td>do it another way, see the detail</td></tr>
<tr><td>4 TableNotFound</td><td>404</td><td>check the name</td></tr>
<tr><td>13 InvalidInput</td><td>400, 413</td><td>correct the request</td></tr>
<tr><td>14 ConcurrentModification</td><td>409</td><td>read again, then retry</td></tr>
<tr><td>15 PermissionDenied</td><td>403</td><td>ask for the right it names</td></tr>
<tr><td>16 Unauthenticated</td><td>401</td><td>sign in again</td></tr>
<tr><td>17 ServiceUnavailable</td><td>503</td><td>wait <code>Retry-After</code>, retry</td></tr>
<tr><td><strong>18 Internal</strong></td><td><strong>500</strong></td><td><strong>may have applied: read first</strong></td></tr>
<tr><td>19 InvalidTableState</td><td>409</td><td>change the table, not the request</td></tr>
<tr><td>21 Throttling</td><td>429</td><td>wait <code>Retry-After</code>, retry</td></tr>
</table>

</div>
</div>

**A 503 with `Retry-After` asks you to send again. After a 500, read first.** A commit whose end nobody saw is a 500.

<p class="src">packages/lakehouse/src/lakehouse/problems/ns_errors.py · _STATUS, CommitOutcomeUnknownError</p>

<!--
Captured in the race a few slides back.

The specification has 24 codes, and ten are shown. A quota that is full is 507 with code 17, for want of a better one.

Asking for a table that does not exist: whoever may see something above it is told 404. Bob, who may see nothing there, is told 403, the
same as for a table that exists, so that names cannot be guessed. Deck 6 has that rule.

A request that fails validation is 400 with code 13 and a list `errors` naming the fields, where the web framework's own answer would be 422, a status the
specification does not have.

One commit whose end nobody saw is answered 503 all the same: a request with an idempotency key, which is applied once however often it is sent (two
slides on).

A request that runs past the deadline of 300 s before it began to commit is a 503 without `Retry-After`. It runs on, and its `detail` says so: read what
it changes before you send it again.

One 503 with `Retry-After` can follow a commit that landed: the store refused a finalize and then did not say whose version stands. Send an
`Idempotency-Key`, and the catalog settles it.

Some errors carry a number a program can use, such as `rows_that_fit`.

Sources: `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `packages/lakehouse/src/lakehouse/problems/envelope.py`, `lance_docs/ns_catalog/namespace/operations/errors.md`
-->

---

# Rows in pods of their own

![w:960](assets/04-memory.svg)

<div class="cols">
<div>

<p class="filename">chart/templates/services.yaml</p>

```yaml
{{- if $rows }}
- { name: LANCE_BACKGROUND_WORK, value: "false" }
{{- else }}
- { name: LANCE_ROWS_ADDRESS,
    value: "…-catalog-rows.….svc:…" }
{{- end }}
```

One image, one ServiceAccount, two Deployments. A client knows one address: the catalog passes a row request on whole, with the caller's token, and the rows pod judges it itself. That adds 2 to 3 ms.

</div>
<div>

<table class="plain tight">
<tr><td></td><td><strong>catalog</strong></td><td><strong>catalog-rows</strong></td></tr>
<tr><td>memory limit</td><td>640 MiB</td><td>3 GiB</td></tr>
<tr><td>answers</td><td>all other doors</td><td>16 row doors</td></tr>
<tr><td>timers</td><td>yes</td><td>no</td></tr>
<tr><td>version/create</td><td>yes: its reads are bounded</td><td></td></tr>
</table>

</div>
</div>

**Kubernetes ends a pod that passes its limit, and every request in it.** Eight large inserts would have taken everybody's permission checks and commits with them. Now they take other row requests.

<p class="src">MiB and ms: measured in docs/adr/0239 · services/catalog/src/catalog/api/row_doors.py · _DOORS</p>

<!--
The figures are ADR 0239's, measured on 2026-12-25: the memory without a limit, the 2 to 3 ms between two processes on one host. They were not measured
again for this deck.

The row doors: create, insert, merge_insert, update, delete, query, count_rows, two for plans, the change feed, blobs, add and alter columns, an
index's statistics, an erasure and its verification.

The rows pod judges the request from the beginning, so no pod takes another's word for who is calling.

Turned down: a second container in the same pod, since a pod with one container down leaves its Service; a route of its own at the Gateway, since
a row door is told by the end of its path and that takes a regular expression each Gateway does its own way; a child process, since both would
share the pod's limit.

Sources: `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`, `services/catalog/src/catalog/api/row_doors.py`, `chart/templates/services.yaml`, `chart/values.yaml`
-->

---

# When the rows pod dies with the request

<div class="cols">
<div>

<pre><code>async def _lost(self, exc, *, reached):
    …
    if self._answer_begun:
        return<i>1</i>
    unavailable = RowsUnavailableError(…)
    if (self._kind is _Kind.reads
            or not (reached
                and self._body_taken.is_set())):<i>2</i>
        await self._refuse(unavailable)
    elif (self._kind is _Kind.writes_once
            and self._sends_a_key):<i>3</i>
        await self._refuse(unavailable,
                           retry_after=LEASE)
    else:
        await self._refuse(
            CommitOutcomeUnknownError(…))<i>4</i></code></pre>

<ol class="marks">
<li>The status is already sent. The connection ends, and the client sees a cut answer.</li>
<li>A door writes only once it has the whole body.</li>
</ol>

</div>
<div>

<table class="plain tight">
<tr><td><strong>the lost request</strong></td><td><strong>the caller is told</strong></td></tr>
<tr><td>no rows pod could be reached</td><td>503, again in 5 s</td></tr>
<tr><td>a query, whole</td><td>503, again in 5 s</td></tr>
<tr><td>an insert, 10 of 1 000 bytes sent</td><td>503, again in 5 s</td></tr>
<tr><td>an insert, whole, with a key</td><td>503, again in 60 s</td></tr>
<tr><td>an insert, whole, without one</td><td><strong>500 code 18</strong></td></tr>
<tr><td><code>add_columns</code>, whole, with a key</td><td><strong>500 code 18</strong></td></tr>
<tr><td><code>create?mode=overwrite</code>, with a key</td><td><strong>500 code 18</strong></td></tr>
<tr><td>a query whose answer had begun</td><td>200, cut short</td></tr>
</table>

<ol class="marks" style="counter-reset: mark 2">
<li>The header <code>Idempotency-Key</code>: the same request sent again is applied once. The dead pod still holds the key for 60 seconds.</li>
<li>It may be in the table. Read before you send again.</li>
</ol>

</div>
</div>

**The answer says whether sending again can write the rows twice.** Only the catalog can tell.

<p class="src">services/catalog/src/catalog/api/row_doors.py · _Passage._lost</p>

<!--
The table is a test's: a socket stands in for the rows pod, takes all or a part of the request, and then closes the connection, says nothing or breaks off its
answer. Its twelve cases are run against the real catalog, and eight are shown.

This key is no secret. It is a UUID the client makes up for one request, and deck 10 has the row it becomes. A Lance library does not send one, since
its own commits are safe in another way: each names the version it wants, and the library reads that version back.

`add_columns` does not honour a key, and an overwrite's is refused for good once the first try is lost.

httpx was turned down for this passage: it reads no answer until the whole body is sent, so a 429 or 413 would have come only after 256 MiB.
aiohttp reads while it sends.

Sources: `services/catalog/src/catalog/api/row_doors.py`, `tests/integration/test_a_lost_rows_answer_says_whether_to_send_again.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# How large, how many

<table class="plain tight">
<tr><td><strong>limit</strong></td><td><strong>at most</strong></td><td><strong>beyond it</strong></td><td><strong>what it protects</strong></td></tr>
<tr><td>body of create, insert, merge_insert</td><td>256 MiB</td><td>413; 400 if it grows past it unpacked</td><td>memory: a body is read whole</td></tr>
<tr><td>any other body</td><td>8 MiB</td><td>413</td><td>the event loop that parses the JSON</td></tr>
<tr><td>such writes at once, in one pod</td><td>8, and 512 MiB</td><td>429, <code>Retry-After: 1</code></td><td>memory, about four times their size</td></tr>
<tr><td>an update, a merge, a condition</td><td>⅓ of the pod's limit</td><td>400, often with <code>rows_that_fit</code></td><td>memory: whole rows are rewritten</td></tr>
<tr><td>the answer to a query</td><td>16 MiB</td><td>400, with <code>rows_that_fit</code></td><td>memory: built whole before it is sent</td></tr>
<tr><td>a page of a list</td><td>1 000</td><td>fewer, and a <code>page_token</code></td><td></td></tr>
</table>

<div class="cols">
<div>

<p class="filename">a query of 400 rows, with the limit set to 1 MiB</p>

```text
400  k = 400: rows of about 5028 bytes exceed this
door's 1048576-byte answer (at most 208 rows); ask
for a smaller k and page with an offset …
"rows_that_fit": 208
```

</div>
<div>

<p class="filename">GET /v1/table?limit=2</p>

```text
{"tables": ["research$bronze$field_day",
            "research$bronze$recordings"],
 "page_token": "bCtDpboQF-tBhLNE6V_1FUh1t47…"}
```

The token is encrypted: a list may stop at a table the caller may not see, and its name must not show.

</div>
</div>

**Through the catalog, small. With a credential, any size.** A refused request leaves the table as it was.

<p class="src">chart/values.yaml · catalog.maxBodyBytes, maxJsonBodyBytes, maxConcurrentWrites, queryMaxResponseMb</p>

<!--
The defaults of the chart; both answers were captured. The chart refuses to render a memory limit that does not hold four times
`maxConcurrentWriteBytes` and 768 MiB for the process.

A length that is declared and too large is refused before one byte is read.

A token of another list, or one made up, is refused: "page_token is no token this listing gave". It is sealed with a key that all replicas share, so any of
them continues the list. The same list asked by Bob, who has no rights, answers `{"tables": []}`.

A page may come back short and still have a token. The end is the answer without one.

Rows for images or sound belong in a blob column. An update reads a plain column in batches of 128 rows, up to six at once, and with 1 MB in each
row that is some 770 MB.

Sources: `chart/values.yaml`, `docs/OPERATORS.md`, `services/catalog/src/catalog/api/pagination.py`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`, `services/catalog/src/catalog/api/load_shed.py`
-->

---

# A branch, through the same doors

<div class="cols">
<div>

<pre><code>POST …/recordings/branches/create<i>1</i>
{"name": "try-louder", "from_version": 2}

main = lance.dataset(namespace_client=catalog,
                     table_id=[…])
b = main.checkout_version(("try-louder", None))
lance.write_dataset(rows, b, mode="append")<i>2</i></code></pre>

<p class="filename">in the bucket afterwards</p>

```text
77d3b941-…/
  _versions/…614.manifest       main, 1
  _versions/…613.manifest       main, 2
  _refs/branches/try-louder.json
  tree/try-louder/
    _versions/…613.manifest     branch, 2
    _versions/…612.manifest     branch, 3
    data/1010….lance
```

</div>
<div>

<ol class="marks">
<li>The catalog writes the branch's first version and its entry under <code>_refs/</code>.</li>
<li>pylance stages under <code>tree/try-louder/</code> and sends <code>version/create</code> with the branch's name. It is judged by the same rules, against the branch's own version 2.</li>
</ol>

<table class="plain tight">
<tr><td><strong>asked for</strong></td><td><strong>answer</strong></td></tr>
<tr><td>the same branch again</td><td>409, code 23</td></tr>
<tr><td>a credential for branch <code>nope</code></td><td>404, code 22</td></tr>
<tr><td>pylance's own <code>create_branch</code></td><td>refused, nothing written to <code>_refs/</code></td></tr>
<tr><td><code>/query</code> with a branch</td><td>406, code 0</td></tr>
<tr><td><code>/count_rows</code> on main</td><td>3, as before</td></tr>
</table>

</div>
</div>

**pylance would write the entry under `_refs/` itself, and no credential may.** Whoever can put there can move every tag and branch, and one broken file fails every list of them. So the door makes the branch.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/branches.py · create_table_branch</p>

<!--
Captured. The transaction files, the older data files and an empty marker file are left out of the listing.

`/query` refuses a branch because the operation below it answers from main whatever branch is named. Returning main's rows under the branch's name would be worse
than an error. A client reads a branch with Lance and the credential.

The refusal of `create_branch` is told badly by pylance: "Commit result for version 2 is unknown". The catalog's own answer names the door to use.

Turned down in ADR 0164: letting the client write the entry, since a store's policy cannot refuse writing over an existing one; and giving a credential
per branch at describe, since no Lance library says which branch it wants.

There is no merge. To bring a branch's rows to main, a job reads the branch and writes to main.

Sources: `services/catalog/src/catalog/api/v1/endpoints/branches.py`, `docs/adr/0164-a-stock-client-commits-on-a-branch-through-create-table-version.md`, `services/catalog/src/catalog/services/tables/refs.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
A good one to try live: open a table with pylance through the catalog, without installing anything of Sjöbod's, and watch the
requests.

Where to read on: deck 5 for the write that sends its rows to the catalog, deck 6 for who may do what, deck 10 for the rows in Postgres.
-->
