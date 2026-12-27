---
marp: true
theme: sjobod
paginate: false
lang: en
title: "The catalog: one door to every table"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 4 of 13" -->

# The catalog: one door to every table

## The ordinary Lance library works, and every commit passes the catalog

<!--
How the catalog answers, names, stores and guards tables, and how a Lance library that knows nothing of Sjöbod can write through
it. The deck needs decks 1 and 3. Who may do what is deck 6, and what is recorded about a commit is deck 7.

The requests and answers were captured on 2026-12-27 from the catalog itself, with a real Postgres and a real OpenFGA, pylance 15.0.0 as the
client, and a stand-in S3 store that answers like one but does not enforce a key's policy. Ids are shortened with …, and no key is shown.

Sources: `docs/architecture/catalog.md`, `docs/API.md`, `services/catalog/src/catalog/main.py`
-->

---

# What a catalog adds to a directory

<table class="plain">
<tr><td></td><td></td><td><strong>a table in a directory</strong></td><td><strong>the same table in the catalog</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-type.svg" alt=""></td><td>how you find it</td><td>somebody tells you the path</td><td>by name, in a list you may see</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>how you open it</td><td>with the bucket's key</td><td>with your own sign-in</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>who may commit</td><td>whoever has the key</td><td>whoever has the right, for this table</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>what a commit must meet</td><td>nothing</td><td>the table's rules, before it stands</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>a drop by mistake</td><td>the files are gone</td><td>the trash, for some days</td></tr>
</table>

**The table is the same Lance table.** The catalog is what you ask first.

<!--
Deck 3 ended with what Lance does not do: it signs nobody in and it does not know who wrote. This deck is the answer to those.

A warehouse can choose that a drop is final. Otherwise a dropped table waits in the trash, 7 days by default.

Sources: `docs/architecture/catalog.md`, `docs/API.md`
-->

---

# Lance Namespace is a shared contract

![w:1040](assets/04-a-shared-contract.svg)

**The Lance project wrote down how a client talks to a catalog.** Sjöbod speaks that, so it ships no library of its own.

<!--
The specification has 54 operations: 44 on tables, 6 on namespaces, 2 on materialized views and 2 on transactions. Sjöbod has a route for
each, and a test compares the routes with the specification. Some answer 406, which means "not done here": it builds no
index, keeps no materialized view, and commits no two tables together.

The places where Sjöbod does otherwise than the specification says are kept in one list, ADR 0020.

Sources: `lance_docs/ns_catalog/spec.yaml`, `tests/integration/test_spec_conformance.py`, `docs/adr/0020-feature-gap-minor-deviations-1-7-the-spec-deviation-register.md`
-->

---

# Two families of doors

<div class="cols">
<div>

<p class="filename">/v1/… is the specification's</p>

```text
POST /v1/namespace/{id}/create
POST /v1/table/{id}/describe
POST /v1/table/{id}/insert
POST /v1/table/{id}/query
POST /v1/table/{id}/version/create
```

</div>
<div>

<p class="filename">/management/v1/… is Sjöbod's</p>

```text
GET  /management/v1/projects
POST /management/v1/warehouses
POST /management/v1/table/{id}/credentials
GET  /management/v1/table/{id}/upstream
GET  /management/v1/commit-events
```

</div>
</div>

**A Lance library uses only the left column.** The right one is for people, the console and the operator: access, projects, rules, history.

<!--
Kept apart so that nobody mistakes an addition of Sjöbod's for something that another catalog would also answer.

`{id}` is the table's whole name, `research$bronze$recordings`.

Sources: `docs/API.md`, `docs/catalog-openapi.json`
-->

---

# Why it was built and not taken

<table class="plain">
<tr><td><strong>catalog</strong></td><td><strong>what it gave a Lance table</strong></td><td><strong>judges its commits</strong></td></tr>
<tr><td>Unity, Polaris, an Iceberg REST catalog</td><td>eight basic operations; the table is a pointer</td><td>no</td></tr>
<tr><td>Lakekeeper</td><td>name, access, keys, trash and protection</td><td>no</td></tr>
<tr><td>Gravitino</td><td>15 of the 54 operations</td><td>no</td></tr>
<tr><td>DuckLake</td><td>nothing: its files are Parquet</td><td>does not apply</td></tr>
</table>

**Judging a Lance commit takes a catalog that reads Lance.** None of these did, in July 2026.

<!--
Quoted from ADR 0107, which measured them on 2026-07-24. It has not been measured again for this deck.

The decision has a condition: a catalog of one's own that only keeps names would be worse than one of these. What earns it is the
commit it judges, keys limited to a table, and rules for branches, clones and blobs. The price is that everything a catalog
must have is Sjöbod's to build and maintain.

Sources: `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`
-->

---

# The life of a request

![w:1040](assets/04-a-request.svg)

**First who you are, then whether you may, then the work.** If the permission store does not answer, the answer is 503 and never yes.

<!--
This one creates a table by sending its rows. The other doors on tables begin with the same three steps, with another question in step 3.

The grant is written before the name exists. In the other order, a stop between the two would leave a table that nobody owns.
A service that creates a table does not become its owner: the project's admin has it through the namespace above.

OpenFGA is the program that keeps who may do what, and deck 6 is about it.

Sources: `docs/architecture/catalog.md`, `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`, `services/catalog/src/catalog/api/authz/object_grants.py`
-->

---

# An error a program can act on

<div class="cols">
<div>

<p class="filename">a table that is not there</p>

```json
{
  "type": "https://lance.org/problems/tablenotfounderror",
  "title": "TableNotFoundError",
  "status": 404,
  "detail": "table 'research$bronze$nothing' not found",
  "code": 4,
  "instance": "ca7a8b685552e6815d273cbf96d7c16d"
}
```

</div>
<div>

<table class="plain">
<tr><td><strong>code</strong></td><td><strong>status</strong></td><td><strong>what to do</strong></td></tr>
<tr><td>13</td><td>400</td><td>correct the request</td></tr>
<tr><td>15</td><td>403</td><td>ask for access</td></tr>
<tr><td>14</td><td>409</td><td>read again, then try again</td></tr>
<tr><td>17</td><td>503</td><td>wait, then try again</td></tr>
</table>

</div>
</div>

**The number says what went wrong, and it is the same number in every Lance catalog.** The `instance` finds the request in the traces.

<!--
Captured. Left out: `error`, which repeats the detail.

The codes are the specification's, 24 of them. A Lance library turns each into an exception of its own.

A 503 often says how long to wait, in `Retry-After`.

Someone who may see nothing above a table is told 403 for a name that does not exist too, so that they cannot learn which names do.

Sources: `lance_docs/ns_catalog/namespace/operations/errors.md`, `packages/lakehouse/src/lakehouse/problems/ns_errors.py`
-->

---

# A name begins with its warehouse

![w:1040](assets/04-names.svg)

**The first part of a name says which bucket the table is in.** Two warehouses can use the same names, and neither learns of the other.

<!--
The `$` is the specification's separator. Sjöbod accepts no other, because a permission is asked for the name as `$` splits it.

A name without a warehouse and a namespace is refused. Captured: "table 'recordings' is not inside a namespace of a warehouse: name it
<warehouse>$<namespace>$<name>".

The project is above the warehouse and is not part of the name. It holds people and rules, and the warehouse holds storage and names.

Sources: `docs/adr/0206-the-tenant-stays-above-the-warehouse-names-belong-to-the-warehouse-and-the-catalog-converges-what-git-declares.md`
-->

---

# Behind the name there is an id

![w:1040](assets/04-an-id.svg)

**Everything the catalog keeps about a table is kept under an id that never changes.** The name only leads there.

<!--
The catalog makes the id when the table is created, and shows it in every describe as the property `sjobod.uuid`.

If the name were the key it would have to be spelled into a path, a store's policy and a permission, and each of the three
has its own rules for spaces and accents.

Drop a table for good and make one with the same name, and it has a new id. So a right given on the old table does not open the new one. One given on
the namespace above still holds.

A table that was registered where it lay keeps the directory it had. Only those that the catalog makes lie at their id.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`
-->

---

# A rename moves a name and nothing else

![w:1000](assets/04-rename.svg)

**No file is read, copied or moved, so it takes the same time for any size.** Whoever had access still has it.

<!--
Captured: after the rename the table had the same id and the same directory, every file in it had the same name, size and checksum, and Bob, who had been
given the table under its old name, could open it under the new. The old name answered 404.

The names of a warehouse are a Lance table of their own in its bucket, `__manifest`. That is what steps 3 and 4 change.

If the catalog stops between two steps, the row still says that a rename is owed, and a timer finishes it or takes it back.

A move to another namespace of the same warehouse is a rename too. There the table takes its inherited access from the new namespace.

Sources: `services/catalog/src/catalog/services/tables/rename.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# One place, one table

![w:1040](assets/04-one-place.svg)

**Two tables never share a directory, and none lies inside another.** Otherwise dropping one would delete the other's files.

<!--
Registering is for a Lance table that is in the bucket already: the catalog gives it a name and touches no file.

All three were captured. Each answers 400: "register location 'import/field-day/data' equals, contains or sits under another table's location".

The database decides this and not a listing, so of two registrations of one place at the same moment one succeeds.

Sources: `packages/lakehouse/src/lakehouse/records/table_rows.py`, `docs/adr/0097-one-dataset-location-has-one-holder-and-the-purge-spares.md`
-->

---

# Lance, and nothing else

```text
POST /v1/table/research$bronze$parquet/create?properties={"write.format.default": "parquet"}

400  file format 'parquet' (write.format.default) is not supported — this catalog stores Lance only;
     format-selecting properties are not silently ignored
```

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>it can judge a commit</td><td>because it can read every manifest</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td>a commit is one write to the store</td><td>because that is how Lance commits</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>a key can exclude the commit</td><td>because it knows which files make one</td></tr>
</table>

**One format is what makes the rest of this deck possible.** It is a decision, and no other format is planned.

<!--
Captured; the property is shown without its URL encoding.

The property is one that other catalogs understand. Ignoring it would leave somebody believing they had written Parquet.

Sources: `services/catalog/src/catalog/core/formats.py`, `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`
-->

---

# How an ordinary Lance client commits

![w:1040](assets/04-a-stock-commit.svg)

**The client writes the files, and the catalog makes the version.** The rows go straight to the store.

<!--
"Commits go through me" is one field of the answer, `managed_versioning: true`. It is part of the specification, and pylance and lancedb
act on it by themselves.

In step 5 the catalog asks: may this person do what the commit does, do the files hold what the manifest says, does the table's data contract still
hold, does the commit name its run where that is required. If the answer is no, the table stays as it was. The files that were put are named by
nothing, and maintenance deletes them later.

Step 6 is the conditional write of deck 3, done by the catalog. The manifest is stored exactly as the client wrote it.

To judge, the catalog reads the manifest and parts of the new files, and how much it may read is limited.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# Why the client cannot finish by itself

<p class="filename">two of the four rules on Alice's key</p>

```json
{ "Sid": "StagedCommit", "Effect": "Allow",
  "Action": ["s3:PutObject", "s3:AbortMultipartUpload"],
  "Resource": ["…/1e925284-…/data/*", "…/1e925284-…/_versions/*.manifest-*", …] },

{ "Sid": "NeverAFinalManifest", "Effect": "Deny",
  "Action": ["s3:PutObject"],
  "Resource": "…/1e925284-…/*.manifest" }
```

**The store itself refuses a manifest with a final name.** A client that ignores the catalog can write files and cannot make a version of them.

<!--
Captured from the request to the store, and shortened: the bucket, and four more places where a commit's files go. The other two rules let Alice list and read this
table's directory.

The second rule looks unnecessary, since nothing allows the final name. It is needed: the pattern for waiting names also matches
`….manifest-x.manifest`, which Lance would read as final.

Tags and branches are protected the same way. They lie under `_refs/`, and nothing in this key allows a put there.

The stand-in store of the capture does not enforce such a policy. That a real store does is shown by the tests that run against RustFS.

Sources: `services/catalog/src/catalog/core/vending.py`, `tests/e2e-py/test_the_storage_probe_finds_rustfs_refusing_a_writer_the_final_manifest.py`
-->

---

# A key is made for each request

![w:1040](assets/04-a-minted-key.svg)

**The key opens one table's directory and ends after 15 minutes.** The store makes it when the catalog asks, and it is not kept.

<!--
The Lance library asks for a new key when the old one is about to end, so a long job does not notice.

The key is named for the person, `dex-alice-efd3fc21`, so a store that logs that name can show who used it. AWS does, and
RustFS ignores it.

A key given out cannot be called back. Take Alice's access away, and the next request is refused at once, while a key she already holds
works until it ends. 15 minutes (`vending.ttlSeconds`, 900) is the shortest that the protocol allows.

The call in step 4 is `AssumeRoleWithWebIdentity`, which AWS, Ceph and RustFS serve.

Sources: `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`, `docs/architecture/catalog.md`, `chart/values.yaml`
-->

---

# Three kinds of key

<table class="plain">
<tr><td></td><td></td><td><strong>read</strong></td><td><strong>write</strong></td><td><strong>maintain</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-user.svg" alt=""></td><td>who gets it</td><td>who may read the table</td><td>who may write to it</td><td>Sjöbod's own maintenance</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-eye.svg" alt=""></td><td>read the table's files</td><td>yes</td><td>yes</td><td>yes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-text.svg" alt=""></td><td>put new files</td><td>no</td><td>yes</td><td>no</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td>put a final manifest or a tag</td><td>no</td><td>no</td><td>no</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>delete files</td><td>no</td><td>no</td><td>yes, except tags</td></tr>
</table>

**No key can do everything, and none can commit.** Even a table's owner cannot get the one that deletes.

<!--
Captured: Alice, who administers the project, asked for a maintain key and was answered 403, "can_vend_maintain required on table:…".

A Lance library asks for no kind. It asks for a key, and the catalog gives the highest of read and write that the person has a right to.

Deleting files is how old versions go away. Whoever could do that could destroy a table without any of the checks a drop makes.

Sources: `services/catalog/src/catalog/core/vending.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# The catalog has no key to lose

![w:1040](assets/04-no-store-key.svg)

**What is in the pod ends by itself.** That limits a break-in in time. It does not limit it in reach: the catalog must open every table.

<!--
There is no store key in the catalog's settings and none in the secret store. A process that is set up with a key pair as well refuses to start.

The pod's token is valid for 10 minutes, and Kubernetes puts a new one in its place before that. It is made for the store alone, so somebody who copied it has 10
minutes to ask for one more session. How long a session may be is the store's to limit. The store's session lasts 3 600 s
(`objectStore.identity.sessionSeconds`), and the catalog exchanges its token for a new one when half has passed.

The store refuses the token of another service, one made for another purpose, one that has ended and one that was forged. That was measured on RustFS.

Sources: `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`, `chart/templates/_helpers.tpl`
-->

---

# When no key is given

![w:1040](assets/04-no-key-given.svg)

**Mark a column as sensitive, and the table's files stay in the store.** Its rows are still read and written, through the catalog.

<!--
A key is for whole files, and Lance may put the marked column in the same file as others. So no key could leave it out.

Captured: before the mark, the describe of `speakers` held a key. After it, the same request by the same person held the store's address and no key, and the credentials
door answered `"mode": "server_mediated"`.

It hides nothing. Whoever may read the table reads every column, the marked one too. What changes is that the rows pass a place where
each read is checked and recorded, and that no file is copied.

An installation can also give out no keys at all, `vending.mode: mode_b`, for a store that cannot make them. Then everything passes the
catalog.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`
-->

---

# One program, run as two

![w:1040](assets/04-two-deployments.svg)

**Rows need memory, and decisions need little.** If a heavy request fills its pod, everybody else's permission checks go on.

<!--
It is one image, installed as two Deployments. One insert of 128 MiB took a process from 279 to 792 MiB, and eight at once took it to 3.7 GiB. Kubernetes ends a pod
that passes its limit, with every request in it.

The second does not trust the first. It gets the caller's own token and checks it from the beginning.

What happens to a request in a pod that is ended: where nothing can have been written the answer is 503, try again. Where it may have been, it is 500 with code
18: read the table first.

The price is 2 to 3 ms for each request that is passed on.

Sources: `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`, `services/catalog/src/catalog/api/row_doors.py`
-->

---

# How large may one request be?

<table class="plain">
<tr><td><strong>what you send or ask</strong></td><td><strong>at most</strong></td><td><strong>otherwise</strong></td></tr>
<tr><td>rows to create, insert or merge</td><td>256 MiB</td><td>413, or 400 when unpacking makes it larger</td></tr>
<tr><td>any other request</td><td>8 MiB</td><td>413</td></tr>
<tr><td>the answer to a query</td><td>16 MiB</td><td>400, with how many rows fit</td></tr>
<tr><td>writes at the same time, in one pod</td><td>8</td><td>429, wait and try again</td></tr>
<tr><td>an update or a merge</td><td>a third of the pod's memory</td><td>400</td></tr>
</table>

**Through the catalog, small. With a key, any size.** The limit is there so that one request cannot take the pod from the others.

<!--
These are the defaults: `catalog.maxBodyBytes`, `catalog.maxJsonBodyBytes`, `catalog.queryMaxResponseMb`, `catalog.maxConcurrentWrites`. The
memory is that of the rows pods, `resources.catalogRows.limits.memory`, 3 GiB.

Captured, with the answer's limit lowered to 1 MiB: "rows of about 5028 bytes exceed this door's 1048576-byte answer (at most 208 rows)", and the
field `rows_that_fit: 208`, so a program can ask again for fewer.

A commit that a client made itself has a limit too, on what the catalog must read to judge it. The manifest may be 64 MiB, for
example. The size of the data files is not limited there.

Sources: `chart/values.yaml`, `docs/OPERATORS.md`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# The same write, sent twice

![w:1000](assets/04-sent-twice.svg)

**A program that never saw the answer can ask again, and the row is there once.** This key opens nothing: it is an id the program makes up for one request.

<!--
Captured: the same insert was sent twice with one key. Both answers were `{"num_inserted_rows": 1, "version": 3}`, and the table had one row more. In the
capture the first answer did arrive; the lost one is the case it is made for.

The same key with another body is refused, 400: "was used for a different request … send a new key".

A key is a UUID in the header `Idempotency-Key`. It belongs to the caller, and is kept for a day. While the first request still runs, the second is
answered 409.

The header is Sjöbod's addition, so the Lance library does not send it. That library's own commits are safe in another way: each
names the version it wants to be, and the library reads that version back to see whether it is its own.

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# Any replica can answer

<div class="cols">
<div>

**A replica may remember**

- the public keys that check tokens, read again every 5 minutes
- manifests and index files it has read, which never change
- its session at the store
- its connections

</div>
<div>

**A replica asks every time**

- whether you may
- which table the name is now
- which version is the newest
- what is protected, dropped or in progress

</div>
</div>

**What can change under it is asked for again.** So a replica can be added or ended at any moment, and a right that was taken away is gone at the next request.

<!--
The lasting state is in three places: Postgres, OpenFGA and the store. Nothing is kept on a pod's disk.

OpenFGA has a cache too, and it once answered yes for somebody whose access had been taken away. So the catalog asks past it, with
`HIGHER_CONSISTENCY`.

Some work must be done by one replica alone, such as finishing a rename that stopped. The replicas agree on who through a lock in Postgres.

The limits of the slide before the last are each pod's own.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/src/lakehouse/governed/auth_lifespan.py`, `services/catalog/src/catalog/core/config.py`
-->

---

# Follow one `write_dataset`

```python
lance.write_dataset(rows, namespace_client=catalog, table_id=["research", "bronze", "recordings"],
                    mode="create", data_storage_version="2.2", enable_stable_row_ids=True)
```

![w:900](assets/04-follow.svg)

**One call, four requests to the catalog, and the rows go straight to the store.**

<!--
Captured with a recording proxy in front of the catalog and another in front of the store. Left out: two listings of `_versions/` that the
client sends the store, before the data and before the transaction.

Nothing here is Sjöbod's code. It is pylance 15.0.0 with the namespace client that comes with Lance.

An append asks `describe` in place of `declare`, asks for the versions once, and reads the newest manifest. The rest is the same.
Behind step 7 the catalog copied, judged and finalized the manifest, which was a few dozen requests of its own to the store.

If the first write leaves out the two options, step 7 is refused: "a table's first write needs enable_stable_row_ids=True". The name is then
declared, so write again with the options and `mode="append"`. The library shows that refusal badly: "Commit result for version 1 is unknown". The reason is in the catalog's answer.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `lance_docs/ns_catalog/spec.yaml`
-->

---

# What the catalog does not do

![w:1040](assets/04-limits.svg)

**It decides, and it hands out the means.** What a person does with rows they were allowed to read is outside its reach.

<!--
- A key given out works for at most 15 minutes after the access was taken away.
- A store's policy cannot say "only if the file is not there", so a writer's key can put other bytes over a data file of that table. Maintenance looks for this
  and reports it.
- "Commit two tables together" exists in the specification. The catalog answers 406: it judges each table's commit by itself.
- An index and a compaction are heavy work for a compute you size yourself. The catalog tells you what is due, and deck 8 is about that.

Sources: `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `docs/adr/0148-classification-governs-delivery-not-column-reads.md`
-->

---

<!-- _class: lead -->

# Any questions?

<!--
A good one to try live: open a table with pylance through the catalog, without installing anything of Sjöbod's.
-->
