---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 2 of 13" -->

# Bring your own pipeline

## An ordinary client: read, write, name the run, follow the feed

<!--
Assumes deck 1: the catalog is the service every table is reached through, and a table's bytes lie in the object store.

One small pipeline runs through the deck. Its code is split over the slides, and the pieces, put together in order, are the program that
was run. It turns research$bronze$recordings into research$silver$segments.

Requests, answers, rows and call traces were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real
OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker). Times show the order and the
overlap of calls on one machine. They are not production latencies.

Sjöbod runs no pipeline of its own. The scheduler, the compute and the model are the client's.
-->

---

# One pass, on the wire

![w:1160](assets/02-one-pass.svg)

<p class="src">traced: one new recording, one pass, four requests to the catalog</p>

<!--
The program has four steps: find work, read, write, save the place. Only the shaded request changes a table.

"Vended key" is a short-lived object store credential that the catalog gives out for one table (deck 4). The pipeline holds no store
key of its own. In the trace the reads of data/ carry that key, and the catalog's own reads carry the catalog's.

Left out of the drawing are the catalog's own steps for each request: resolving the name, asking OpenFGA, and for the write everything in
deck 5.

version/describe is pylance's own request: it asks the catalog where the manifest of version 2 lies.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`
-->

---

# Connect: the token is read again for every request

<div class="cols wide-left">
<div>

<pre><code>import json, math, os, time, uuid
from pathlib import Path
import httpx, lance, pyarrow as pa
import lance_namespace as ln
from lance.namespace import DynamicContextProvider, RestNamespace

def bearer():
    return "Bearer " + Path(os.environ["SJOBOD_TOKEN_FILE"]).read_text().strip()<i>1</i>

class FreshToken(DynamicContextProvider):
    def provide_context(self, info):
        return {"headers.Authorization": bearer()}<i>2</i>

def signed_in(request):
    request.headers["Authorization"] = bearer()
    return request

URL = os.environ["SJOBOD_CATALOG_URL"]
catalog = RestNamespace(uri=URL, context_provider=FreshToken())<i>3</i>
http = httpx.Client(base_url=URL, auth=signed_in, timeout=60)<i>4</i></code></pre>

</div>
<div>

<ol class="marks">
<li>A file, because a pod's token is replaced while the pod runs.</li>
<li>pylance asks before each request. Here the key is <code>headers.</code> with an s. Spelled <code>header.</code> it is dropped without an error.</li>
<li>The stock Lance client. Tables are opened and written through it.</li>
<li>Plain HTTP, for the doors that Lance has no method for: the feed and the lineage.</li>
</ol>

<p class="filename">captured, with an expired token in the file</p>

```text
UnauthenticatedError (code 16)
Invalid or expired token
```

</div>
</div>

**There is no Sjöbod library to install.** The catalog speaks the Lance Namespace REST spec, so the client is pylance.

<p class="src">pylance 15.0.0 · lance.namespace.RestNamespace, DynamicContextProvider</p>

<!--
A namespace connected with one fixed token keeps it. That is fine for a script and wrong for a job: the first commit after the token has
expired is answered 401, and the files already written are left behind.

Two spellings, both from pylance: a provider's key is "headers.<name>", and a request's own context, which the write uses two slides on, is
"header.<name>".

lancedb.connect_namespace does not pass a context provider on (lancedb 0.34). LanceNamespaceDBConnection(catalog), around the
namespace made here, does.

Sources: `docs/getting-started/python.md`, `docs/MAINTENANCE-JOBS.md`, `scripts/maintain_due_tables.py`
-->

---

# Find work: ask the feed what was committed

<div class="cols wide-left">
<div class="dense">

<pre><code>RECORDINGS = ["research", "bronze", "recordings"]
FEED = "/management/v1/commit-events"

def work_after(cursor):
    name = "$".join(RECORDINGS)
    answer = http.get(FEED, params={"since": cursor, "table": name})<i>1</i>
    page = answer.raise_for_status().json()
    if page["reset"]:
        return rebuild(), []<i>2</i>
    found = []
    for row in page["events"]:
        data = row["event"]["data"]
        facets = data.get("run", {}).get("facets", {})
        commit = facets.get("sjobod_lance", {})
        written = [output["name"] for output in data.get("outputs", [])]<i>3</i>
        if name in written and commit.get("version") and "ref" not in commit:<i>4</i>
            found.append((commit["version"], row["event"]["id"]))
    return page["cursor"], sorted(found)<i>5</i></code></pre>

</div>
<div class="dense">

<ol class="marks">
<li>This table's events, after the cursor.</li>
<li>Too far behind: see slide 15.</li>
<li>The filter also gives events that only <em>read</em> the table.</li>
<li>No version, no commit: a report, such as old versions removed. A <code>ref</code> is a branch, which numbers its versions apart.</li>
<li>In version order. The feed does not promise it.</li>
</ol>

<p class="filename">captured, shortened</p>

```json
{"events": [{"seq": 5, "event": {
   "id": "81a56baa-b113-86bf-…@COMPLETE",
   "data": {"outputs": [
      {"name": "research$bronze$recordings"}],
     "run": {"facets": {"sjobod_lance":
      {"operation": "insert",
       "version": 2}}}}}}],
 "cursor": 5, "reset": false}
```

</div>
</div>

**The cursor moves past events this client may not see.** It is saved even when `events` is empty.

<p class="src">GET /management/v1/commit-events · contract: docs/COMMIT-EVENTS.md</p>

<!--
The pipeline asks; nothing calls it. A pipeline that was off for a day asks from where it stopped and gets the day.

An event is served only to a caller who may see every table it names. If someone writes recordings from a table this pipeline may not see,
that commit is left out without a word, and this loop never handles it. Give the pipeline's identity sight of what its sources are made
from, or compare the table's version with the last one handled.

A poll costs the catalog one read of the stream and up to 50 tables' permission checks. Each replica serves two pages at once
(catalog.commitFeed.maxConcurrentPages); one more is answered 429 with Retry-After. Every few seconds is often enough.

Events mostly arrive in the order of the versions, but not always: an announcement that was delayed comes after a later one. The sort puts one page
in order. If the older version arrives in a later page, its rows would replace newer ones. A pipeline whose rows are updated often keeps
the last version it handled beside the cursor, and rebuilds when a lower one arrives.

The comparison is by name. If recordings is renamed, events published under the old name no longer match. The table's uuid, on each output as
sjobod_lance.tableUuid, does not change.

What the envelope and the signature hold is deck 7.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`, `chart/values.yaml`
-->

---

# Read: that version, and only the rows it changed

<div class="cols wide-left">
<div>

<pre><code>COLUMNS = ["id", "station", "seconds"]

def rows_of(version):
    table = lance.dataset(namespace_client=catalog,
        table_id=RECORDINGS, version=version)<i>1</i>
    return table.to_table(columns=COLUMNS,
        filter=f"_row_last_updated_at_version = {version}")<i>2</i></code></pre>

<p class="filename">what went over the wire (each line sent by pylance)</p>

<pre><code>POST …/recordings/describe           catalog   200<i>3</i>
POST …/recordings/version/describe   catalog   200
HEAD …/_versions/1844…1613.manifest  store     200
GET  …/_versions/1844…1613.manifest  store     200<i>4</i>
GET  …/data/1110…5e18.lance          store     200<i>5</i>
GET  …/data/0011…30c1.lance          store     200
GET  …/data/0011…30c1.lance          store     200</code></pre>

</div>
<div>

<ol class="marks">
<li>Never "latest": version 3 may land between the event and this line, and the inputs named later must be true.</li>
<li>Lance keeps this number for each row when the table has stable row ids, which <code>enable_stable_row_ids=True</code> asks for at create.</li>
<li>Answers with the location and a vended read key, good for 15 minutes.</li>
<li>Version 2: its file name is 2⁶⁴−1−2 (deck 3).</li>
<li>Bytes go from the store to the job. The catalog carries none of them.</li>
</ol>

</div>
</div>

**One recording was new, and one row came back:** `{"id": 3, "station": "pier", "seconds": 1.5}`. A commit that only compacted files gives no rows here, because compaction keeps each row's version.

<p class="src">traced: 2 catalog requests, 5 store requests · lance_docs/lance/format/table/row_id_lineage.md</p>

<!--
The alternative is to read the whole table each time and let the merge key sort it out. It is simpler, and right for a small table.

This filter finds inserted and updated rows. It cannot find deleted ones: they are not there. A pipeline that must follow deletes compares
the ids of the two versions, or rebuilds.

If two versions change the same row, each event gives the row as it was at that event's version. Handling versions in order leaves the
newest last.

A restore gives no rows either: it commits a new version with an old one's rows, and each row keeps the number it had. A source that is restored
calls for a rebuild. The event says so, with operation restore_table.

The version must still exist. Maintenance removes old versions under the table's retention policy (deck 8), so for a pipeline that lags longer
than the retention lance.dataset raises ValueError, and the loop on slide 7 rebuilds instead.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `chart/values.yaml`, `docs/getting-started/python.md`
-->

---

# Write: the run travels with the rows

<div class="cols wide-left">
<div class="dense">

<pre><code>SEGMENTS = ["research", "silver", "segments"]
JOB = uuid.uuid5(uuid.NAMESPACE_URL, "audio-pipeline/split-recordings")

def write(event_id, version, segments):
    run = str(uuid.uuid5(JOB, event_id))<i>1</i>
    request = ln.MergeInsertIntoTableRequest(
        id=SEGMENTS, on=["segment"],<i>2</i>
        when_matched_update_all=True, when_not_matched_insert_all=True,
        context={
            "header.Idempotency-Key": run,<i>3</i>
            "header.x-sjobod-run-id": run,<i>4</i>
            "header.x-sjobod-job-namespace": "audio-pipeline",
            "header.x-sjobod-job": "split-recordings",
            "header.x-sjobod-inputs": json.dumps(
                [{"table": RECORDINGS, "version": version}]),<i>5</i>
        })
    return catalog.merge_insert_into_table(request, arrow(segments))

def arrow(table):
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as stream:
        stream.write_table(table)
    return sink.getvalue().to_pybytes()</code></pre>

</div>
<div>

<ol class="marks">
<li>The same event always gives the same id: <code>4c6c333d-…</code> for the event on slide 4.</li>
<li>The merge key. A segment that exists is replaced, not added.</li>
<li>The idempotency key: the same request sent again does nothing new.</li>
<li>Must be a UUID. Id, namespace and job come together or not at all.</li>
<li>At most 64 inputs, each a table the caller may read.</li>
</ol>

<p class="filename">captured</p>

```json
{"num_inserted_rows": 1,
 "num_updated_rows": 0, "version": 3}
```

</div>
</div>

**The catalog stores these names in the commit itself.** Under a namespace that requires a run, the write is refused without them (deck 5).

<p class="src">POST /v1/table/research$silver$segments/merge_insert · 536 bytes in, 77 out</p>

<!--
The output table must exist: a merge into a table that does not is answered 404. It was made once, with the columns cut() gives (next slide),
and it names a run because research$silver requires one:

    columns = pa.schema([("segment", pa.string()), ("recording", pa.int64()), ("start_s", pa.float64())])
    lance.write_dataset(columns.empty_table(), namespace_client=catalog, table_id=SEGMENTS, mode="create",
        data_storage_version="2.2", enable_stable_row_ids=True,
        transaction_properties={"sjobod.run_id": str(uuid.uuid4()), "sjobod.job_namespace": "audio-pipeline",
            "sjobod.job": "make-segments", "sjobod.inputs": json.dumps([{"table": RECORDINGS, "version": 1}])})

The catalog checks that each input exists and that the caller may read it. It does not check that the job really read that version, and
cannot.

A stock commit names the same run in its transaction properties: sjobod.run_id, sjobod.job_namespace, sjobod.job, sjobod.inputs. pylance takes
them in write_dataset and in a Transaction. Its update, delete, merge_insert and add_columns have no parameter for them.

Sources: `services/catalog/src/catalog/core/run_context.py`, `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

# The loop: save the place last

<div class="cols">
<div class="dense">

<pre><code>CURSOR = Path(os.environ["CURSOR_FILE"])

def one_pass():
    cursor = (int(CURSOR.read_text())
              if CURSOR.exists() else rebuild())
    after, found = work_after(cursor)
    for version, event_id in found:
        try:
            rows = rows_of(version)
        except ValueError:<i>1</i>
            after = rebuild()
            break
        if rows.num_rows:
            write(event_id, version, cut(rows))
    save(after)<i>2</i>

def save(cursor):
    staged = CURSOR.with_suffix(".new")
    staged.write_text(str(cursor))
    staged.replace(CURSOR)<i>3</i></code></pre>

</div>
<div class="dense">

<pre><code>def cut(rows):  # the pipeline's own work: four-second pieces
    return pa.Table.from_pylist([
        {"segment": f"{row['id']}-{n}",
         "recording": row["id"], "start_s": 4.0 * n}
        for row in rows.to_pylist()
        for n in range(max(1, math.ceil(row["seconds"] / 4)))])

while True:
    try:
        one_pass()
    except (ln.LanceNamespaceError,
            httpx.HTTPError, OSError) as error:<i>4</i>
        print("pass failed, cursor kept:", error)
    time.sleep(5)</code></pre>

<ol class="marks">
<li>Maintenance has removed that version.</li>
<li>Last. Saved first, a crash would lose the work.</li>
<li>A rename, so a crash never leaves half a number.</li>
<li>One rule: the whole pass again, from the old cursor.</li>
</ol>

</div>
</div>

**Repeating is safe, so the error handling is small.** A refusal that will not go away (400, 403) keeps failing with the cursor standing still. "The cursor has not moved for an hour, and the feed has" is the alert to set.

<p class="src">rebuild() is on slide 15</p>

<!--
Saving the place last means work can be done twice. Saving it first means work can be lost. Doing it twice is the one that can be made harmless.

The cursor could live in the output table's own transaction instead: the catalog keeps the inputs of every write, and
GET …/provenance answers which version of recordings the last write used. The file is simpler, and a cursor is the stream's sequence, not a
version.

If a batch of found events is long, save after each event instead of after the page: save(row["seq"]), in the feed's own order.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# Kill the pipeline anywhere

![w:1130](assets/02-crash.svg)

**Two crash points out of four repeat work, and neither shows in the table.** After the crash at C, the next pass got the first answer again, `{"num_inserted_rows": 1, …, "version": 3}`, and the table stayed at version 3 with 6 rows.

A crash **inside** the write, before any answer, looks like C from here. If the first request still runs, the resend is refused `409`, code 14, and the pass after that asks again. If it landed, the resend gets its answer. If it never landed, the resend is the write.

<p class="src">C was run against the catalog; the drawing is not to scale</p>

<!--
A: nothing had happened. B: only reads had happened. Both are plain repeats.

C is the interesting one: the rows are in, and the pipeline does not know. The same event gives the same key, and the catalog answers what it
answered the first time.

D: the cursor is saved, and there is nothing left to lose.

For the crash inside the write, all three outcomes hang on the same key. If the catalog itself stopped half way, it looks for the key among the
table's versions before it tries again (deck 5 and deck 10).

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

# Two keys, because each covers what the other cannot

<table class="plain">
<tr><td><strong>the write of event 81a56baa, sent again</strong></td><td><strong>answer</strong></td><td><strong>table after</strong></td></tr>
<tr><td>The same bytes, within a day</td><td>200, the first answer: version 3, 1 row inserted</td><td>version 3, 6 rows</td></tr>
<tr><td>The same bytes, after the key's day has passed</td><td>200, a new commit: version 4, 1 row updated</td><td>version 4, 6 rows</td></tr>
<tr><td>Other rows under the same key</td><td>400 <code>idempotency key 4c6c333d-… was used for a different request</code></td><td>version 3, 6 rows</td></tr>
<tr><td>A plain append, with no key</td><td>200, a new commit</td><td>one more version, <strong>7 rows: a duplicate</strong></td></tr>
</table>

**The idempotency key makes the request happen once, for 24 hours. The merge key makes the rows right at any time.** Together with a cursor saved last, the effect is exactly once, though events and requests may repeat.

The third row matters for a model that does not give the same output twice. Such a job either stores its output before it writes, and resends those bytes, or leaves the key out and relies on the merge key alone.

<p class="src">all four captured · api/idempotency.py · LIFETIME, request_digest</p>

<!--
The digest covers the body, the query and the x-sjobod headers. That is why the run id is derived from the event too: a fresh uuid4 in
the resend would make it another request, and give the 400.

The key belongs to the caller. Two pipelines with different identities cannot collide.

For the second row the catalog's record of the key was deleted by hand, to stand in for a day passing. The rows were sent in this order: the same bytes,
other rows, the same bytes after the key was gone, the plain append, which made version 5.

The merge key replaces rows with the same segment name. If the new output has fewer segments than the old one, the extra old ones stay.
merge_insert can remove them in the same commit: when_not_matched_by_source_delete with a filter such as "recording = 3".

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/api/v1/endpoints/data.py`
-->

---

# Which failures to send again

<table class="plain tight">
<tr><td><strong>status</strong></td><td><strong>raised by pylance's client</strong></td><td><strong>what happened</strong></td><td><strong>do</strong></td></tr>
<tr><td>400</td><td><code>InvalidInputError</code></td><td>no run, a missing column, a used key</td><td>stop, fix the job</td></tr>
<tr><td>401</td><td><code>UnauthenticatedError</code></td><td>the token expired</td><td>again: the file is read anew</td></tr>
<tr><td>403, 404</td><td><code>PermissionDeniedError</code>, <code>TableNotFoundError</code></td><td>no right, or no table you may know of</td><td>stop, ask the owner</td></tr>
<tr><td>409, code 14</td><td><code>ConcurrentModificationError</code></td><td>another writer won, or the first request still runs</td><td>again, same key</td></tr>
<tr><td>409, code 19</td><td><code>InvalidTableStateError</code></td><td>the table is not in a state to take it</td><td>stop, read the text</td></tr>
<tr><td>413</td><td><code>InvalidInputError</code></td><td>the body is over 256 MiB</td><td>write the files directly</td></tr>
<tr><td>429</td><td><code>ThrottlingError</code></td><td>too many at once</td><td>again, after <code>error.retry_after</code></td></tr>
<tr><td>500, 502, 503, 504</td><td><code>InternalError</code>, or for 503 <code>ServiceUnavailableError</code></td><td>a part is away, or the outcome was not seen</td><td>again, <strong>with the key</strong></td></tr>
<tr><td>507</td><td><code>ServiceUnavailableError</code></td><td>the bucket is at its quota</td><td>stop, free space</td></tr>
</table>

**After a 5xx or a broken connection the write may have landed.** A resend with the key, or with a merge key, is safe. For a plain append with neither, read the table first.

<p class="src">packages/lakehouse/src/lakehouse/problems/ns_errors.py · status_for, CommitOutcomeUnknownError</p>

<!--
The error classes are lance_namespace.errors, and `code` is the number the Lance Namespace spec gives them. The class for each status was checked with
pylance 15.0.0 against a small local server that answered with the catalog's error bodies. pylance sent each request once: it does not retry
by itself.

A class does not always tell one status. 413 has the class of a bad request. 507 has the class of 503, and only its text says "storage quota is
reached". A 502 or 504 comes from the gateway, not the catalog, and pylance raises InternalError because the body is not the catalog's. No
connection at all is ServiceUnavailableError; one that breaks before the answer is InternalError.

retry_after is a timedelta. ServiceUnavailableError has none, so wait a few seconds.

A request that runs past catalog.requestDeadlineSeconds (300) is answered 503, "its outcome is unknown", and the write may still finish.

A 4xx releases the idempotency key, so a corrected request may use it. The exception is the 400 about the key itself.

A lost race seldom reaches the client: the catalog plans an append or a merge again on the new version by itself (deck 5).

Sources: `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `services/catalog/src/catalog/api/idempotency.py`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`, `packages/lakehouse/src/lakehouse/service_app/deadline.py`
-->

---

# The other way to write: files first, then one commit

![w:1130](assets/02-ten-million.svg)

![w:1130](assets/02-workers.svg)

<table class="plain tight">
<tr><td></td><td><strong>through the door</strong></td><td><strong>files first, with stock pylance</strong></td></tr>
<tr><td>who writes the files</td><td>the catalog</td><td>the client, with a vended key</td></tr>
<tr><td>largest write</td><td>256 MiB a request</td><td>no limit on size; many workers at once</td></tr>
<tr><td>the run, and a safe retry</td><td><code>x-sjobod-*</code> headers, <code>Idempotency-Key</code></td><td>transaction properties, the transaction's uuid</td></tr>
<tr><td>the client needs</td><td>HTTP to the catalog</td><td>HTTP to the catalog and to the store</td></tr>
</table>

<p class="src">measured: 10,000,000 rows of three numbers · bars: bytes through the catalog · times on one machine</p>

<!--
Both end in the same judgement and the same event. The catalog judges a direct write when the commit arrives, by reading the manifest the client
staged (deck 5).

Both numbers are bytes through the catalog for the same ten million rows: one insert request of 240,000,480 bytes, against the 11 requests of
four workers and one committer. On this one machine the door took 10.1 s and the direct way 2.5 s, writing included.

At 11.2 million such rows the body passes catalog.maxBodyBytes. A body of 270 MB was refused with 413 before a byte of it was read: "write
large payloads directly to object storage with vended credentials instead of through the catalog".

The pipeline of this deck uses the door, because its batches are small and a key makes the retry simple. The next two slides are the other way.

Sources: `chart/values.yaml`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`
-->

---

# Ten million rows from four workers, one version

<div class="cols">
<div>

<p class="filename">in each worker</p>

<pre><code>SAMPLES = ["research", "bronze", "samples"]

def stage(rows):
    mine = RestNamespace(uri=URL,
        context_provider=FreshToken())
    table = lance.dataset(
        namespace_client=mine, table_id=SAMPLES)<i>1</i>
    parts = lance.fragment.write_fragments(
        rows, table, mode="append")<i>2</i>
    return [json.dumps(p.to_json()) for p in parts]<i>3</i></code></pre>

<p class="filename">one of the 12 answers, shortened</p>

```json
{"files": [{"path": "110110000001….lance",
   "file_size_bytes": 18932543}],
 "physical_rows": 1048576}
```

</div>
<div>

<p class="filename">in the one that commits</p>

<pre><code>def planned(answers, run):
    table = lance.dataset(
        namespace_client=catalog, table_id=SAMPLES)
    files = [lance.FragmentMetadata.from_json(p)
             for answer in answers for p in answer]
    return lance.Transaction(
        read_version=table.version,
        operation=lance.LanceOperation.Append(files),
        uuid=run["sjobod.run_id"],<i>4</i>
        transaction_properties=run)<i>5</i></code></pre>

<ol class="marks">
<li>Every worker gets a key of its own.</li>
<li>Data files only. No version, so no reader sees them.</li>
<li>Names and sizes travel to the committer, not rows.</li>
<li>An id chosen here, to look for afterwards.</li>
<li>The run: the same four names as properties.</li>
</ol>

</div>
</div>

**A worker that dies has cost nothing but its files.** They are in no version, and maintenance removes them (deck 8).

<p class="src">measured with 4 workers × 2,500,000 rows → 12 fragments, version 2 · this exact code run with 3 × 10 rows</p>

<!--
A fragment is a horizontal slice of a table: one data file, or a few (deck 3). Lance puts at most 1,048,576 rows in one, so 2.5 million rows
become three.

read_version is the version the work was planned on. If someone else appended in between, Lance moves this append after theirs. If someone
overwrote the table, the commit is refused with CommitConflictError, because an append planned on the old contents makes no sense any more.

All workers write as the same identity. The commit's author is whoever commits.

Lance's guide calls this distributed write.

Sources: `lance_docs/lance/guide/distributed_write.md`, `docs/getting-started/python.md`
-->

---

# "The commit may or may not have been applied"

<div class="cols wide-left">
<div>

<pre><code>def commit_once(transaction, table_id):
    if version := landed(transaction, table_id):<i>1</i>
        return version
    table = lance.dataset(namespace_client=catalog, table_id=table_id)
    try:
        return lance.LanceDataset.commit(table, transaction,
            namespace_client=catalog, table_id=table_id,
            namespace_client_managed_versioning=True).version<i>2</i>
    except OSError:
        if version := landed(transaction, table_id):<i>3</i>
            return version
        raise

def landed(transaction, table_id):
    table = lance.dataset(namespace_client=catalog, table_id=table_id)
    for version in range(table.version, transaction.read_version, -1):
        made_by = table.read_transaction(version)
        if made_by and made_by.uuid == transaction.uuid:<i>4</i>
            return version</code></pre>

</div>
<div>

<ol class="marks">
<li>A committer that was restarted asks before it commits.</li>
<li>The commit goes to the catalog, which judges it. A vended key cannot make a version in the bucket.</li>
<li>Lance reports a lost answer and a refusal alike, as <code>OSError</code>.</li>
<li>The uuid stays in the version as long as the version is kept, so the table itself is the record.</li>
</ol>

<p class="filename">captured: a commit that was refused, for want of a run</p>

```text
OSError: Commit result for version 7 is
unknown: the commit may or may not have
been applied; check the table state …
```

</div>
</div>

**The refusal's own words are in Lance's log on stderr, not in the exception:** `WARN … Namespace error: … commit refused: a write under a namespace that requires a run …`

<p class="src">a stock commit takes no Idempotency-Key; the transaction's uuid does that work</p>

<!--
The logger is lance_table::io::commit::external_manifest. Keep the job's stderr. Otherwise a missing run and a broken network look the same.

Trying the refused commit once more over the door, with x-sjobod headers, gives the reason as a clean 400.

The code on this slide was run twice: once with the answer thrown away after the commit had landed, where commit_once found the version and returned it, and once
with a second call for the same transaction, which returned the same version and committed nothing.

The catalog also refuses an append of files that the table already holds, so the same transaction cannot add its rows twice even without this code.

CommitConflictError is an OSError as well.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `docs/getting-started/python.md`
-->

---

# A job longer than its credentials

![w:1130](assets/02-clocks.svg)

**The token says who asks the catalog; the vended key opens one table's objects in the store.** Neither needs more code, if the dataset is opened through the namespace.

<div class="cols">
<div>

```python
# renews its key
lance.dataset(namespace_client=catalog,
              table_id=SEGMENTS)
# works for 15 minutes
lance.dataset(answer.location,
    storage_options=answer.storage_options)
```

</div>
<div>

<p class="filename">captured with keys cut to 65 seconds: one read a second</p>

```text
 0.0 s  describe   first key
 5.1 s  describe   60 s left: a new one
10.2 s  describe   and again
```

pylance asks again when fewer than 60 seconds are left. None of the 12 reads failed.

</div>
</div>

<p class="src">vending.ttlSeconds 900 · auth.serviceAccountMaxTokenSeconds 3600 · describe answers expires_at_millis</p>

<!--
What breaks: copying storage_options out of a describe and passing them to lance.dataset or boto3. Nothing renews that copy, and
the store refuses it after 15 minutes. The same holds for a dataset opened with one fixed token: it cannot fetch a new key once the token has expired.

In the capture, keys of 65 seconds were replaced about every five, which is where the 60 seconds comes from.

A commit is sent with the token, so a job that works for three hours and commits once needs a good token at the end, not only at the start.

The token's lifetime in the drawing is the longest the catalog takes by default. The kubelet replaces a projected token when 80 percent of its
life has passed.

Revoking a grant does not take back a key already given. It stops at the next one, within 15 minutes.

Sources: `services/catalog/src/catalog/core/vending.py`, `chart/values.yaml`, `docs/architecture/catalog.md`
-->

---

# First start, or too far behind: rebuild

<div class="cols wide-left">
<div>

<pre><code>def rebuild():
    newest = http.get(FEED, params={"limit": 1})
    head = newest.raise_for_status().json()["cursor"]<i>1</i>
    table = lance.dataset(namespace_client=catalog, table_id=RECORDINGS)
    batches = table.to_batches(columns=COLUMNS, batch_size=100_000)
    for number, batch in enumerate(batches):
        rows = pa.Table.from_batches([batch])
        write(f"rebuild-{table.version}-{number}",<i>2</i>
              table.version, cut(rows))
    return head<i>3</i></code></pre>

<p class="filename">captured: the stream had dropped events 1 to 4</p>

```text
GET …/commit-events?since=2&limit=2
{"events": [{"seq": 5, …}, {"seq": 6, …}], "cursor": 6, "reset": true}
```

</div>
<div>

<ol class="marks">
<li>The feed's end, taken <strong>before</strong> the table is read. A commit in between is handled twice, which is harmless. The other order would lose it.</li>
<li>An id made of the version and the batch, so a rebuild that is killed and started again repeats its own keys.</li>
<li>From here the feed carries on.</li>
</ol>

</div>
</div>

**The feed keeps seven days; the table keeps its rows.** So the first start is a rebuild too: a table can be older than the feed, and `since=0` never says so.

A rebuild adds and replaces rows. Segments of a recording that has since been deleted stay, unless the merge is told to remove them.

<p class="src">nats.streamMaxAgeSeconds 604800 · reset, cursor: docs/COMMIT-EVENTS.md § The cursor rule</p>

<!--
reset is true when what followed the cursor is gone, or when the stream was made again and is shorter than the cursor. Skipping the flag is the
quiet failure: the page looks like any other, and two events are missing.

A cursor of 0 from an empty stream is not a place. This loop then asks since=0, which reads from the oldest message, and that is right here.

The batch size keeps each write far below the door's 256 MiB.

Sources: `docs/COMMIT-EVENTS.md`, `packages/lakehouse/src/lakehouse/events/bus.py`, `chart/values.yaml`
-->

---

# Look at what the catalog recorded

<div class="cols">
<div>

<p class="filename">GET …/table/research$silver$segments/provenance?version=3</p>

```json
{"table": "research$silver$segments",
 "version": 3,
 "operation": "merge_insert",
 "author": "dex~alice",
 "committed_at": "2026-12-27T11:15:31.778952Z",
 "run_id": "e2f2d40c-f59f-5e52-844e-7ffe090660bd",
 "job_namespace": "audio-pipeline",
 "job": "split-recordings",
 "inputs": [
   {"name": "research$bronze$recordings",
    "version": 2, …}],
 "complete": true, …}
```

</div>
<div>

A check worth having in the pipeline's own test:

```python
def came_from(table_id, version):
    name = "$".join(table_id)
    answer = http.get(
        f"/management/v1/table/{name}/provenance",
        params={"version": version})
    run = answer.raise_for_status().json()
    return {(i["name"], i["version"])
            for i in run["inputs"]}

assert came_from(SEGMENTS, 3) == {
    ("research$bronze$recordings", 2)}
```

Without `version`, the door answers for the last commit that changed rows or columns.

</div>
</div>

**The run id leads back to the event, and the event to the version that was read.** A wrong row in `segments` can be traced to one version of `recordings`, and to one run in the scheduler's own log if the job writes its run id there.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/table_lineage.py · get_version_provenance</p>

<!--
The answer is from a second run of the same program, so its run id is not the one on slide 6.

Two more doors walk further: /upstream answers everything a table was made from, and /downstream everything made from it (deck 7).

complete is false when an input was left out because the caller may not see it.

A commit without a run is recorded too, with its author and no inputs. The namespace's run rule is what makes a missing run an error.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`, `services/catalog/src/catalog/services/provenance.py`
-->

---

# In Kubernetes: no secret to mount

<div class="cols">
<div class="dense">

<p class="filename">deployment.yaml, shortened</p>

<pre><code>spec:
  replicas: 1 # one writer of the cursor
  template:
    spec:
      serviceAccountName: audio-pipeline<i>1</i>
      containers:
        - name: split-recordings
          image: registry.example.org/split:1.4.0
          env: # and CURSOR_FILE: /state/cursor
            - {name: SJOBOD_CATALOG_URL,
               value: "https://data.example.org/api/catalog"}
            - {name: SJOBOD_TOKEN_FILE,
               value: /var/run/sjobod/token}
          volumeMounts: […]
      volumes:
        - name: token
          projected:
            sources:
              - serviceAccountToken:
                  audience: sjobod-lakehouse<i>2</i>
                  expirationSeconds: 3600<i>3</i>
                  path: token</code></pre>

</div>
<div class="dense">

<p class="filename">grant.yaml, applied by git; one of two</p>

<pre><code>apiVersion: sjobod.dev/v1alpha1
kind: LakehouseGrant
metadata: {name: split-writes-silver}
spec:
  relation: writer
  principal: "kubernetes~system:serviceaccount:\
    audio:audio-pipeline"<i>4</i>
  target:
    namespace:
      warehouseRef: {name: research}
      path: [silver]</code></pre>

<ol class="marks">
<li>The pipeline's identity is its ServiceAccount.</li>
<li>Must be the catalog's own audience (<code>auth.oidc.audience</code>), or the answer is 401.</li>
<li>A token minted for longer than an hour is refused.</li>
<li>The other grant is <code>reader</code> on <code>bronze</code>.</li>
</ol>

</div>
</div>

**Nothing here is a password.** The cluster signs the token; the catalog checks it offline (deck 6).

<p class="src">operator/charts/sjobod-operator-crds/templates/sjobod.dev_lakehousegrants.yaml · chart/values.yaml</p>

<!--
This slide's YAML was checked against the resource definition and not applied to a cluster for this deck.

The Sjöbod operator turns the grant into a tuple in OpenFGA and revokes it when the resource is removed (deck 11). Without the operator, a namespace's
owner makes the same grant at POST /management/v1/namespace/{id}/access/grant.

Two replicas would do every piece of work twice, to the same effect. One is enough, and strategy type Recreate keeps an upgrade from running two on one volume.

A batch job that runs once an hour is a CronJob with the same volume and one_pass() instead of the loop.

The pod talks to the catalog's address and, for direct reads and writes, to the object store. Where the install closes the store with a
network policy, networkPolicy.objectStoreExtraFrom must admit this pod.

Sources: `operator/charts/sjobod-operator-crds/templates/sjobod.dev_lakehousegrants.yaml`, `deploy/tenants/e2e-suites.yaml`, `chart/values.yaml`
-->

---

# What the catalog does not do for a pipeline

<div class="cols">
<div>

- **It does not start anything.** Finding work is a poll. There is no trigger and no callback.
- **It cannot tell whether the run is true.** It checks that each named input exists and may be read, not that the job read it.
- **It hides events without saying so.** An event that names one table you may not see is left out.
- **It commits one table at a time.** A job that writes two tables can leave one done and one not.

</div>
<div>

- **The feed is seven days long**, and an idempotency key lives for one.
- **It has no test for quality.** A pipeline that vets its output marks the version with a Lance tag: `stable` → version 3. Readers open the tag. A tag moving is not on the feed.
- **pylance's own `update`, `delete`, `merge_insert` and `add_columns` cannot name a run.** Under the run rule, merge at the door.

</div>
</div>

**Why no trigger?** A lakehouse that starts jobs has to know what a job is: its image, its engine, its retries. Sjöbod had that, with a workflow engine inside, and ADR 0154 took it out. What is left is what a pipeline in any language can use: a table, a version number and a list of what changed.

<p class="src">docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md</p>

<!--
For two tables from one job: write them in a fixed order, give each its own key from the same event, and save the cursor after both. A crash between
them is repaired by the next pass. A reader in between sees one new and one old.

Under the run rule a stock client's delete is allowed, since it adds no data. Values are changed with the door's merge_insert.

The tag is written by the pipeline: catalog.create_table_tag, then update_table_tag for the next version. The version a tag names is kept when old
versions are removed.

The repository runs a pipeline like this one against a deployed estate as a test: tests/e2e-py/byo_scenario.py.

Sources: `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `tests/e2e-py/byo_scenario.py`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
