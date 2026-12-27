---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 1 of 13" -->

# Sjöbod: a governed lakehouse

## Bring any compute. The catalog decides, records and announces.

<!--
The whole system in one sitting, with real requests. The other twelve decks each open one part. It assumes that the listener has
used an object store and a REST API, and nothing about Lance.

Requests, answers, rows, bucket listings and call traces were captured on 2026-12-27 from the catalog running on real Postgres 19 and a
real OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker). The milliseconds show the
order and the overlap of calls on one machine. They are not production latencies.

The slides come from a few such runs, so a table's uuid differs between some of them. Code is the repository's, shortened where … stands.

A sjöbod is a boathouse, where boats and nets are kept. It does not fish.

Sources: `README.md`, `docs/architecture/index.md`
-->

---

# Four questions, and the request that answers each

<table class="plain tight">
<tr><td><strong>question about a table</strong></td><td><strong>request</strong></td><td><strong>the answer, shortened</strong></td></tr>
<tr><td>What was it made from?</td><td><code>GET /management/v1/table/{id}/upstream</code></td><td><code>"name": "research$bronze$recordings", "input_version": 2, "job": "split-recordings", "author": "dex~alice"</code></td></tr>
<tr><td>May Bob open it?</td><td><code>POST /v1/table/{id}/describe</code>, as Bob</td><td><code>403 can_get_metadata required on table:research$bronze$recordings</code></td></tr>
<tr><td>Is this write allowed?</td><td>the write itself</td><td><code>400 commit refused: a write under a namespace that requires a run names its run … and its inputs …</code></td></tr>
<tr><td>What changed since I looked?</td><td><code>GET /management/v1/commit-events?since=0</code></td><td><code>"seq": 1, "type": "sjobod.lineage.run.complete.v1", "subject": "table:837646ad-…"</code></td></tr>
</table>

In a bucket of files the answers are in a wiki, in somebody's head, or in a folder called `recordings_final`. Sjöbod puts a **catalog** in front of the bucket: one REST service that every commit to a table passes.

**It is a lakehouse with one table format, Lance.** The files stay in your bucket. The catalog decides who may read and commit, records what a version was made from, and announces it. It runs no pipeline and names no engine.

<p class="src">docs/catalog-openapi.json: 54 paths of the Lance Namespace API, 134 of Sjöbod's own under /management/v1</p>

<!--
A table is written warehouse$namespace$table. Bronze and silver are only names somebody chose. A warehouse is one bucket, and belongs to a
project, which is where people and roles are.

dex~alice is a principal: the sign-in service's name, then its id for the person.

"Every commit" means every one made with the credentials Sjöbod gives out. An operator who holds the bucket's own key can write past it, and an
hourly walk looks for that.

Sources: `docs/catalog-openapi.json`, `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`
-->

---

# The whole system

![w:1130](assets/01-components.svg)

**Two ways in: the catalog for the decision, the store for the bytes.**

<p class="src">helm template of chart/ and operator/charts/sjobod-operator, release sjobod</p>

<!--
Arrows show who calls. The browser and the pipeline also go to the sign-in service themselves, for their token. All pods but the operator's come from the product chart. The catalog and maintenance are one image with two commands, and
the rows pods are the catalog's image and command again: they read whole columns into memory, so a heavy request can end only them.

Not drawn: maintenance also calls Postgres, the store, the bus and the secret store itself, and services send telemetry to the platform's
OTLP gateway when that is on. An installation can add one small Deployment, <release>-issuer-mirror, which copies the issuer's public keys
(`lance.issuerMirrored`). The Gateway's own object is the platform's; the chart attaches two HTTPRoutes to it.

On a developer's machine a fixture stands in for each platform service. The chart runs OpenFGA itself unless `openfga.enabled` is false.

Sources: `chart/templates/services.yaml`, `chart/templates/route.yaml`, `chart/templates/console.yaml`, `chart/templates/maintenance.yaml`, `chart/templates/issuer-mirror.yaml`, `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`
-->

---

# Every arrow presents an identity

<div class="cols">
<div>

<p class="filename">the maintenance pod, as the chart renders it</p>

<pre><code>volumes:
- name: identity-sjobod-catalog
  projected:
    sources:
    - serviceAccountToken:
        path: token
        audience: sjobod-catalog<i>1</i>
        expirationSeconds: 600<i>2</i>
- name: identity-sjobod-object-store
  projected:
    sources:
    - serviceAccountToken:
        path: token
        audience: sjobod-object-store
        expirationSeconds: 600
… <i>3</i></code></pre>

<ol class="marks">
<li>Each service takes only a token made out to it.</li>
<li>The kubelet renews the file before it ends.</li>
<li>Three more: <code>sjobod-bus</code>, <code>sjobod-openbao</code>, <code>sjobod-otlp</code>.</li>
</ol>

</div>
<div>

<table class="plain tight">
<tr><td><strong>caller → callee</strong></td><td><strong>presents</strong></td><td><strong>lasts</strong></td></tr>
<tr><td>person → catalog</td><td>the sign-in service's token</td><td>the issuer decides</td></tr>
<tr><td>pod → catalog, OpenFGA</td><td>its ServiceAccount token</td><td>10 min</td></tr>
<tr><td>pod → S3 store</td><td>that token, traded at STS for a session</td><td>1 h</td></tr>
<tr><td>client → S3 store</td><td>a session the catalog narrowed to one table</td><td>15 min</td></tr>
<tr><td>pod → Postgres</td><td>a login the secret store made</td><td>1 h</td></tr>
<tr><td>pod → NATS</td><td>that token, traded for a bus user</td><td>5 min</td></tr>
</table>

**No pod is trusted for where it runs.** Only the sign-in service's public keys are read without an identity. The price is that the platform must supply an STS, a secret store that issues logins, and a cluster issuer they can verify.

</div>
</div>

<p class="src">helm template of chart/, 2026-12-27 · volumes of sjobod-maintenance-worker</p>

<!--
The YAML is the render, with its flow mappings written out over more lines.

STS is the store's token service: it takes a signed token and answers a key pair that expires. The alternative that was turned down is one
static key in a Kubernetes Secret, shared by every service: the store then cannot tell who is asking, and a leaked key works until somebody notices.

Lifetimes are the chart's: expirationSeconds 600, LANCE_S3_SESSION_SECONDS 3600, LANCE_VENDING_TTL_SECONDS 900, default_ttl 3600 of the
database role, sessionSeconds 300 of the bus.

Deck 6 is about people and rights, deck 11 about installing this.

Sources: `chart/templates/maintenance.yaml`, `chart/templates/nats-permissions.yaml`, `chart/templates/secret-store-identities.yaml`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# A table, as it lies in the bucket

<div class="cols wide-left">
<div>

<p class="filename">s3://research-9af57bb1/ · captured after a create and one append</p>

<pre><code>619fe647-ea6d-486c-b292-4cb986196359/<i>1</i>
  .lance-reserved                                 0
  data/1100011001001111….lance                 9524<i>2</i>
  data/1001100001001101….lance                 5352
  _transactions/0-a0dec6ef-14e5-….txn           658
  _transactions/1-11aa38f9-e804-….txn           261
  _versions/18446744073709551614.manifest      1354<i>3</i>
  _versions/18446744073709551613.manifest      1076
b9fb9cf5-dfbf-4201-829a-876730bb3dca/
  …
__manifest/<i>4</i>
  data/111100100100100000101010b2752a47….lance 2029
  _versions/18446744073709551609.manifest       823
  …</code></pre>

</div>
<div>

<ol class="marks">
<li>The folder is the table's uuid, not its name. A rename moves no file.</li>
<li>Rows, by column. Two recordings with their sound in the first file, a third in the second.</li>
<li>One manifest per version: the list of files that version consists of. The number is 2<sup>64</sup> − 1 − version, so the newest sorts first.</li>
<li>A Lance table too: the Lance Namespace directory that maps names to folders.</li>
</ol>

</div>
</div>

**An append adds files and changes none.** Version 1 is still whole beside version 2. A commit is the creation of one small manifest, and the store is asked to create it only if it is not there yet, so two writers cannot both make version 3.

<p class="src">listed with boto3 from the capture's bucket · sizes in bytes</p>

<!--
That request is If-None-Match: *. A store that ignores it cannot hold the lakehouse, and the catalog tests for it when a warehouse is added.

The alternative is what Iceberg does: the pointer to the current version lives in the catalog's database, and each commit is a transaction there.
Lance puts the decision in the object store, so the bucket can be read without any database.

Old versions stay until maintenance removes them: 7 days by default, longer when a tag or a policy says so.

Deck 3 opens these files.

Sources: `lance_docs/lance/format/table/transaction.md`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`, `services/catalog/src/catalog/services/storage_probe.py`
-->

---

# The same table, as rows

<div class="dense">

```text
sjobod.governed_objects
object_uuid    kind   name                        claimed_path                      protected  revision
619fe647-ea6d… table  research$bronze$recordings  research-9af57bb1/619fe647-ea6d…  f          1
b9fb9cf5-dfbf… table  research$silver$segments    research-9af57bb1/b9fb9cf5-dfbf…  f          1

sjobod.provenance
table_uuid     version  operation     author     job               inputs
619fe647-ea6d…       1  create_table  dex~alice                    []
619fe647-ea6d…       2  insert        dex~alice                    []
b9fb9cf5-dfbf…       1  create_table  dex~alice  split-recordings  [{"uuid": "619fe647-ea6d…", "version": 2}]
b9fb9cf5-dfbf…       2  insert        dex~alice  split-recordings  [{"uuid": "619fe647-ea6d…", "version": 2}]

sjobod.provenance_links
out_table      in_table       last_version  last_committed_at
b9fb9cf5-dfbf… 619fe647-ea6d…            2  2026-12-27 11:05:43.764064+00
```

</div>

<table class="plain tight">
<tr><td><strong>the bucket knows</strong></td><td><strong>Postgres knows</strong></td></tr>
<tr><td>a version's rows, and which is the newest</td><td>which place belongs to which table, who committed, and what was made from what</td></tr>
<tr><td>the run, inside the commit's transaction</td><td>the run again, so that "what was made from this?" opens no table</td></tr>
</table>

**When they disagree about a version, the bucket is right.** The catalog writes the provenance after the commit, and a reconciler looks for commits that have none.

<p class="src">SELECT on the capture's database, some columns left out · 37 tables in schema sjobod</p>

<!--
claimed_path is unique, and no path may contain another, so two tables can never share files by accident.

Who may do what is in neither: that is in OpenFGA, keyed by the same uuid.

Until ADR 0230 the catalog kept its records as objects in the bucket. Two requests that change one record then need a compare-and-swap for each
object, and a rule over two records had nobody to check it. Deck 10 has the rows, deck 7 provenance.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`, `packages/lakehouse/src/lakehouse/records/table_rows.py`
-->

---

# What a client needs

<div class="cols wide-left">
<div>

<pre><code>catalog = lance_namespace.connect("rest", {<i>1</i>
    "uri": "https://lakehouse.example.com/api/catalog",
    "headers.Authorization": "Bearer " + token})

recordings = lance.dataset(namespace_client=catalog,<i>2</i>
    table_id=["research", "bronze", "recordings"])
clips = recordings.to_table(columns=["id", "station"])

run = {
  "sjobod.run_id": str(uuid.uuid4()),<i>3</i>
  "sjobod.job_namespace": "audio-pipeline",
  "sjobod.job": "split-recordings",
  "sjobod.inputs": json.dumps([{
    "table": ["research", "bronze", "recordings"],
    "version": recordings.version}])}

lance.write_dataset(segments, namespace_client=catalog,
    table_id=["research", "silver", "segments"],
    mode="append", transaction_properties=run)<i>4</i></code></pre>

</div>
<div>

<ol class="marks">
<li>The published Lance Namespace client. Sjöbod ships no library of its own.</li>
<li>pylance asks the catalog where the table is and gets a store session with the answer.</li>
<li>Who, which job, from what. A namespace can require it.</li>
<li>Written to the store by this process, committed by the catalog.</li>
</ol>

<p class="filename">what it printed</p>

```text
version 2 rows 3 […]
[{'id': 1, 'station': 'pier'}, …]
committed version 2
```

</div>
</div>

**There is nothing to install but Lance.** Sjöbod's own part is the four `sjobod.*` keys, and they travel in a field Lance already has.

<p class="src">run with pylance 15.0.0 against the capture's catalog · docs/getting-started/python.md</p>

<!--
segments is an Arrow table with the columns recording, start_s and text. The address on the slide is made up; the run used a local one.

A job that outlives its token gives the client a context provider in place of the header: it is asked for a token before each request. The
documentation's own code is run by the test suite against a real catalog.

A small job can also post its rows to the catalog's insert door, and never hold a store key. The rows then go through the rows pods' memory.

Sources: `docs/getting-started/python.md`, `tests/integration/test_the_python_recipes_run_against_a_catalog.py`, `services/catalog/src/catalog/core/run_context.py`
-->

---

# That append, on a time axis

![w:1020](assets/01-client-commit.svg)

<table class="plain tight">
<tr><td><strong>measured for this one append</strong></td><td><strong>store requests</strong></td><td><strong>SQL</strong></td><td><strong>checks</strong></td></tr>
<tr><td>this way: the client writes the files</td><td>6 by the client, about 70 by the catalog</td><td>31</td><td>5</td></tr>
<tr><td>posted to the insert door (deck 5's trace)</td><td>21, all by the catalog</td><td>19</td><td>2</td></tr>
</table>

**The rows never pass the catalog, which pays for it in small requests:** it opens and checks what a client staged before it counts. Large writes gain.

<p class="src">client.py, step "commit" · 3 requests to the catalog: describe, version/list, version/create</p>

<!--
The client's session may write data files and a staged manifest. It may not write the file that makes a version current, which is the next slide.

In version/create the catalog copies the client's manifest to a detached name that no reader lists, opens it, checks schema, files, contract,
rights and the run, and then creates the final name with If-None-Match.

Most of the catalog's store requests are repeated reads of __manifest: a name is resolved again each time a decision rests on it.

SQL is counted without COMMIT. Two of the traced requests lost their label of who signed them, which is why it says about.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# The session a writer gets

<div class="cols wide-left">
<div>

<p class="filename">the policy sent with the exchange; … stands for the bucket and the table's folder</p>

<div class="dense">

<pre><code>{"Sid": "ListTablePrefix", "Effect": "Allow",
 "Action": ["s3:ListBucket"], "Resource": "…",
 "Condition": {"StringLike": {"s3:prefix": ["bb6b808f-…/*"]}}},<i>1</i>
{"Sid": "TableObjects", "Effect": "Allow",
 "Action": ["s3:GetObject"], "Resource": "…/*"},
{"Sid": "StagedCommit", "Effect": "Allow",
 "Action": ["s3:PutObject", "s3:AbortMultipartUpload"],
 "Resource": ["…/data/*", "…/_versions/*.manifest-*",<i>2</i>
              "…/_transactions/*", "…/_deletions/*",
              "…/_indices/*", "…/tree/*"]},
{"Sid": "NeverAFinalManifest", "Effect": "Deny",
 "Action": ["s3:PutObject"], "Resource": "…/*.manifest"}<i>3</i></code></pre>

</div>

</div>
<div>

<ol class="marks">
<li>One table's folder. Its neighbour in the same bucket cannot be listed.</li>
<li>A staged manifest has a uuid after its name, and no reader takes it for a version.</li>
<li>The final name is refused, so a client cannot finish a commit alone.</li>
</ol>

<p class="filename">what each caller got</p>

<table class="plain tight">
<tr><td>Alice, writer</td><td>all four statements</td></tr>
<tr><td>Alice, asking to read</td><td>the first two</td></tr>
<tr><td>Bob, may see the table exists</td><td>its address, and no key</td></tr>
</table>

</div>
</div>

**The store does the refusing, not the client library.** The catalog keeps no long-lived store key to leak: it trades its pod's token for this session, which ends after 15 minutes. Turned down: signing each store request for the client, which puts the catalog in the path of every read.

<p class="src">services/catalog/src/catalog/core/vending.py · build_session_policy, _tier_statements</p>

<!--
Captured from the policy the stand-in's token service received. The stand-in does not enforce policies; the suite judges the policy with an IAM
evaluator, and a lane does so against a real RustFS.

Bob held the describer right on the table. A request for a read session was answered 403, can_read_data required.

A session cannot be called back. A right that is revoked now still reads for up to 15 minutes with a key given out before. A table with a
column marked as classified gets no session at all, and is read through the catalog.

Sources: `services/catalog/src/catalog/core/vending.py`, `tests/integration/test_a_write_vend_reaches_only_what_its_rung_may_change.py`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# A write in outline

![w:1140](assets/01-traced-write.svg)

**Decide, commit, then tell.** The commit is one request to the store. What comes after can be repeated: a crash there never undoes the version, and delays its event. One case loses the event, and is on the limits slide.

<p class="src">the insert door, from deck 5's trace: 19 SQL statements, 21 store requests, 2 checks, 1 publish</p>

<!--
This is the other way to write: the rows are posted to the catalog. Deck 5 shows every call, the race of two writers, and where a process can
die. One case is not covered: a plain append without an Idempotency-Key whose process dies in the instant after the commit is counted, and
never announced.

An OpenFGA that does not answer is no yes: the write is refused with 503.

Turned down: publish first, and commit after. An event about a version that never came cannot be taken back.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/core/write_judge.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# What the catalog refuses, and with which words

<table class="plain tight">
<tr><td><strong>somebody</strong></td><td><strong>status · code</strong></td><td><strong>detail, as sent</strong></td></tr>
<tr><td>sends no token</td><td>401 · 16</td><td><code>Missing bearer token</code></td></tr>
<tr><td>has no right to the table</td><td>403 · 15</td><td><code>can_write_data required on table:research$silver$photos</code></td></tr>
<tr><td>writes under the run rule and names no run</td><td>400 · 13</td><td><code>commit refused: a write under a namespace that requires a run names its run (sjobod.run_id) and its inputs (sjobod.inputs) …</code></td></tr>
<tr><td>drops a column the table's contract promises</td><td>409 · 19</td><td><code>drop_columns: the commit breaks the table's data contract 'segments' version 1.0.0: column 'start_s' is gone (dropped or renamed) …</code></td></tr>
<tr><td>posts 300 MB of rows</td><td>413 · 13</td><td><code>request body exceeds the 268435456-byte limit of this route; write large payloads directly to object storage with vended credentials …</code></td></tr>
</table>

Each is an RFC 9457 problem with the Lance Namespace error code, so a stock client raises its own typed error:

<div class="dense">

```json
{"type": "https://lance.org/problems/permissiondeniederror", "title": "PermissionDeniedError",
 "status": 403, "detail": "can_write_data required on table:research$silver$photos", "code": 15, …
 "instance": "1960e2f22a7717c2b50e80ff3a9ec3df"}
```

</div>

**Two rules belong to the table's people, not to the platform.** A project's admin turns the run rule on for a namespace. A table's owner sets its contract.

<p class="src">five captured answers · packages/lakehouse/src/lakehouse/problems/ns_errors.py</p>

<!--
The body also has error, the same text as detail, for clients that read that field. instance is the request's trace id, so an answer can be found in the traces.

A caller who may see nothing above the table gets 403, whether the table exists or not. One who may see the namespace gets 404 for a table that
is not theirs to see.

A table without a contract and a namespace without the rule accept any write its caller may make. Deck 5 has the order of the checks, deck 6
the rights.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/DATA-CONTRACT.md`, `packages/lakehouse/src/lakehouse/problems/ns_errors.py`
-->

---

# Swap sound for pictures

<div class="cols">
<div>

<p class="filename">research$bronze$recordings</p>

```python
schema = pa.schema([
    ("id", pa.int64()),
    ("station", pa.string()),
    ("recorded_at", pa.timestamp("us", tz="UTC")),
    lance.blob_field("audio")])
```

</div>
<div>

<p class="filename">research$silver$photos</p>

```python
schema = pa.schema([
    ("id", pa.int64()),
    ("camera", pa.string()),
    lance.blob_field("photo"),
    ("embedding", pa.list_(pa.float32(), 4))])
```

</div>
</div>

<table class="plain tight">
<tr><td></td><td><strong>recordings</strong></td><td><strong>photos</strong></td></tr>
<tr><td>request</td><td><code>POST /v1/table/research$bronze$recordings/create</code></td><td><code>POST /v1/table/research$silver$photos/create</code></td></tr>
<tr><td>answer</td><td><code>{"location": "s3://…", "version": 1}</code></td><td><code>{"location": "s3://…", "version": 1}</code></td></tr>
<tr><td>provenance row</td><td><code>1  create_table  dex~alice</code></td><td><code>1  create_table  dex~alice  split-recordings  [{… "version": 2}]</code></td></tr>
<tr><td>Bob writes to it</td><td><code>can_write_data required on table:…</code></td><td><code>can_write_data required on table:…</code></td></tr>
</table>

**The schema is the only thing that differs.** The platform asks for no column of its own, and no part of the catalog, maintenance or the events has a branch for sound, pictures or text. Where a question needs the name of a kind of data, the answer belongs in the pipeline.

<p class="src">both tables created through the same door in the capture · photos under the run rule, which is why its row names a run</p>

<!--
A blob field is a column of large values that Lance stores apart, so that rows can be read without them.

The photos were made with the sound example's run headers, which shows how little the platform knows: it checks that the named input exists and may
be read, not that a picture can come from a recording.

The console is the one place that looks at content: it plays a sound and shows a picture when a value's bytes say that it is one.

Sources: `docs/adr/0156-the-audit-grilling-amends-0155.md`, `docs/WRITE-GOVERNANCE.md`
-->

---

# From a table back to its sources

<div class="shot wide">

![](assets/lineage.webp)

</div>

**Nobody drew this.** Each arrow is a commit that named its job and its inputs. `GET …/upstream` gives a program the same links, and its `"complete": false` says that something was left out, such as a table the caller may not see.

<p class="src">the console's lineage tab · GET /management/v1/table/{id}/upstream</p>

<!--
The picture is taken by the documentation's own command from the built console, with made-up tables.

A job that names no input leaves no arrow, unless its namespace has the run rule. And the rule asks that inputs are named, not that they are true: the
catalog cannot know what a program really read.

Turned down: a lineage service beside the catalog. It kept a second record of the same links, and the two could disagree.

Sources: `docs/LINEAGE.md`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# Every announced commit is one event

<div class="cols wide-left">
<div>

<p class="filename">GET /management/v1/commit-events?since=0&amp;limit=50</p>

<div class="dense">

<pre><code>{"seq": 1,<i>1</i>
 "event": {
  "specversion": "1.0", …
  "id": "b989dc49-baee-8b66-ab0d-a18d7739d26f@COMPLETE",<i>2</i>
  "source": "urn:sjobod:catalog",
  "type": "sjobod.lineage.run.complete.v1",
  "subject": "table:837646ad-c305-4344-b512-2ef6e58bc4c3",
  "time": "2026-12-27T09:58:04.894556Z", …
  "data": {<i>3</i>
   "eventType": "COMPLETE", …
   "run": {"runId": "b989dc49-…", "facets": {
     "sjobod_lance": {"operation": "create_table", "version": 1, …},
     "sjobod_author": {"sub": "dex~alice", …}, …}},
   "job": {"name": "create_table.research$bronze$recordings", …},
   "inputs": [],
   "outputs": [{"name": "research$bronze$recordings", …}]}, …}}</code></pre>

</div>

</div>
<div>

<ol class="marks">
<li>The cursor. Keep it, and ask again with <code>since</code>.</li>
<li>The same id if the event is ever sent twice.</li>
<li>An OpenLineage event in a CloudEvents envelope, two published formats.</li>
</ol>

A follower polls this door with its ordinary token. It sees the events of tables it may see, and needs no login to the bus.

The bus keeps 7 days. A follower that was away longer reads the tables again.

</div>
</div>

**This feed is how the next step of a pipeline starts.** The lakehouse copies no rows from one table to the next: your scheduler reads the feed and runs your job.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/commit_events.py · captured, shortened</p>

<!--
What is not in the feed: a plain append whose author was lost in a crash (deck 5). It is counted and raises an alert.

Turned down: letting clients subscribe to the bus. Its streams and subjects would then be a public contract, and every client would need a user on it.

Seven days is nats.streamMaxAgeSeconds. Deck 7 has the event whole, and how it is signed.

Sources: `docs/COMMIT-EVENTS.md`, `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`
-->

---

# A dropped table comes back until its deadline

![w:1060](assets/01-table-states.svg)

<table class="plain tight">
<tr><td><strong>who acts</strong></td><td><strong>on what</strong></td><td><strong>default</strong></td></tr>
<tr><td>a person</td><td>drop, and undrop with data, versions and grants</td><td>7 days (<code>LANCE_TRASH_GRACE_DAYS</code>), or the warehouse's own</td></tr>
<tr><td>maintenance</td><td>versions older than a table's policy, once 20 can go</td><td>7 days (<code>maintenance.olderThanDays</code>)</td></tr>
<tr><td>maintenance</td><td>the files of tables past their deadline</td><td><strong>off</strong> (<code>maintenance.trashPurge</code>)</td></tr>
<tr><td>your job</td><td>compaction and index builds that <code>…/maintenance/due</code> lists</td><td>nothing runs until you run it</td></tr>
</table>

**Cleaning is the platform's, rebuilding is yours.** A compaction reads and writes whole columns, so it runs on compute you size, and its commit is judged like any other.

<p class="src">chart/values.yaml · POST /v1/table/{id}/drop, POST /management/v1/table/{id}/undrop</p>

<!--
The name is free the moment a table is dropped. An undrop is refused with 409 when somebody took the name.

A protected table refuses the drop, 409, until the protection is cleared or the request says force=true.

With trashPurge off, "gone" means that nobody can bring the table back while its files still cost money. Whoever must prove that data was deleted
turns it on; deck 9 is about that. A drop with purge=true deletes the files whatever the setting says.

Sources: `chart/values.yaml`, `docs/MAINTENANCE-JOBS.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# The same doors, for people

<div class="shot wide">

![](assets/table.webp)

</div>

**The console has no backend.** It is static files. The browser signs in, then calls the same `/api/catalog/…` with the person's own token, so it can show nothing that the catalog would refuse that person.

<p class="src">frontend/console</p>

<!--
Rows, versions, branches, contract, access and lineage are tabs here. A button somebody may not use is grey or missing. That is a courtesy; the
refusal is the catalog's.

Deck 13 follows the sign-in request by request.

Sources: `docs/getting-started/console.md`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# Take one platform service away

<table class="plain tight">
<tr><td><strong>gone</strong></td><td><strong>it is asked for</strong></td><td><strong>what a caller sees meanwhile</strong></td><td><strong>drill</strong></td></tr>
<tr><td>S3 store</td><td>files, and the commit itself</td><td>a write gets 503, or no answer within the catalog's time limits; it does not land</td><td>30 s</td></tr>
<tr><td>OpenFGA</td><td>may this caller do this?</td><td>503. Never a yes, and never a 403 that looks like a missing right</td><td>31 s</td></tr>
<tr><td>NATS, 3 nodes for 70 s</td><td>carry events, hold maintenance's queue</td><td>commits land; their events wait as rows and are sent later</td><td>131&nbsp;s</td></tr>
<tr><td>Sign-in</td><td>its public keys, read every 300 s</td><td>tokens already issued go on working; nobody new can sign in, and a catalog pod that starts now answers 503</td><td>135&nbsp;s</td></tr>
<tr><td>Secret store, sealed</td><td>signing keys, database logins</td><td>writes land until the signer's login has ended (15 min; 2 in the drill) and the key is read again, then 503 before the commit</td><td>294&nbsp;s</td></tr>
<tr><td>the catalog, killed with 4 writers</td><td>everything above</td><td>each acknowledged commit is there once; an unanswered one at most once</td><td>53 s</td></tr>
</table>

**Without Postgres every commit is refused and every governed door answers 503. It has no drill in this list.** With the store it is also one of the two things to back up, taken at one point in time. Sjöbod's own pods hold nothing that must be saved.

<p class="src">docs/RESILIENCE.md · tests/e2e-py/test_the_estate_is_resilient.py, whole runs in CI on 2026-12-26</p>

<!--
The times are each drill's whole run, outage and recovery included. They are quoted from the documentation and were not measured for this deck.

At the end of a drill every version the drill's pipeline made is a commit that carries its run, and no event is owed any more.

The catalog reads its signing key again every 300 s. After its login has ended it drops the key at the next reading, which is why the drill
takes longer than the 2 minutes.

Why the signature stops writes: each commit's event is signed. A commit that could not be announced would be a change nobody hears of, so the catalog
refuses it first.

Deck 12 walks through each one.

Sources: `docs/RESILIENCE.md`, `docs/DURABILITY.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Four facts judge a design, and a line carries each

<div class="cols">
<div>

<p class="filename">GitOps · a project is a resource an operator applies</p>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseProject
metadata: {name: research}
spec: {id: research, admins: ["dex~alice"]}
```

After that the catalog answers `"managed_by": "git"`, and lets nobody else delete or protect the project.

<p class="filename">Cloud native · chart/templates/_helpers.tpl</p>

```text
{{ fail "postgres.enabled is false, so the Postgres
holding the catalog's database is the platform's:
set postgres.externalHost to its host …" }}
```

The chart will not bring a database along. It stops the install and names the setting.

</div>
<div>

<p class="filename">Lance's own way · api/v1/endpoints/tables.py</p>

```python
response.managed_versioning = True
```

One field of the Lance Namespace specification makes stock pylance hand its commit to the catalog. No fork, no plugin.

<p class="filename">Zero trust · a pod of ours that calls the store</p>

```yaml
serviceAccountToken: {path: token,
  audience: sjobod-object-store,
  expirationSeconds: 600}
```

The store checks who is asking. No long-lived key is in a value, a variable or an image.

</div>
</div>

**When two designs are possible, the one that breaks a fact loses.** A static store key is simpler and breaks the fourth. A `kubectl` step in a runbook is quicker and breaks the first.

<p class="src">CLAUDE.md · Engineering principles</p>

<!--
Use this slide again later: when somebody asks why a thing is not done the easy way, name the fact it would break.

They cost something. A development machine needs stand-ins for seven services, and a store without a token exchange can be used only through the
catalog's own data doors for clients.

Sources: `operator/api/v1alpha1`, `chart/templates/_helpers.tpl`, `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`, `lance_docs/ns_catalog/spec.yaml`
-->

---

# What Sjöbod is not, and what to use then

<table class="plain tight">
<tr><td><strong>you need</strong></td><td><strong>use</strong></td><td><strong>because Sjöbod</strong></td></tr>
<tr><td>Iceberg tables</td><td>Apache Polaris or Lakekeeper</td><td>holds Lance tables and no other format, for good</td></tr>
<tr><td>one register over many formats and databases</td><td>Unity Catalog, Apache Gravitino</td><td>opens the files to judge a commit, which it can do for one format</td></tr>
<tr><td>a SQL engine or a warehouse to query</td><td>DuckDB, Spark, Ray, whatever reads Lance</td><td>has a small query door for looking at rows, with a 16 MB answer</td></tr>
<tr><td>a scheduler, or connectors to sources</td><td>the one you have</td><td>starts no job, and fetches nothing</td></tr>
<tr><td>a model registry</td><td>one of your own</td><td>governs tables, not models</td></tr>
</table>

<table class="plain tight">
<tr><td><strong>measured 2026-07-24: a Lance table in</strong></td><td><strong>operations of the namespace API's 54</strong></td><td><strong>commits pass the catalog</strong></td></tr>
<tr><td>Unity OSS, Polaris, Iceberg REST</td><td>8 basic registry operations</td><td>no</td></tr>
<tr><td>Gravitino ≥ 1.1.0</td><td>15; no transactions, versions, tags, branches, indexes or data operations</td><td>no</td></tr>
<tr><td>Lakekeeper 0.13.1</td><td>a generic table: identity, rights, sessions, soft delete</td><td>not in its API</td></tr>
</table>

**A catalog that sees no commit can neither judge nor record it.** That is why Sjöbod has its own. If names, rights and sessions are enough for you, the decision record itself says that Lakekeeper does that part better.

<p class="src">docs/adr/0107 · the comparison, and the decision to keep our own</p>

<!--
The figures are quoted from the decision record of July. Those projects have moved since, and nobody has measured them again for this deck.

"For good" is a ruling and not a gap in the plan. A second format would put the commit pointer in the catalog, and the judging of a write and the
erasure check would each have to be written again.

The record names more reasons, which all follow from knowing Lance: sessions for tables with several base paths, history held for clones and
branches, rules for blob columns, and lineage that knows branches.

The price of our own is capacity: the namespace specification moves, and we follow it alone.

Sources: `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`, `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `services/catalog/src/catalog/core/formats.py`
-->

---

# Limits, and where to go next

<div class="cols">
<div>

**What this does not promise**

* The catalog checks that a run's inputs are named and readable. It cannot check that they are true.
* A store session lives on for up to 15 minutes after a right is revoked.
* A plain append that dies in the instant after its commit is counted, and never announced. Send an `Idempotency-Key`.
* Files of a dropped table stay until `maintenance.trashPurge` is on.
* Two tables cannot be committed together.
* It is a work in progress, and holds test data only.

</div>
<div>

<table class="plain tight">
<tr><td><strong>you</strong></td><td><strong>decks</strong></td></tr>
<tr><td>write pipelines</td><td>2 your own pipeline · 3 Lance · 7 provenance and events · 8 how a table ages</td></tr>
<tr><td>run the platform</td><td>6 who may do what · 10 the records · 11 installed from git · 12 when things break</td></tr>
<tr><td>answer for the data</td><td>5 a write · 6 who may do what · 7 provenance · 9 erasing a person</td></tr>
<tr><td>will change the code</td><td>4 the catalog · 5 a write · 13 the console and the code, then the rest</td></tr>
</table>

Or start with "Use Sjöbod from Python": from a token to a table with its lineage, on one page.

</div>
</div>

**Most of these are choices with a cost. The deck on each part says what the other choice was.**

<p class="src">docs/getting-started/python.md · docs/slides/</p>

<!--
Two tables cannot be committed together because each commit is one conditional write to one table's folder. A pipeline that writes two names the same
run in both, and a reader finds them by it.

Sources: `docs/getting-started/python.md`, `docs/WRITE-GOVERNANCE.md`, `docs/slides/PLAN.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
