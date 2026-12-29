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
Assumes deck 1: every table is reached through the catalog, and its bytes lie in the object store.

One small pipeline runs through the deck. It reads research$bronze$recordings and writes research$silver$segments: each recording is cut
into pieces of four seconds. The scheduler, the compute and the model are the client's.

The code in the notes, with the setup and the class on the first code slide run first, is the whole program. It was run on 2026-12-29 with pylance 15.0.0,
the crash and the lost answer included. The ids on the slides, and what the notes counted, tried or saw, are from runs on 2026-12-27. All ran against the catalog on real Postgres 19 and a real OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker).
-->

---

# First, the job asks the feed what is new

![](assets/02-loop-1.svg)

<!--
The whole deck is this loop. We go round it once now, and then look at what can go wrong on each side of it.

The job asks, and nothing calls it. It sends the place where it stopped last time, 4, and the feed answers with event 5: recordings has a
version 2.

A pipeline that was off for a day asks from where it stopped, and gets the day.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# It reads the version that the event names

![](assets/02-loop-2.svg)

<!--
The event carries a version number, not the rows. The job opens that version with pylance. The catalog tells it where the files lie and lends it
a key for this one table, and then the bytes go straight from the store to the job.

In the trace this was two requests to the catalog, both sent by pylance itself, and five to the store.

Sources: `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `services/catalog/src/catalog/api/v1/endpoints/versions.py`
-->

---

# It writes the result, and names its run

![](assets/02-loop-3.svg)

<!--
This is the only one of the four calls that changes a table. The rows go to the catalog in one request, and the catalog makes version 3 of
segments.

With the rows go the name of the run and the input it read: recordings, version 2.

Sources: `services/catalog/src/catalog/api/v1/endpoints/data.py`, `services/catalog/src/catalog/core/run_context.py`
-->

---

# Last of all, it saves its place

![](assets/02-loop-4.svg)

<!--
Now, and not before, 4 becomes 5. Then the loop starts over.

The place is one number in a file of the job's own. The catalog does not keep it for you.

The program, with the functions that come later in the notes:

```python
def one_pass():
    cursor = int(CURSOR.read_text()) if CURSOR.exists() else rebuild()
    after, found = work_after(cursor)
    for version, event_id in found:
        try:
            rows = rows_of(version)
        except ValueError:  # maintenance has removed that version
            after = rebuild()
            break
        if rows.num_rows:
            write(event_id, version, cut(rows))
    save(after)


def save(cursor):
    staged = CURSOR.with_suffix(".new")
    staged.write_text(str(cursor))
    staged.replace(CURSOR)  # a rename, so a crash never leaves half a number


def cut(rows):  # the pipeline's own work
    pieces = [
        {"segment": f"{row['id']}-{n}", "recording": row["id"], "start_s": 4.0 * n}
        for row in rows.to_pylist()
        for n in range(max(1, math.ceil(row["seconds"] / 4)))
    ]
    return pa.Table.from_pylist(pieces)
```

Around it: call one_pass every few seconds, and when it raises, keep the place and try the whole pass again.

Sources: `docs/COMMIT-EVENTS.md`, `tests/e2e-py/byo_scenario.py`
-->

---

# The client is pylance, and it reads its token for every request

<pre><code>class TokenFromFile(DynamicContextProvider):
    def provide_context(self, info):
        <b>return {"headers.Authorization": bearer()}</b>

catalog = RestNamespace(uri=URL, context_provider=TokenFromFile())
</code></pre>

<!--
There is no Sjöbod library to install. The catalog speaks Lance Namespace, so pylance talks to it as published.

A token is short. The catalog decides how long a Kubernetes one may be: made to last more than an hour, it is refused with 401
(auth.serviceAccountMaxTokenSeconds, 3600). The kubelet writes a new one into the file while the pod runs, and pylance asks
this class before each request. A client connected with one fixed token keeps it until it is refused with 401.

One trap: here the key is "headers." with an s. In a request's own context it is "header." without one.

The rest of the setup. Plain HTTP serves the doors that Lance has no method for, the feed among them:

```python
import json, math, os, time, uuid
from pathlib import Path
import httpx, lance, pyarrow as pa
import lance_namespace as ln
from lance.namespace import DynamicContextProvider, RestNamespace

URL = os.environ["SJOBOD_CATALOG_URL"]
CURSOR = Path(os.environ["CURSOR_FILE"])


def bearer():
    return "Bearer " + Path(os.environ["SJOBOD_TOKEN_FILE"]).read_text().strip()


def signed_in(request):
    request.headers["Authorization"] = bearer()
    return request


http = httpx.Client(base_url=URL, auth=signed_in, timeout=60)
```

In a pod the file is a projected ServiceAccount token, so there is no secret to mount. Its audience must be the catalog's. Decks 6 and 11 have
the rest.

Sources: `docs/getting-started/python.md`, `chart/values.yaml`, `packages/lakehouse/src/lakehouse/governed/machine_identity.py`
-->

---

# The cursor moves past what the job may not see

![](assets/02-cursor.svg)

<!--
An event is served only to somebody who may see every table it names. The others are left out, and only the cursor shows that something was
there. So always save the cursor, also when the page is empty.

This has a sharp edge. If somebody writes recordings from a table this pipeline may not see, that commit never shows up, and the job never
handles it. Give the pipeline sight of what its sources are made from.

```python
RECORDINGS = ["research", "bronze", "recordings"]
FEED = "/management/v1/commit-events"


def work_after(cursor):
    name = "$".join(RECORDINGS)
    page = http.get(FEED, params={"since": cursor, "table": name}).raise_for_status().json()
    if page["reset"]:
        return rebuild(), []
    found = []
    for row in page["events"]:
        data = row["event"]["data"]
        commit = data.get("run", {}).get("facets", {}).get("sjobod_lance", {})
        written = [output["name"] for output in data.get("outputs", [])]
        if name in written and commit.get("version") and "ref" not in commit:
            found.append((commit["version"], row["event"]["id"]))
    return page["cursor"], sorted(found)
```

The filter also gives events that only read the table, hence the look at the outputs. A ref means a branch. The feed does not promise the order of
versions, so they are sorted.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Read the latest, and the named input may be untrue

![](assets/02-latest.svg)

<!--
The event said version 2. A moment later somebody commits version 3. A job that opens the table without a number gets version 3, and still writes
down that it read version 2.

Nothing fails. The catalog checks that the input exists and that the job may read it. It cannot know what was read. A year later somebody
traces a wrong row to a version that never held it.

So open the version by its number, or name the number of the dataset you opened: dataset.version.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `docs/getting-started/python.md`
-->

---

# Every row knows which version last changed it

![](assets/02-changed.svg)

<!--
So the job takes only what is new. Lance keeps this number for each row when the table has stable row ids, and the catalog refuses to create a
table without them.

```python
def rows_of(version):
    table = lance.dataset(namespace_client=catalog, table_id=RECORDINGS, version=version)
    return table.to_table(columns=["id", "seconds"], filter=f"_row_last_updated_at_version = {version}")
```

A commit that only compacted files gives no rows, since compaction keeps the number.

It finds inserted and updated rows. It cannot find deleted ones, because they are not there. A restore gives none either: the old rows come back
with the numbers they had. A pipeline that has to follow those compares ids, or rebuilds.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `docs/getting-started/python.md`
-->

---

# The write says which run it is, and what it read

<pre><code>context={
    "header.x-sjobod-run-id": run,
    "header.x-sjobod-job-namespace": "audio-pipeline",
    "header.x-sjobod-job": "split-recordings",
    <b>"header.x-sjobod-inputs": json.dumps(</b>
        <b>[{"table": RECORDINGS, "version": version}]),</b>
    "header.Idempotency-Key": run,
}
</code></pre>

<!--
pylance sends whatever stands in a request's context as HTTP headers. The four x-sjobod headers name the run. The last one makes the request safe to send twice,
and we come to it.

```python
SEGMENTS = ["research", "silver", "segments"]
JOB = uuid.uuid5(uuid.NAMESPACE_URL, "audio-pipeline/split-recordings")


def write(event_id, version, segments):
    run = str(uuid.uuid5(JOB, event_id))
    request = ln.MergeInsertIntoTableRequest(
        id=SEGMENTS,
        on=["segment"],
        when_matched_update_all=True,
        when_not_matched_insert_all=True,
        context={
            "header.x-sjobod-run-id": run,
            "header.x-sjobod-job-namespace": "audio-pipeline",
            "header.x-sjobod-job": "split-recordings",
            "header.x-sjobod-inputs": json.dumps([{"table": RECORDINGS, "version": version}]),
            "header.Idempotency-Key": run,
        },
    )
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, segments.schema) as stream:
        stream.write_table(segments)
    return catalog.merge_insert_into_table(request, sink.getvalue().to_pybytes())
```

The run id is a UUID, and there may be 64 inputs. The table has to exist: a merge does not make one.

pylance's own update, delete, merge_insert and add_columns cannot name a run, so a row change under a run goes through this door.

Sources: `services/catalog/src/catalog/core/run_context.py`, `services/catalog/src/catalog/api/v1/endpoints/data.py`, `docs/getting-started/python.md`
-->

---

# The same event always gives the same run id

![](assets/02-same-id.svg)

<!--
The id is computed from the event, not drawn at random. If the job dies and starts over, it meets the same event and arrives at the same id. It
needs no memory for that.

Both headers get it. The headers are part of what the catalog compares when a request comes again, so a fresh random run id in the second try
would make it another request, and it would be refused.

Sources: `services/catalog/src/catalog/api/idempotency.py`
-->

---

# A wrong row leads back to the version it came from

![](assets/02-back.svg)

<!--
This is what the headers buy. The row says which version of segments last wrote it. The version holds the run and its inputs, as properties of its
transaction. The input is one version of recordings.

The catalog answers it too, at GET /management/v1/table/research$silver$segments/provenance?version=3: author dex~alice, job split-recordings,
and one input, research$bronze$recordings at version 2.

If the job writes the run id into its own log, the same id finds the log.

A commit that names no run is recorded with its author and no inputs, and there the trail ends. A namespace can require a run, and deck 5 shows
that.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`, `services/catalog/src/catalog/core/run_context.py`
-->

---

# The job dies after the write, before it saves its place

![](assets/02-crash-1.svg)

<!--
The worst moment. The rows are in: version 3, six rows. The place still says 4, so nobody has written down that event 5 is done.

A crash before the write needs no thought. Nothing has happened, and the pass starts over.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# The restarted job is given the same event again

![](assets/02-crash-2.svg)

<!--
It asks from 4, gets event 5, and reads version 2 once more. It cannot tell that it has been here before, and it does not try to find out.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`
-->

---

# It writes again, and no row doubles

![](assets/02-crash-3.svg)

<!--
The same event gave the same key. The catalog finds the key with its answer and gives that answer back: one row inserted, version 3. It writes
nothing. Segments stays at version 3 with six rows. The place becomes 6 and not 5, because the feed
by now also holds the first run's own write to segments.

If the job died inside the write, before any answer, the same resend settles it. If the first request still runs, the answer is 409, code 14, and the next
pass asks again. If it landed, its answer comes. If it did not, this one is the write.

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# Save the place first, and a crash loses the work

![](assets/02-first.svg)

<!--
Same two steps, same crash, the other way round.

Saved last, the crash costs one repeated write, and we have just seen that a repeat does no harm. Saved first, the place says 5, the segment was never
written, and no error stands anywhere.

So choose "done twice", and make twice harmless. The feed is made for that: the same event may also come twice by itself.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# The idempotency key lasts a day, the merge key for good

![](assets/02-two-keys.svg)

<!--
Two keys, because each covers what the other cannot.

The idempotency key makes the request count once, for 24 hours after its answer.

The merge key works on rows. A job that was down over the weekend sends its rows again and gets a new version, but a segment that is there already is
replaced, not added. Tried on 2026-12-27 with the key's record deleted: version 4, one row updated, still six rows.

A plain append with neither key added a seventh row.

One gap in the merge: if the new output has fewer segments than the old, the extra old ones stay. when_not_matched_by_source_delete_filt with
"recording = 3" removes them in the same commit.

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/services/tables/writes.py`
-->

---

# Other rows under the same key are refused

![](assets/02-other-rows.svg)

<!--
This one surprises people who run models. The job is restarted, the model cuts the recording a little differently, and the body is another. The key
stands for one request, body and x-sjobod headers included, so the answer is 400: "idempotency key 4c6c333d-… was used for a different request".

It would be worse to give back the first answer: the job would believe that the new rows are in.

Two ways out. Store the output before you send it, and send those bytes again. Or leave the idempotency key out and rely on the merge key.

Sources: `services/catalog/src/catalog/api/idempotency.py`
-->

---

# Four kinds of refusal can pass by themselves

![](assets/02-answers-1.svg)

<!--
Send the same request again, with the same key.

401: the token had expired, and the file is read anew. A token for another audience gives 401 too, and that one stays.
409 with code 14: another writer won, or the first request still runs. If the first one's pod died, its hold on the key ends
after 60 seconds.
429 and 503 say in Retry-After how long to wait, except the 503 for a request that ran past its 300 seconds. pylance's ThrottlingError carries it as
retry_after.
500, 503, and a 502 or 504 from the gateway: the write may have landed. With a key that does not matter. Without one, read the table
first.

pylance sends each request once and does not retry by itself.

Sources: `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `services/catalog/src/catalog/api/idempotency.py`
-->

---

# The others stay until somebody acts

![](assets/02-answers-2.svg)

<!--
In a loop these keep failing with the place standing still. That is right, because no work is lost. "The place has not moved for an hour, and the feed
has" is the alert to set.

409 with code 19 belongs here as well: the table is in no state to take the write. So look at the code and not only at the status.

413: the body is over catalog.maxBodyBytes, 256 MiB. The next slides show the way for more.

507 raises the same Python class as 503, ServiceUnavailableError. Only its text says that the storage quota is reached.

Sources: `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`, `chart/values.yaml`
-->

---

# Four workers write files, and no reader sees them

![](assets/02-workers-1.svg)

<!--
Too much for one request? Then the workers write the files themselves, straight to the store. A file that no version names is in no reader's table.

```python
SAMPLES = ["research", "bronze", "samples"]


def stage(rows):  # in each worker
    mine = RestNamespace(uri=URL, context_provider=TokenFromFile())
    table = lance.dataset(namespace_client=mine, table_id=SAMPLES)
    parts = lance.fragment.write_fragments(rows, table, mode="append")
    return [json.dumps(part.to_json()) for part in parts]
```

Each worker opens the table through a client of its own, so its key is renewed. It sends back names and sizes, not rows.

A worker that dies costs only its files. Maintenance removes them (deck 8).

Sources: `docs/getting-started/python.md`, `lance_docs/lance/guide/distributed_write.md`
-->

---

# One commit makes twelve files version 2

![](assets/02-workers-2.svg)

<!--
One process collects the answers and commits. Readers go from version 1 to version 2, and never see half.

```python
def planned(answers, run):  # in the one that commits
    table = lance.dataset(namespace_client=catalog, table_id=SAMPLES)
    files = [lance.FragmentMetadata.from_json(part) for answer in answers for part in answer]
    return lance.Transaction(
        read_version=table.version,
        operation=lance.LanceOperation.Append(files),
        uuid=run["sjobod.run_id"],
        transaction_properties=run,
    )
```

The run's names travel as transaction properties here: sjobod.run_id, sjobod.job_namespace, sjobod.job and sjobod.inputs. The catalog judges this commit as
it judges any other.

Measured in December 2026, on one machine: ten million rows of three numbers sent 240 MB through the catalog as one insert, and 7.5 KB this
way. Lance puts at most 1,048,576 rows in a file, so 2.5 million a worker make three.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/getting-started/python.md`, `lance_docs/lance/guide/distributed_write.md`
-->

---

# A lost answer and a refusal raise the same error

![](assets/02-alike-1.svg)

<!--
Now pylance commits, and there is no Idempotency-Key. When the commit ends in an error, pylance says OSError, "the commit may or may not have been
applied". It says so when the network broke after the commit, and it says so when the catalog refused it.

One needs nothing, the other needs a fix. The catalog's reason is only in the warning that Lance logs just before, on stderr. Keep that
log.

Sources: `docs/getting-started/python.md`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# The transaction's uuid tells them apart

![](assets/02-alike-2.svg)

<!--
A version keeps the uuid of the transaction that made it. So the table itself is the record: look through the versions since the one you planned on.

```python
def commit_once(transaction, table_id):
    table = lance.dataset(namespace_client=catalog, table_id=table_id)
    try:
        return lance.LanceDataset.commit(
            table, transaction, namespace_client=catalog, table_id=table_id, namespace_client_managed_versioning=True
        ).version
    except OSError:
        if version := landed(transaction, table_id):
            return version
        raise


def landed(transaction, table_id):
    table = lance.dataset(namespace_client=catalog, table_id=table_id)
    for version in range(table.version, transaction.read_version, -1):
        made_by = table.read_transaction(version)
        if made_by and made_by.uuid == transaction.uuid:
            return version
```

Try again with the same transaction, never by writing the rows again. The catalog refuses an append of files that the table already holds, so the same
transaction cannot add its rows twice.

Sources: `docs/getting-started/python.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# A copied key stops in the middle of the job

![](assets/02-credential-1.svg)

<!--
The catalog lends a storage key for one table, and by default it lasts 15 minutes (vending.ttlSeconds, 900).

Copy the options out of a describe answer and hand them to lance.dataset or to another S3 client, and nothing renews them. It works in every
test that is shorter than a quarter of an hour.

A dataset that is sent to a worker by pickle has the same fault: it arrives without its client.

Sources: `chart/values.yaml`, `docs/getting-started/python.md`, `services/catalog/src/catalog/core/vending.py`
-->

---

# Opened through the catalog, the table renews its key

![](assets/02-credential-2.svg)

<!--
No more code, only another way to open the table. When a key has less than 60 seconds left, pylance asks the catalog for a new one. Seen on 2026-12-27 with keys cut to 65
seconds and a read every second: a new key about every five seconds, and none of the 12 reads failed.

The renewal needs a good token, so this rests on the first code slide. So does the commit at the end of a long job.

A right that is taken back does not stop a key already lent. It stops the next one, at most 15 minutes later.

Sources: `docs/architecture/catalog.md`, `docs/getting-started/python.md`, `chart/values.yaml`
-->

---

# Too far behind, the job goes back to the table

![](assets/02-reset.svg)

<!--
The feed keeps seven days (nats.streamMaxAgeSeconds). A job that asks from an older place gets reset: true, together with the events that are still
there. Skip that flag and two commits are missing without a sound, because the page looks like any other.

The table still has all its rows, so the job rebuilds from it. The first start is the same case: a table can be older than the feed, and a start from 0 does
not say so.

A rebuild adds and replaces. Segments of a recording that has since been deleted stay, unless the merge is told to remove them.

Sources: `docs/COMMIT-EVENTS.md`, `packages/lakehouse/src/lakehouse/events/bus.py`, `chart/values.yaml`
-->

---

# A rebuild takes its place before it reads

![](assets/02-order.svg)

<!--
A big table takes an hour to read, and somebody commits meanwhile.

Place first: the feed gives that commit again afterwards. If the read caught it too, it is done twice, and twice is harmless. Place last: the read had
opened an older version, and the place is already past the commit. No later pass will find it.

```python
def rebuild():
    head = http.get(FEED, params={"limit": 1}).raise_for_status().json()["cursor"]
    table = lance.dataset(namespace_client=catalog, table_id=RECORDINGS)
    for number, batch in enumerate(table.to_batches(columns=["id", "seconds"], batch_size=100_000)):
        write(f"rebuild-{table.version}-{number}", table.version, cut(pa.Table.from_batches([batch])))
    return head
```

A cursor of 0 from an empty stream means "from the oldest", and that is right here.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`
-->

---

# What Sjöbod does not do for a pipeline

![](assets/02-limits.svg)

<!--
It starts no job. A lakehouse that starts jobs has to know what a job is: its image, its engine, its retries. ADR 0154 took that out, and left what a
pipeline in any language can use.

It cannot tell if the run is true. It checks that each input exists and may be read.

One commit is one table. A job that writes two gives each its own key and saves its place after both. In between, a reader sees one new and one
old.

It never says what it left out of the feed.

It does not judge quality either. A pipeline that has checked a version puts a Lance tag on it, and readers open the tag.

Sources: `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `docs/COMMIT-EVENTS.md`, `docs/WRITE-GOVERNANCE.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
