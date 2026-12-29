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
Assumes deck 3: a version is a manifest file, and the writer that creates that file first has committed.

Answers, names and errors were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA, with pylance 15.0.0 as the
client. The object store and the bus were the test suite's stand-ins, and that store does not enforce the credentials it issues. Two runs were
used, so the ids of one slide need not match those of another. They are shortened with ….
-->

---

# Rows may pass the catalog by, a commit may not

![](assets/04-overview.svg)

<!--
This is the whole deck. Alice's job uses the Lance library as it comes from the Lance project. It writes its files directly to the object store, at
the speed of the store. The one thing it cannot do is make a version of them. For that it has to ask the catalog.

There is a second way in, where the rows are sent to the catalog and the catalog writes the files. Deck 5 follows that one. This deck follows
the client that writes for itself.

Three questions: how does the client find the table, what does its credential open, and who writes the version?

Sources: `docs/architecture/catalog.md`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# The job names a table, and neither a path nor a key

<pre><code>lance.write_dataset(
    rows,
<b>    namespace_client=catalog,</b>
<b>    table_id=["research", "bronze", "recordings"],</b>
    mode="append",
)
</code></pre>

<!--
No path, no bucket, no key. And nothing of Sjöbod's is installed: namespace_client is a parameter of Lance's own function. It takes any
catalog that speaks Lance Namespace, the specification the Lance project wrote for this.

The specification has 54 operations. The catalog refuses a few, with 406, and the refusal says what to do instead.

A name's first part is its warehouse, and a warehouse is a bucket. The project stands above the warehouse and is not in the name.

A table's very first write must also say data_storage_version="2.2" and enable_stable_row_ids=True, because neither can be added later.

Sources: `lance_docs/ns_catalog/spec.yaml`, `docs/API.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# One answer tells the library all it needs

![](assets/04-answer.svg)

<!--
The library sends POST /v1/table/research$bronze$recordings/describe with Alice's token, by itself, and this comes back. Three fields matter.

The third one is what this deck rests on. managed_versioning is a field of the specification. A Lance library that reads true there no longer
writes the version itself: it sends the commit to the catalog. The job is not told.

The credential comes without being asked for. A Lance library that is given none signs with whatever it finds in its environment. A caller who may
see the table but not read it gets the store's address and no credential.

Sources: `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `lance_docs/ns_catalog/spec.yaml`
-->

---

# Lance's own table of names gives the place

![](assets/04-find-1.svg)

<!--
How that answer is made, one step at a time. First the name. Each warehouse has a Lance table called __manifest, with one row for each name in it.
This is Lance's directory catalog, as the Lance project specifies it. It answers one question: which directory?

It is read for every request. No replica remembers where a name led, so any replica can answer.

Sources: `services/catalog/src/catalog/services/table_claims.py`, `lance_docs/ns_catalog/catalog/dir/index.md`
-->

---

# The place gives the uuid

![](assets/04-find-2.svg)

<!--
Then the catalog looks in its own database for the row that holds this place, and that row has the table's uuid. From here on the name is not used
any more: permissions, records and events all go by the uuid.

The two values look the same because the catalog names the directory of a table it creates after its uuid. A table that was registered where it
already lay keeps its own directory, such as import/field-day.

Why is the name not the key? It would end up in paths, policies and permissions, and each has rules of its own. pylance answers a path
percent-encoded, a policy may not be longer than 2 048 characters, and OpenFGA refuses an object with a space in it.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`, `packages/lakehouse/src/lakehouse/records/table_rows.py`
-->

---

# The uuid is judged, and the place gets a credential

![](assets/04-find-3.svg)

<!--
OpenFGA is asked what this caller may do with that uuid. The answer decides between a credential to read, one to write and none. Then the catalog
asks the store for a credential for that one directory.

Alice's token is never sent to the store. The catalog signs in there with its own ServiceAccount token.

And if somebody drops the table and makes another one of that name while this runs? The row has changed, and the answer is 409: describe it
and try again. It is never the other table's credential.

Sources: `services/catalog/src/catalog/services/table_claims.py`, `services/catalog/src/catalog/api/authz/write_doors.py`, `services/catalog/src/catalog/core/vending.py`
-->

---

# A grant is held on the uuid, never on the name

![](assets/04-same-1.svg)

<!--
Here is why the uuid is worth the extra step. Bob may read this table. What OpenFGA holds is a relation between Bob and table:77d3b941 and so on. The
name is only a way to get there. A grant can also be held on a role that Bob is in, and that one too points at the uuid.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`
-->

---

# Drop it, and the name can lead to another table

![](assets/04-same-2.svg)

<!--
The name is free the moment the table is dropped. Somebody makes a new table under it, and the new one has a new uuid and a new directory.

The old one lies in the trash with its files and its grants, for as long as its warehouse keeps a recovery window. It can come back, but only once the name is
free again. If several dropped tables had the name, undrop answers 409 and lists their uuids, and the caller chooses.

Sources: `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`
-->

---

# Bob's old grant does not open the new table

![](assets/04-same-3.svg)

<!--
The new table may hold something quite different. Were the grant tied to the name, Bob would read it without anybody having decided so.

The answer is 404 and not 403. Bob can still see the dropped table that had the name, and the catalog does not tell them that another table has it
now. Deck 6 has the rule.

The exception: a right on the namespace or the warehouse above holds for every table in it, the new one too. In the picture Bob had a grant on the
table alone.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`, `services/catalog/src/catalog/api/authz/decisions.py`, `services/catalog/tests/test_a_grant_is_held_by_the_objects_uuid.py`
-->

---

# No table may lie inside another, or around it

![](assets/04-place.svg)

<!--
Registering gives files that already exist a name, and copies nothing. So two names could end up on the same files, and then dropping one of them
deletes the other's rows. Lance's directory catalog allows that.

The catalog therefore refuses a place that is held, a place inside it, and a place around it. A place
beside it is free.

A unique index in the database stops two tables on one place. It cannot stop one inside another. So a claim locks its own path exclusively and every path
above it shared: overlapping claims wait for each other, and others do not.

Before the rule, eight renames of one table at once all succeeded, and left eight names on one directory (ADR 0097).

Sources: `services/catalog/src/catalog/services/table_rows.py`, `docs/adr/0097-one-dataset-location-has-one-holder-and-the-purge-spares.md`
-->

---

# A rename first writes down what it owes

![](assets/04-rename-1.svg)

<!--
A rename has to change two things that share no transaction: the name in __manifest, which is a file in the bucket, and the row in Postgres. So it
first marks the row: I owe a rename, to this new name.

The mark is also the judge. It lands only on the row as it was read. Of two renames at once one gets it and the other is told 409.

The table can still be read under its old name now.

Sources: `services/catalog/src/catalog/services/tables/rename.py`, `services/catalog/src/catalog/services/table_claims.py`
-->

---

# Stopped half-way, neither name finds the table

![](assets/04-rename-2.svg)

<!--
Lance's directory catalog has no rename. It can take a name out and put a name in, and those are two commits. Every rename has a moment
between them: about 0.4 seconds when it was captured, slowed by the recording. Here the process dies in that moment.

The files are all there, and nobody can reach them by name. But the row still says what was going on.

Sources: `services/catalog/src/catalog/services/tables/rename.py`
-->

---

# The catalog finishes it, and no file has moved

![](assets/04-rename-3.svg)

<!--
Every 30 seconds a timer looks for steps that have been owed for more than 15 minutes. By then the request that owed it can no longer be working.
The timer needs nothing from it: the row says where the rename was going, and __manifest says how far it came.

Had the new name been taken by then, it would have put the old one back. If both are taken, it reports an error every time, until an operator frees
one of them.

A rename takes as long for a terabyte as for three rows. Bob's grant opens the table under its new name, since the uuid is the same.
Deck 10 has the timer itself.

Sources: `services/catalog/src/catalog/api/name_steps.py`, `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/services/request_lease.py`
-->

---

# The credential opens one table in the bucket

![](assets/04-stencil.svg)

<!--
Now the credential. The catalog asks the store's token service for a session, and sends along a policy that names this table's directory. The store
allows only what both that policy and the catalog's own role allow.

So the store itself refuses the rest, whatever library or script is used. The catalog does not have to stand in between.

A table may also keep files in places outside its directory that the operator has allowed, and then the policy names those for reading.

When a warehouse is made, the catalog tests its store with such a credential. It refuses the warehouse if the store lets it do what it should not.

Sources: `services/catalog/src/catalog/core/vending.py`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# A writer's credential puts files, and never a version

![](assets/04-puts.svg)

<!--
Four files of the same table. The first two a client needs to write in order to prepare a commit. The third is the commit: a file with that
name is version 2, for every reader. The fourth is a tag, and whoever can write there could move any tag or branch.

The two names in the middle differ only in their ending. Lance ignores the longer one.

The policy also denies everything that ends in .manifest, because the pattern for staged files would match 9.manifest-x.manifest, which Lance reads as
a final one. A deny wins.

No credential a client gets can delete. Maintenance has its own kind, which deletes and does not put.

Because of the fourth file a branch is made by the catalog too, at branches/create. pylance's own create_branch is refused.

Sources: `services/catalog/src/catalog/core/vending.py`, `packages/lakehouse/src/lakehouse/lancekit/table_layout.py`, `services/catalog/src/catalog/api/v1/endpoints/branches.py`
-->

---

# A long job gets a new credential before the old one ends

![](assets/04-renew-1.svg)

<!--
A credential lives for 15 minutes. That is the chart's default and the shortest a store's token service gives.

The job may run all night. The library sees the end coming, since the answer says expires_at_millis, and describes the table again by itself:
at the first read with less than a minute left, measured on pylance 15.0.0 before the merge of December. The drawing is to scale.

Sources: `chart/values.yaml`, `services/catalog/src/catalog/api/v1/endpoints/tables.py`
-->

---

# Take the right away, and the last credential works until it ends

![](assets/04-renew-2.svg)

<!--
The catalog refuses the next request at once. (Somebody who may still see the table is answered, without a credential.) But a credential that is out cannot be called back: the store checks it and knows nothing of the grant.
Here it opens this one table for nine more minutes.

That is why the time is short. It can be set longer, up to 12 hours. Then the library asks less often, and this wait grows. Maintenance also has to keep
old versions longer, since somebody with a credential may still be reading them.

Sources: `chart/values.yaml`, `services/catalog/src/catalog/core/vending.py`
-->

---

# One personal column, and no credential is given

![](assets/04-classified.svg)

<!--
The table's owner has marked the column name as personal. A credential is for whole files, and Lance may put that column in the same file as the others. No
policy can say "all but this column".

So a describe now answers the store's address and no credential, and the rows leave through /query, where each read is checked and recorded and has a largest
size. The mark on any branch is enough.

This hides nothing from someone who may read the table: /query answers the column like any other. There is no right to a single column, because filters, query
plans and index statistics would each give something away (ADR 0148).

One handed out before the mark works until it ends. Maintenance still gets its own, or the table could never be cleaned up.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`
-->

---

# The library writes the rows to the store itself

![](assets/04-commit-1.svg)

<!--
Now the commit, as the library does it. It has the place and the credential, so it writes a data file. The catalog sees nothing of this and does not carry a byte.

No reader sees the rows yet, since no version names the file.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# It writes the version too, under a name nobody reads

![](assets/04-commit-2.svg)

<!--
Then it writes a complete manifest: the table as it would be with these rows. The name ends in a random id. To Lance that is a staged file, and no reader opens
it. Readers still see version 1.

If the job dies now, the files it wrote are left over and belong to no version. Maintenance removes them later (deck 8).

Sources: `packages/lakehouse/src/lakehouse/lancekit/table_layout.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# The catalog alone can call it version 2

![](assets/04-commit-3.svg)

<!--
The library asks: make this version 2, please. The catalog first judges it: the permission for this kind of change, the run, the contract, and whether the
manifest tells the truth. Deck 5 has the judging.

Then it writes the file called 2, on the condition that there is none. That is the commit, and it is the same single conditional write as in deck 3. What has
changed is who may send it.

The library knew it had to ask from one word in the describe answer. The job's code is an ordinary append. Deletes, merges, new columns and compactions take the
same way.

The alternative was to let the client commit and check afterwards. Then a bad version would be readable in the meantime.

Sources: `services/catalog/src/catalog/api/v1/endpoints/versions.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# Judge Mallory's own file, and they can still swap it

![](assets/04-swap-1.svg)

<!--
This is what would happen if the catalog judged the client's file and then committed it. The staged file is the client's. Their credential can write over it at any moment. Mallory sends an honest manifest, waits
until it has been judged, and puts another in its place.

The catalog would then commit something it has never seen.

Sources: `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# So the catalog commits a copy the client cannot reach

![](assets/04-swap-2.svg)

<!--
The catalog reads the staged file once, and writes what it read under names that end in .manifest, where no client's credential can put anything. It judges that and
commits that. Mallory can swap their own file as often as they like.

There are in fact two copies. The one it judges states another version number, so that Lance will open it. The one it commits is byte for byte
what the client sent. It has to be: a client that lost its answer reads the version back and compares it with its own.

The data files are not copied, and there the hole is only watched. The catalog writes down each file at the commit, and maintenance compares later (ADR 0184).

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`
-->

---

# An error has a part for each of its readers

![](assets/04-error.svg)

<!--
This one is real: two pylance clients appended to the same table at once, and both wanted version 4. The type and a repeated error member are left out here.

The code is the specification's, the same in every Lance catalog. On 14 the library looked at version 4, saw that it was not its own, planned again
and committed version 5. Both appends landed, and neither job noticed.

The detail is for people. A 5xx says nothing there but its status, since the cause may name inner addresses. The instance is the request's trace id, and it
finds the cause in the log.

A few more codes: 4 is no such table, 13 a request to correct, 15 a missing right, and it names which one, 17 wait and send again. 18 means that a write may have been
applied: read first.

Sources: `packages/lakehouse/src/lakehouse/problems/envelope.py`, `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `lance_docs/ns_catalog/namespace/operations/errors.md`
-->

---

# In one pod, a few large inserts take everybody down

![](assets/04-pods-1.svg)

<!--
Some requests are heavy. One insert of 128 MiB took a catalog process from 279 to 792 MiB of memory, and eight at once took it to 3.7 GiB. That was
measured on 2026-12-25 with no limit set, before the December merge, and it is in ADR 0239.

A pod has a limit, and Kubernetes ends the one that passes it. With it go all the small requests: everybody's permission checks, describes and
commits.

Sources: `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`
-->

---

# With pods of their own, they take down only each other

![](assets/04-pods-2.svg)

<!--
So the chart runs the catalog twice: one image, one ServiceAccount, two Deployments. The doors that read or rewrite rows run in catalog-rows, with a limit
of 3 GiB. All others stay in catalog, with 640 MiB. A stock client's version/create stays there too, because what it reads is bounded.

A client knows one address. The catalog passes a row request on whole, with the caller's token, and the rows pod checks it from the beginning. No pod takes
another's word for who is calling. A small query or insert took 2 to 3 ms longer that way, measured on 2026-12-25 between two processes on one host
(ADR 0239).

The rows pods also refuse before they are full: eight such writes or 512 MiB at once, then 429.

Turned down: a second container in the same pod, because a pod with one container down gets no requests at all.

Sources: `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`, `services/catalog/src/catalog/api/row_doors.py`, `chart/templates/services.yaml`, `chart/values.yaml`
-->

---

# When the rows pod dies, the answer says whether to send again

![](assets/04-half.svg)

<!--
An insert was on its way when the rows pod died. Did it land? The catalog was passing the body on, so it knows how much of it the pod can have had.

A row door writes only when it has the whole body. With a part missing nothing was written, and the answer is 503: send it again in 5 seconds.

With the whole body sent it may be in the table, so the answer is 500 with code 18. Sending it again might write the rows twice.

An Idempotency-Key makes the second case safe as well: 503, again in 60 seconds, for insert, merge, update, delete and a create that does not overwrite. A
query only reads, so it is always safe to repeat.

Sources: `services/catalog/src/catalog/api/row_doors.py`, `tests/integration/test_a_lost_rows_answer_says_whether_to_send_again.py`
-->

---

# What the door does not do for you

![](assets/04-limits.svg)

<!--
A credential that is out works until it ends.

A store's policy cannot say "only if it is not there", so a writer can put other bytes over a data file, even after the commit. Maintenance finds it later.

The catalog builds no index: that reads a whole column, so it runs on your own compute, and is committed through the same door.

There is no right to one column. Whoever may read the table may read all of it, marked columns too.

And large results do not come through the catalog. An answer of /query holds 16 MiB at most, and the body of an insert 256 MiB. With a credential there is no such limit.

Sources: `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/v1/endpoints/indices.py`, `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `chart/values.yaml`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
