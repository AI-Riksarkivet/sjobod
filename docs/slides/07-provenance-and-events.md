---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 7 of 13" -->

# Provenance and events

## The commit, its provenance and its event cannot disagree for long

<!--
Assumes deck 5: how a write is judged and committed, the row an event is owed as, and the reconciler that finds commits nobody announced.

The deck goes in the order the data does: the four provenance tables and the walk over them, then the event and its signature, then the
stream and the feed that readers follow.

One example runs through it. recordings, in bronze, was read to write segments, in silver, and segments was read to write words, in gold.
Alice may see all three. Bob may read recordings and words, and has no right on segments.

Requests, answers, rows and events were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA. The object store
and the bus were the test suite's stand-ins (moto S3, and a bus with no broker). Times show order and overlap on one machine.
-->

---

# One commit leaves three records

<table class="plain">
<tr><td></td><td><strong>the version</strong></td><td><strong>its provenance</strong></td><td><strong>its event</strong></td></tr>
<tr><td>lies in</td><td>the object store: a manifest and its transaction</td><td>Postgres: four tables, <code>sjobod.provenance*</code></td><td>Postgres until sent, then the stream <code>LINEAGE</code></td></tr>
<tr><td>answers</td><td>what are the rows?</td><td>what was this made from, and what was made from it?</td><td>what has happened since I last asked?</td></tr>
<tr><td>read at</td><td><code>describe</code>, then the store</td><td><code>/upstream</code>, <code>/downstream</code>, <code>/provenance</code></td><td><code>/management/v1/commit-events</code></td></tr>
<tr><td>kept for</td><td>the table's retention</td><td>good: the catalog has no <code>DELETE</code> on it</td><td>7 days</td></tr>
<tr><td>if missing</td><td>there was no commit</td><td colspan="2">the reconciler writes both, for versions up to 24 hours old</td></tr>
</table>

**The version is the truth and the other two follow from it.** Each version carries its run, its inputs and its author in its own transaction, so a missing row and event can be made again from it, and say the same thing.

They are two records and not one because they are asked different questions: a walk needs an index on both ends of a link, and a follower needs an order.

<p class="src">docs/LINEAGE.md · docs/COMMIT-EVENTS.md · ADR 0231, ADR 0233</p>

<!--
"For long" in the subtitle has numbers. Provenance and the owed event are written in one transaction, so they never disagree with each other. They can
lag the commit: by milliseconds when all is well, by about 10 to 20 minutes when the catalog died in between.

There is one kind of version that is never announced: one that no door judged and for which the catalog recorded no author. It is counted, and it
pages the operator (deck 5).

Sources: `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/services/provenance.py`
-->

---

# Declare, commit, record

![w:1120](assets/07-order.svg)

**The inputs are written down twice, on both sides of the commit.** The first time says "may have been read". Only an erasure trusts it. The second says "was read", and is what the lineage doors answer from.

<p class="src">traced: one insert of segments naming recordings@2 · services/provenance.py · declare, record</p>

<!--
The numbers in the trace, in milliseconds after the request arrived: declared by 84, the manifest written at 97, the event and the provenance committed at 155,
published at 156, marked sent at 157, answered at 159.

Why declare first? If the catalog dies right after the commit, the data has flowed and no link says so. For a page about lineage that is a
short gap. For an erasure, "find everything made from this table", it would be a leak. So the erasure walk reads the declarations too.

A declaration whose commit then failed is never deleted. The catalog cannot always tell a commit that failed from one that landed with its answer lost.

If the database does not take the declaration, the commit is not made: 503.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# Four tables

<div class="cols">
<div class="dense">

<pre><code>CREATE TABLE sjobod.provenance (          -- a commit
  table_uuid uuid, ref text,
  incarnation text, version bigint,<i>1</i>
  operation text NOT NULL, author text,
  run_id uuid, job_namespace text, job text,
  committed_at timestamptz NOT NULL,
  event_id text, inputs jsonb NOT NULL,<i>2</i>
  recorded_at timestamptz DEFAULT now(),
  PRIMARY KEY (table_uuid, ref, incarnation, version),
  CHECK (jsonb_array_length(inputs) &lt;= 64), …);
GRANT SELECT, INSERT … TO sjobod_catalog;<i>3</i>

CREATE TABLE sjobod.provenance_links (    -- a pair
  out_table uuid, in_table uuid,
  first_declared_at timestamptz NOT NULL,
  last_ref text, last_incarnation text,
  last_version bigint, last_committed_at timestamptz,
  PRIMARY KEY (out_table, in_table), …);
CREATE INDEX provenance_links_by_input
  ON sjobod.provenance_links (in_table, out_table);<i>4</i>
GRANT SELECT, INSERT, UPDATE … TO sjobod_catalog;</code></pre>

</div>
<div class="dense">

<pre><code>CREATE TABLE sjobod.provenance_declared ( -- may be read
  out_table uuid, in_table uuid,
  declared_at timestamptz DEFAULT now(),
  PRIMARY KEY (out_table, in_table));
GRANT SELECT, INSERT … TO sjobod_catalog;

CREATE TABLE sjobod.provenance_tables (   -- a name
  table_uuid uuid PRIMARY KEY,
  location text, name text NOT NULL,<i>5</i>
  seen_at timestamptz DEFAULT now());
GRANT SELECT, INSERT, UPDATE … TO sjobod_catalog;</code></pre>

<ol class="marks">
<li>A branch that is deleted and made again counts from the start. The incarnation tells the two apart.</li>
<li>The inputs with their versions, as they were.</li>
<li>No update, no delete: the catalog's own role cannot rewrite a commit's record.</li>
<li>The primary key serves upstream, this index downstream.</li>
<li>Kept after the table is gone, so old lineage still has names.</li>
</ol>

</div>
</div>

**Links join tables, not versions.** A pipeline that has run 10,000 times leaves 10,000 commits and one link.

<p class="src">migrations/versions/r0008_provenance.py, r0009_provenance_declared_by_input.py, written here as SQL</p>

<!--
Everything is keyed by the table's uuid. A rename changes no row but the name.

The migrations are Alembic's Python calls. Checks and the NOT NULL of the key columns are left out here, and so are two later indexes: 0010 finds the commits of a table by time, and
0049 the tables an author committed to.

The detail of which version was read is not lost: it is in the commit's inputs, and /provenance answers it per version. What the link table gives up is a walk along versions.

A shallow clone is a link too, with no last commit: its rows live in the source's files (deck 3).

Sources: `services/catalog/src/catalog/migrations/versions/r0008_provenance.py`, `services/catalog/src/catalog/migrations/versions/r0009_provenance_declared_by_input.py`, `services/catalog/src/catalog/migrations/versions/r0010_provenance_recorded_by_table.py`
-->

---

# The same, with rows in

<p class="filename">sjobod.provenance: the commits of segments (d3ce…) and words (6824…), five of ten rows</p>

```text
table_uuid  version  operation      author     run_id     job               inputs
d3ce9a41…         2  merge_insert   dex~alice  01105aca…  split-recordings  [{"uuid": "c46a0aa1…", "version": 1}]
d3ce9a41…         3  merge_insert   dex~alice  4c6c333d…  split-recordings  [{"uuid": "c46a0aa1…", "version": 2}]
d3ce9a41…         6  restore_table  dex~alice                               []
d3ce9a41…         7  insert         dex~alice  3a185451…  split-recordings  [{"uuid": "c46a0aa1…", "version": 2}]
68246565…         1  create_table   dex~alice  56bc0e26…  count-words       [{"uuid": "d3ce9a41…", "version": 7}]
```

<p class="filename">sjobod.provenance_links: all of it</p>

```text
out_table  in_table   first_declared_at  last_version  last_committed_at
d3ce9a41…  c46a0aa1…  11:07:48.969451               7  11:08:02.328021
68246565…  d3ce9a41…  11:08:02.542948               1  11:08:02.560700
```

**Six commits of `segments` read `recordings`, and one row says so.** The link keeps the first time it was declared and the newest commit that confirmed it. That is enough to draw the edge and to open the run behind it.

Version 6 is a restore: it names no run and no inputs, though its rows came from earlier commits that did.

<p class="src">captured: SELECT * FROM sjobod.provenance, sjobod.provenance_links · uuids and times shortened</p>

<!--
The link is updated only by a newer commit (WHERE last_committed_at < EXCLUDED.last_committed_at), so a late re-announcement of an old commit does not turn it back.

Links are upserted in the order of the input's uuid. Two commits that name the same inputs therefore take the row locks in one order and cannot deadlock.

After the restore, /provenance without a version answers for the restore and shows no inputs, until the next write. /upstream still shows recordings, since links are never removed.

A link that is no longer true stays too: a table that was once filled from A and now only from B still shows A.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# When the catalog dies in between

![w:1120](assets/07-lost.svg)

<div class="cols">
<div>

<p class="filename">captured after the crash: the pair words ← notes</p>

```text
declared   11:08:03.562930
link       none
/upstream  segments, recordings
feed       ends at 12
```

</div>
<div>

<p class="filename">captured after one run of the reconciler, shortened</p>

```text
{"tables": 4, "reannounced": 1}
link       first_declared 11:08:03.562930, version 2
/upstream  notes, segments, recordings
feed       ends at 13
```

</div>
</div>

**For ten to twenty minutes the lineage page is wrong and an erasure is right.** The link then takes over the declaration's time: from 03.562, before the commit, and not from when it was found.

<p class="src">services/provenance.py · _LINK, derived_to_the_last · api/commit_reconcile.py · tick</p>

<!--
The crash was made by leaving out the transaction that records the commit. The process itself was not killed.

The numbers on the axis are the defaults: catalog.commitReconcile looks every 10 minutes at commits older than 10 minutes. The captured run had the grace set to 0.

The link's time matters to an erasure too. It asks when a table first took data from another, and must not get a later answer than the truth.

The new row carries the original author, run and time, read from the version's transaction and from the catalog's record of who was let through (deck 5).

An erasure's walk differs in two ways from the page's: it follows declarations and links alike, and it has no limit (deck 9).

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/api/commit_reconcile.py`, `chart/values.yaml`
-->

---

# The walk, one level at a time

<div class="cols wide-left">
<div>

<pre><code>_UPSTREAM_STEP = text(
    "SELECT DISTINCT in_table AS tbl FROM sjobod.provenance_links "
    "WHERE out_table = ANY(CAST(:frontier AS uuid[])) "
    "AND NOT in_table = ANY(CAST(:met AS uuid[])) "<i>1</i>
    "ORDER BY tbl LIMIT :limit")

async def walk(session, start, *, direction, depth):
    met, frontier, tables = {start}, [start], []
    level = 0
    while frontier and level < depth:<i>2</i>
        room = MAX_TABLES - len(tables)
        found = await _step(session, direction, frontier=frontier,
                            met=met, limit=room + 1)<i>3</i>
        if len(found) > room:
            tables += [… for table in found[:room]]
            return Walk(tables=tables, beyond=True)
        level += 1
        tables += [WalkedTable(uuid=table, depth=level) for table in found]
        met.update(found)
        frontier = found
    beyond = …<i>4</i>
    return Walk(tables=tables, beyond=beyond)</code></pre>

</div>
<div>

<ol class="marks">
<li>A table already met is not walked again. Two tables written from each other end the walk instead of looping it.</li>
<li><code>depth</code> is 20 at most.</li>
<li>500 tables at most, asked for with one to spare: the 501st row says that more exist without counting them.</li>
<li>One more step with a limit of 1: does anything lie past the last level?</li>
</ol>

<p class="filename">traced, words upstream</p>

```text
frontier       met    limit  found
words            1      501  segments
segments         2      500  recordings
recordings       3      499  nothing
```

</div>
</div>

**One statement a level.** The three above took about a millisecond each.

<p class="src">services/catalog/src/catalog/services/provenance.py · walk, MAX_TABLES</p>

<!--
The number of statements is the number of levels, not the number of tables.

All steps run in one read transaction. It is not a snapshot of one moment: at READ COMMITTED each statement sees what is committed when it starts. A link that arrives during the walk may or may not be seen.

ADR 0231 turned down Apache AGE, the graph extension of Postgres. Its MERGE makes duplicate nodes under concurrent writers, and its path matching lists every path, where lineage has one per run between the same two tables.

ADR 0231 describes the walk as a recursive query. The code is a loop of plain ones, which makes the two limits easy to keep.

Sources: `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# What it costs

![w:1060](assets/07-walk-cost.svg)

<div class="cols">
<div>

<p class="filename">EXPLAIN ANALYZE of one step, a frontier of 100 tables</p>

```text
Limit  (… rows=402.00 loops=1)
  Buffers: shared hit=294
  …
  ->  Bitmap Index Scan on
      provenance_links_by_input
      (… rows=501.00 loops=1)
Execution Time: 0.657 ms
```

</div>
<div>

**The graph is cheap and the permissions are not.** In the largest case the walk's SQL took about 5 ms. About 210 ms went to OpenFGA, in ten batches of 50 checks: may this caller see this table?

</div>
</div>

The limit of 500 bounds those checks. That is why the last two bars are alike: a table with 2,000 derived tables costs what one with 499 does, and answers `complete: false`.

<p class="src">measured: GET …/downstream, median of 7, with 200,000 other links in the table</p>

<!--
The links were made up for the measurement, five tables written from each table. All the derived tables were ones the caller could not see, which costs the same: each is asked about.

What is left after the SQL and the checks is resolving the table's name, building the answer, and Python.

The checks are asked with HIGHER_CONSISTENCY, so they are not answered from OpenFGA's cache.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# The same question from Alice and from Bob

![w:1080](assets/07-two-readers.svg)

<div class="cols">
<div>

<p class="filename">GET …/table/research$gold$words/upstream, as Bob</p>

```json
{"tables": [{"name": "research$bronze$recordings",
             "depth": null, "via_hidden": true, …}],
 "links": [], "complete": false, …}
```

</div>
<div>

**Bob learns that `words` comes from `recordings`,** which they may read, and that something was left out. `depth` is null, because "2" would tell them how many tables lie hidden between.

</div>
</div>

```python
# _in_sight: the depth of each table, counted along links between visible tables only
for link in links:
    here, there = (link.out_table, link.in_table) if direction is Direction.UPSTREAM else …
    if there not in hidden:
        onward[here].append(there)
```

Asked about `segments` itself, the door answers Bob `404 table 'research$silver$segments' not found`.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/table_lineage.py · _hidden, _in_sight · captured</p>

<!--
Alice's answer holds both tables, at depth 1 and 2, both links with the commit and run behind each, and complete: true.

The walk itself runs over everything and hides afterwards. Hiding first would cut the graph at the hidden table, and Bob would not learn of recordings, whose use concerns them: they may own it.

A table with a visible path that is longer than the depth asked for is left out completely, since showing it would reveal that a shorter path runs through hidden tables.

/provenance does the same with inputs. As Bob, words version 1 answers "inputs": [], "complete": false.

complete: false has two causes, a hidden table and the limits, and the answer does not say which.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# The envelope

<div class="cols wide-left">
<div>

<pre><code>{"specversion": "1.0",<i>1</i>
 "datacontenttype": "application/json",
 "id": "f31587dd-0f17-8053-975a-32899b9e019b@COMPLETE",<i>2</i>
 "source": "urn:sjobod:catalog",
 "type": "sjobod.lineage.run.complete.v1",<i>3</i>
 "subject": "table:68246565-50d3-4f3d-944b-7068726fafcf",<i>4</i>
 "time": "2026-12-27T11:08:08.577039Z",
 "dataschema": "https://openlineage.io/spec/2-0-2/
                OpenLineage.json#/$defs/RunEvent",
 "traceparent": "00-24e6868db75d36a8c0a7c6c72047d20c-…",<i>5</i>
 "data": { an OpenLineage event, on the next slide }}</code></pre>

<p class="filename">other events in the capture</p>

```text
seq  type                            operation      version
  1  sjobod.lineage.dataset.v1       declare_table
  4  sjobod.lineage.run.complete.v1  merge_insert         2
  9  sjobod.lineage.run.complete.v1  restore_table        6
 17  sjobod.lineage.dataset.v1       rename_table
```

</div>
<div>

<ol class="marks">
<li>CloudEvents 1.0, a common envelope for events. The whole of it is the message's body ("structured mode").</li>
<li>Derived from the commit's own transaction. The same commit announced again has the same id.</li>
<li>The kind and its version. A change of the definition alone, such as a rename, is <code>sjobod.lineage.dataset.v1</code>.</li>
<li>The table by uuid, the object that rights are asked about.</li>
<li>The request that made the commit, to find it in the traces.</li>
</ol>

</div>
</div>

**Two standards, one inside the other.** CloudEvents says what a message is; OpenLineage says what a run read and wrote. A tool that knows OpenLineage takes `data` as it is, and needs nothing of Sjöbod's.

<p class="src">captured: a commit of words, version 3 · 4.4 KB in all · packages/lakehouse/src/lakehouse/events/cloud_events.py</p>

<!--
A derived id is what makes repeats harmless. The door, the relay and the reconciler may each send the event. All three send the same id.

The id of an event with no run is a version 5 UUID of its producer, dataset, operation and time, so it can be derived by anyone who reads the event.

There are two rare cases in which one commit gets two ids: an upgrade that changes how ids are derived, and a transaction the store would not give back. docs/COMMIT-EVENTS.md lists both.

Sources: `packages/lakehouse/src/lakehouse/events/cloud_events.py`, `packages/lakehouse/src/lakehouse/events/lineage_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# The run inside it

<div class="cols wide-left">
<div class="dense">

<pre><code>{"eventType": "COMPLETE", "eventTime": "2026-12-27T11:08:08.577039+00:00",
 "run": {"runId": "f31587dd-0f17-8053-975a-32899b9e019b",<i>1</i>
  "facets": {
   "sjobod_lance": {"operation": "insert", "version": 3,
                    "project": "research"},
   "parent": {"run": {"runId": "78987e5d-18ae-4597-9df7-81d1c88761f3"},
              "job": {"namespace": "audio-pipeline",
                      "name": "count-words"}},<i>2</i>
   "sjobod_author": {"sub": "dex~alice", …},<i>3</i>
   "sjobod_signature": {…}, "processing_engine": {…}}},
 "job": {"namespace": "lance-catalog", "name": "insert.research$gold$words"},
 "inputs": [{"name": "research$silver$segments",
   "facets": {"version": {"datasetVersion": "3"},
    "sjobod_lance": {"tableUuid": "d3ce9a41-fce4-4f4f-8b0c-…"}}}],<i>4</i>
 "outputs": [{"name": "research$gold$words",
   "facets": {"version": {"datasetVersion": "3"},
    "schema": {"fields": [{"name": "word", "type": "string"}]},
    "sjobod_lance": {"tableUuid": "68246565-50d3-4f3d-944b-…"},
    "dataSource": {…}, "symlinks": {…}, "catalog": {…}}}]}</code></pre>

</div>
<div>

<ol class="marks">
<li>The commit is a run of its own, done by the catalog.</li>
<li>The pipeline's run, as the client named it, is its parent. A lineage tool files the one under the other.</li>
<li>From the token, never from the request.</li>
<li>Every table has a name to read and a uuid to rely on.</li>
</ol>

A **facet** is OpenLineage's word for a named part that anyone may add. Those that start with `sjobod_` are Sjöbod's; the rest are in the standard.

</div>
</div>

**The event tells that rows were written, and holds none of them.** It does show the table's column names and its location in the bucket, which is why it is served only to someone who may see the table.

<p class="src">captured, shortened: _producer and _schemaURL of each facet left out · docs/COMMIT-EVENTS.md § A write that committed rows</p>

<!--
Two runs, because two things ran. The scheduler's run read, computed and wrote perhaps three tables. Each of those writes is one commit, and each is one run of the catalog's.

The version appears twice, as a number for Sjöbod's readers and as the text the standard asks for.

symlinks carries the table's location as a second name. Marquez joins a renamed table's names through it, though not in every case; docs/COMMIT-EVENTS.md says where it does not.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/core/lineage_emit.py`, `packages/lakehouse/src/lakehouse/events/openlineage.py`
-->

---

# What is signed

<div class="cols wide-left">
<div>

<pre><code>def attach_signature(payload, *, key, identity, on_behalf_of=None):
    facet = _signature_facet(key, identity, on_behalf_of)<i>1</i>
    holder = _holder_key(payload)          # "run" or "dataset"
    …
    signed = {**payload, holder: {**section, "facets": {
        **(section.get("facets") or {}), SIGNATURE_FACET: facet}}}
    return _signed_copy(signed, facet, key)

def _signed_copy(signed, facet, key):
    # The right side runs first, so the bytes signed do not
    # hold the value.
    facet["signature"] = base64.urlsafe_b64encode(
        key.sign(_CANONS[_SIGNING_CANON](signed))<i>2</i>
    ).decode("ascii").rstrip("=")
    return copy.deepcopy(signed)</code></pre>

<p class="filename">RFC 8785, run on a small example</p>

```text
{'version': 3.0, 'operation': 'insert', 'b': 1e21, 'å': 'å', 'A': None}
{"A":null,"b":1e+21,"operation":"insert","version":3,"å":"å"}
```

</div>
<div>

<p class="filename">the facet, captured</p>

```json
{"alg": "Ed25519",
 "canon": 2,
 "kid": "78793944335c86ac",
 "identity": "kubernetes~system:
   serviceaccount:sjobod:
   sjobod-sa-catalog",
 "onBehalfOf": "dex~alice",
 "signature": "CdyaZXaEay4T…RLlkQDw"}
```

<ol class="marks">
<li>Who signs, with which key, for whom: all of this is under the signature too.</li>
<li>Everything in <code>data</code> except the signature's own value.</li>
</ol>

</div>
</div>

**The bytes on the wire are not what is signed.** JSON may be written again on the way, in another order. RFC 8785 (JCS) gives it one spelling, which signer and reader each rebuild.

<p class="src">packages/lakehouse/src/lakehouse/events/signing.py · attach_signature, _signed_copy, canon_2</p>

<!--
Ed25519 is a signature scheme with small keys: 32 bytes public, 64 bytes of signature. Each signing service has a key pair of its own, the catalog and maintenance.

The envelope around data is not signed. Its id, type, subject and time all repeat what data holds. Rely on data.

canon is a number so that the form can change and a reader need not guess. Form 2 is the only one accepted.

An integer beyond 2^53-1 is refused at signing, since JSON readers in other languages would round it and rebuild other bytes.

kid is the first 16 hex characters of the SHA-256 of the public key. It picks the key to try.

Sources: `packages/lakehouse/src/lakehouse/events/signing.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Check one yourself

<div class="cols wide-left">
<div>

<pre><code>def verify(event, identity, nkey):
    raw = base64.b32decode(
        nkey + "=" * (-len(nkey) % 8))[1:33]<i>1</i>
    unsigned = copy.deepcopy(event)
    facet = unsigned["run"]["facets"]["sjobod_signature"]
    signature = facet.pop("signature")<i>2</i>
    assert facet["identity"] == identity<i>3</i>
    assert facet["alg"] == "Ed25519" and facet["canon"] == 2
    assert facet["kid"] == hashlib.sha256(raw).hexdigest()[:16]
    data = base64.urlsafe_b64decode(signature + "==")
    Ed25519PublicKey.from_public_bytes(raw).verify(
        data, rfc8785.dumps(unsigned))<i>4</i></code></pre>

<p class="filename">run on the captured event, and on a copy that says dex~mallory wrote it</p>

```text
verify(event, CATALOG, "UAWIKYB5QPYFKYN3CKUWSBTPVPRZILPX…")   None
verify(forged, CATALOG, "UAWIKYB5QPYFKYN3CKUWSBTPVPRZILPX…")  InvalidSignature
```

</div>
<div>

<ol class="marks">
<li>The public key's text form, an NKEY: a type byte, 32 bytes of key, a checksum.</li>
<li>Take out exactly one member. The rest of the facet stays.</li>
<li>The identity <strong>you</strong> expect. An event that chose its own signer would prove nothing.</li>
<li>Rebuild 3,692 bytes and check them: 0.27 ms.</li>
</ol>

</div>
</div>

**A reader of the feed need not do this:** the catalog checks each event before it serves it. It is for whoever stores events and wants to prove later that nobody changed one, with two libraries and none of Sjöbod's code.

A complete check has one more step: the signer must be the author, or be listed as one that may sign for others and name that author in `onBehalfOf`.

<p class="src">not repository code: written for this deck after docs/COMMIT-EVENTS.md § Verifying a signature</p>

<!--
The libraries are rfc8785 and cryptography. JCS libraries exist for JavaScript, Go, Java and Rust as well.

The key comes from the secret store, not from the event and not from an HTTP door: field keys of the secret signing-public-<ServiceAccount name>. The product chart gives no client a role to read it.
A release that wants to verify brings its own.

The catalog's own check goes in this order: is there a signature and is it well formed, the algorithm and form, the signer against SJOBOD_EVENT_SIGNERS, the author, the
spelling, the key, the bytes. The key is read only after the signer is known to be one, because the identity comes from the event and becomes part of a path in the secret store.

Also left out here: the catalog refuses a signature written in a second spelling of base64. The last character has spare bits, so one signature could be written several ways, and
a check for repeats that compares bytes would take the copy for a new event.

Sources: `docs/COMMIT-EVENTS.md`, `packages/lakehouse/src/lakehouse/events/signing.py`
-->

---

# Changing the signing key

![w:1120](assets/07-rotation.svg)

<div class="cols">
<div>

<p class="filename">the secret store holds two secrets for each signer</p>

```text
signing-public-sjobod-sa-catalog
  keys = UNEW…,UOLD…     current first, one previous
signing-key-sjobod-sa-catalog
  seed = SU…             read by the signer alone
```

</div>
<div>

**The list first, then the seed.** A signer signs only with a key that its own published list holds, so nobody receives an event they have no key for.

In the other order it finds its new key missing from the list, holds no key, and is not Ready until the list has caught up.

</div>
</div>

**At most once in seven days.** The stream keeps a week of events, and the list keeps one previous key. A second change within the week would leave events in the stream that no published key fits.

<p class="src">docs/OPERATORS.md § 6 · events/published_keys.py · KEY_TTL_SECONDS 60 · governed/signing_key.py · MAX_REFRESH_SECONDS 300</p>

<!--
The drawing shows the longest each step can take: 5 minutes for the signer to read its seed again, 60 seconds for a reader's copy of the list. A reader that meets the new key id before its copy has aged reads the list again at once, though at most every 30 seconds.

docs/OPERATORS.md has a procedure for the development secret store, where the seeding container writes both. For the platform's own store it says that no written procedure exists yet, only the rule.

If a key is lost with its list, events signed with it are refused from then on. They are passed over in the feed and counted.

A leaked signing key is a different case from rotation: the old key must then leave the list at once, and the week of events signed with it stops verifying.

Sources: `docs/OPERATORS.md`, `packages/lakehouse/src/lakehouse/events/published_keys.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `chart/templates/openbao-seed.yaml`
-->

---

# The stream

<div class="cols">
<div>

<p class="filename">what the chart's stream Job declares, laid out</p>

<pre><code>{"name": "LINEAGE",
 "subjects": ["lineage.events.&gt;"],
 "retention": "limits",<i>1</i>
 "max_age": 604800000000000,<i>2</i>
 "storage": "file", "discard": "old",
 "duplicate_window": 120000000000,<i>3</i>
 "deny_delete": true, "deny_purge": true,<i>4</i>
 "allow_direct": true, …}<i>5</i></code></pre>

<p class="filename">how an event is published</p>

```python
await stream.publish(topic, body, timeout=timeout, headers={
    Header.MSG_ID.value: message_id,
    "Content-Type": STRUCTURED_CONTENT_TYPE})
```

</div>
<div>

<ol class="marks">
<li>A message stays until it is old, whoever has read it. A queue would drop it at the first reader's receipt.</li>
<li>Seven days, <code>nats.streamMaxAgeSeconds</code>, in nanoseconds.</li>
<li>Two minutes. A second message with the same <code>Nats-Msg-Id</code> is not stored.</li>
<li>No single message can be deleted or purged through the bus's API.</li>
<li>A read by sequence number needs no consumer, so nothing on the bus has to remember a reader.</li>
</ol>

</div>
</div>

**The duplicate window is a help and no guarantee.** The relay tries again within about 10 seconds, inside it. The reconciler comes after 10 minutes, outside it. Then the stream holds the event twice, with one id.

A duplicate acknowledgement is not trusted either. The catalog reads the stored message back, and if another event sits under that id, it says so: `MessageIdTakenError`.

<p class="src">chart/templates/nats-stream-job.yaml · declare_stream · packages/lakehouse/src/lakehouse/events/bus.py · send</p>

<!--
NATS JetStream is the part of NATS that stores messages. A stream gives each message a sequence number, and that number is the feed's cursor.

The same Job declares the other streams: CATALOG_CONTROL, for control events; those of maintenance, MAINTENANCE_TASKS among them, a work queue (deck 8); one for the object store's own notices; and DLQ, for subscribers outside this release.

The bus itself is the platform's. Only the streams are declared here, by a Job at each install and upgrade. The declaration was read in the chart and not run against a broker for this deck.

Sources: `chart/templates/nats-stream-job.yaml`, `packages/lakehouse/src/lakehouse/events/bus.py`, `chart/values.yaml`
-->

---

# One page of the feed

![w:1120](assets/07-feed.svg)

**The follower keeps one number and the catalog keeps nothing about it.** Any replica can answer any page. A new follower needs no registration, and one that has stopped leaves nothing to clean up.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/commit_events.py · _page, _judged_page, _visible</p>

<!--
Bob's page from the capture: they asked from 0, the stream held 11 events, and 1, 2 and 5 were served. The cursor is 11.

The direct get is JetStream's $JS.API.DIRECT.GET: "the next messages on this subject from this sequence, so many at most".

A verdict on a signature is remembered per replica for about ten thousand messages (catalog.commitFeed.verdictsKept), so each event is parsed and checked once and not once per follower.

The rights are not remembered. They are asked again for every page, so a revoked grant works from the next page.

The obvious alternative is to give clients an account on the bus. ADR 0233 turned it down: the bus can allow a topic, not a table, so a subscriber would see every table's schema and location. The price of the feed is polling.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `packages/lakehouse/src/lakehouse/events/bus.py`, `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`
-->

---

# What happens to each message

![w:1120](assets/07-message.svg)

<div class="cols">
<div>

```python
for message in page.messages:
    judged = _judged(message, wanted=wanted, …)
    if judged == "again":
        break
    if isinstance(judged, _Read):
        joined = … _asked_with(asked, judged, …)
        if joined is None:
            break
        asked = joined
        reads.append(judged)
    cursor = message.sequence
```

</div>
<div>

**"I cannot check" is not "it is false".** When the secret store does not answer, passing over the event would lose an honest one. So the page ends before it, and the next one tries again.

The second `break` is a page whose events name more than 50 tables. The next page goes on from there. One event with 60 inputs is still served: the first always fits.

</div>
</div>

<p class="src">services/catalog/src/catalog/api/v1/endpoints/commit_events.py · _judged, _judged_page, _asked_with</p>

<!--
"Hidden" is decided last, for the whole page at once, in one batch of checks. It needs can_get_metadata on every table the event names: outputs, inputs, and the table of a change without a run.

An event that names a dataset with no table uuid, such as a source outside the lakehouse, is hidden from everyone but the event-feed account: there is no object to ask a right about.

That account holds event_reader on the estate. It is served every event that verifies, with no check per table, and is meant for a lineage tool or a notifier that serves everybody. It sees every table's schema and location.

A page that ends at a message it could not check returns the cursor it was asked with and no events, which looks just like "you are up to date". docs/COMMIT-EVENTS.md tells followers to poll again later in either case.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# The cursor's five cases

![w:1100](assets/07-cursor.svg)

<table class="plain tight">
<tr><td><strong>asked, limit 2</strong></td><td><strong>events</strong></td><td><strong>cursor</strong></td><td><strong>reset</strong></td><td><strong>meaning</strong></td></tr>
<tr><td><code>since=2</code>, before anything expired</td><td>3, 4</td><td>4</td><td>false</td><td>the next two</td></tr>
<tr><td><code>since=2</code>, when 1 to 4 have expired</td><td>5, 6</td><td>6</td><td><strong>true</strong></td><td>3 and 4 are gone, and you had not read them</td></tr>
<tr><td><code>since=0</code></td><td>5, 6</td><td>6</td><td>false</td><td>from the oldest that is left; 0 claims nothing</td></tr>
<tr><td>no <code>since</code></td><td>17</td><td>17</td><td>false</td><td>the newest: where to begin from now on</td></tr>
<tr><td><code>since=9999</code></td><td>none</td><td>17</td><td><strong>true</strong></td><td>past the end: the stream was made again</td></tr>
</table>

**`reset` is the difference between "nothing was missed" and "you cannot know".** The rule is one line:

```python
gap = after > reach.end or (after > 0 and first is not None and first > after + 1)
```

<p class="src">packages/lakehouse/src/lakehouse/events/bus.py · StreamPage.of, first_place · all five captured</p>

<!--
In the fourth row the page read 16 and 17 and served 17: event 16 is the forged one from the next slide.

What to do on reset: read the tables again and then follow the feed on (deck 2 has the code).

A sequence number belongs to the stream, not to the subject. In production LINEAGE carries only lineage events, so its numbers run without holes, except where a message has been removed.

A follower's own filter does not disturb the rule. The catalog looks at the stream's messages, not at those it serves, when it decides whether something is missing.

The test stand-in for the bus was told to drop the first four messages. No week went by.

Sources: `packages/lakehouse/src/lakehouse/events/bus.py`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# At least once: a repeat and a forgery

<div class="cols">
<div>

Put on the bus by hand: event 14 once more, then a copy of it that names another author.

<p class="filename">what the stream held</p>

```text
seq  id                    author        signature
 14  f31587dd…@COMPLETE    dex~alice     fits
 15  f31587dd…@COMPLETE    dex~alice     fits
 16  forged@COMPLETE       dex~mallory   does not
```

<p class="filename">GET …/commit-events?since=13, captured</p>

```text
events  14 f31587dd…@COMPLETE
        15 f31587dd…@COMPLETE
cursor  16
```

</div>
<div>

<p class="filename">a follower that acts once: an example</p>

<pre><code>for row in page["events"]:
    event = row["event"]
    with db.transaction():<i>1</i>
        first = db.execute(
            "INSERT INTO handled (event_id) VALUES (%s) "
            "ON CONFLICT DO NOTHING",
            (event["id"],)).rowcount
        if first:
            handle(db, event)<i>2</i>
save(page["cursor"])</code></pre>

<ol class="marks">
<li>The mark and the effect are kept or lost together.</li>
<li>Where the effect is a write to a table, the idempotency key and a merge key do this work (deck 2).</li>
</ol>

</div>
</div>

**The forged event is not in the answer, and nothing in the answer says so.** Only the cursor has moved past it. The repeat is served, because the catalog cannot know whether this follower has seen the first.

**Order:** follow a table by `sjobod_lance.version`, never by `seq`. An event that the relay or the reconciler sends late gets a later number than younger commits.

<p class="src">docs/COMMIT-EVENTS.md § Delivery · refused events are counted in catalog.commit_feed.events</p>

<!--
The code was run on a page with a repeat, and with a crash inside handle(). db is a psycopg 3 connection opened with autocommit=True, so that db.transaction() commits
by itself. handled is a table the follower makes: event_id text primary key.

Mark handled rows by id and keep them longer than the stream does, seven days.

After a restore of the estate, one version number may be announced twice, for two different commits. They have two ids, and the later one is the one that holds.

Exactly once is no property of any part here. It is made at the end, by a follower for which a repeat has no effect.

The forged event shows two protections in one: the changed author breaks the signature, and its author could not have been chosen by a client either, since the catalog takes it from the token.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`
-->

---

# Control events, and who is told

<div class="cols">
<div>

<p class="filename">captured on catalog.control.v1, data only, shortened</p>

<pre><code>{"event_id": "01a2b72f842d7664b7db53db1e711565",
 "occurred_at": "2026-12-27T11:07:54.285703Z",
 "action": "grant_added",<i>1</i>
 "object_type": "grant",
 "object_id": "table:c46a0aa1-1148-41f9-a515-…",
 "object_name": "research$bronze$recordings",
 "actor": "user:dex~alice",<i>2</i>
 "extra": {"relation": "reader",
           "subject": "user:dex~bob"},<i>3</i>
 "sjobod_signature": {…}}<i>4</i></code></pre>

</div>
<div>

<ol class="marks">
<li>A change of rules rather than of rows: grants, roles, namespaces, tags, drops, renames.</li>
<li>Who did it. Not whom to tell.</li>
<li>Whom it concerns: Bob.</li>
<li>At the top, since there is no run to carry it.</li>
</ol>

**A notifier** is a client's program that tells people. It reads the commit feed as `event_reader`, and asks the catalog about each person before it tells them:

`POST /management/v1/decisions/check`, relation `can_be_notified`

</div>
</div>

**Sjöbod sends no mail and runs no inbox.** It once had one, and ADR 0193 took it out. What is left is the promise that each event names whom it is about: the run's author, the project, the subject of a grant. An event that names nobody can reach nobody, and no notifier can repair that afterwards.

<p class="src">packages/lakehouse/src/lakehouse/events/control_events.py · docs/COMMIT-EVENTS.md § Telling people</p>

<!--
Control events travel on a stream of their own, CATALOG_CONTROL. The commit feed does not carry them. They are read at GET /management/v1/events, which takes can_observe_events on the estate, an administrator's right.

Four actions name a person in extra.subject: grant_added, grant_revoked, erasure_release_scheduled and principal_deleted. Most others name an object and nobody.

An address is one person's principal, such as dex~alice. A service account, a client that signed in as itself, a role and * are not addresses.

can_be_notified means a stake in the table itself. A right on something beneath it does not count.

Sources: `packages/lakehouse/src/lakehouse/events/control_events.py`, `docs/COMMIT-EVENTS.md`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# What was turned down, and what is missing

<div class="cols">
<div>

**Turned down** (ADR 0231, ADR 0233)

- **A lineage service of its own**, with an intake and a graph. Two records of one link can differ.
- **An OpenLineage backend inside Sjöbod.** It would take in claims from engines. The catalog records only what it committed.
- **Sending events to the client's lineage tool.** Sjöbod would hold a credential for it. A client reads the feed instead.
- **Clients on the bus.** The bus knows topics and not tables.

</div>
<div>

**Missing, and known**

- **No column lineage.** The catalog sees which tables a run read, not which columns made which.
- **A run's inputs are the client's word.** That they exist and may be read is checked. That they were read is not.
- **Links are never taken back.** A source that a table no longer uses still shows upstream.
- **Hidden is silent.** `complete: false` says that something is left out of a walk. The feed says nothing of the kind.
- **The feed shows volume.** Anyone signed in sees the cursor move, and so how much is written.

</div>
</div>

**Nobody watches a follower.** `CatalogCommitFeedUnreadable` fires when the feed cannot be read for 15 minutes; one that stopped asking raises nothing here.

<p class="src">docs/adr/0231-… § Considered options · docs/adr/0233-… · deploy/alerting/rules.yml</p>

<!--
A feed that cannot be read answers 503 with Retry-After, and followers lose nothing while the stream still holds it. The catalog keeps no list of followers, so it cannot miss one.

A client that wants the graph drawn, with jobs and columns, runs a tool such as Marquez and feeds it from the commit feed with an event_reader account.

A walk has two limits besides rights, 20 links and 500 tables. The erasure's walk has neither.

Provenance rows are kept for good, also after an erasure: they hold uuids, versions, the author's principal and names of tables and jobs, and no rows of any table (deck 9).

Other alerts that belong here: CatalogCommitsReannounced, when the reconciler had to announce something, and CatalogControlLaneRefusingEvents, when a control event did not verify.

Sources: `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`, `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`, `deploy/alerting/rules.yml`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
