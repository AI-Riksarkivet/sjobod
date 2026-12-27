---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Bring your own pipeline"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 2 of 13" -->

# Bring your own pipeline

## An ordinary client that says what it did

<!--
How a program outside Sjöbod reads tables, writes tables and learns that something changed. It needs deck 1. The code is
Python, because the ordinary Lance library is; every step is also a plain HTTP request.

Every Python block in this deck was run as it stands, on 2026-12-27, against the catalog itself, with a real Postgres and a real
OpenFGA behind it and stand-ins for the object store, the token exchange and the message bus. The answers and refusals
come from the same runs. Where something was cut short, or comes from a file instead, the note under the slide says so.

Sources: `docs/getting-started/python.md`, `docs/WRITE-GOVERNANCE.md`, `docs/COMMIT-EVENTS.md`
-->

---

# Your pipeline stays yours

![w:1040](assets/02-yours.svg)

**Sjöbod runs no pipeline and does not know which scheduler you use.** It asks for three things: who you are, which run is writing, and what that run read.

<!--
A token is needed for every request. The run and its inputs are needed only where a namespace requires them, and useful
everywhere: without them the catalog knows who wrote a version, and cannot say what it was made from.

There is nothing to register first. A pipeline is a principal with rights, as a person is.

Sources: `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `docs/adr/0155-the-medallion-is-tier-governance-in-the-catalog.md`
-->

---

# Connect

<style scoped>
.shot img { object-view-box: inset(41% 13% 17% 38.5%); width: 100%; }
</style>

<div class="cols wide-left">
<div>

```python
import os
from pathlib import Path

from lance.namespace import (
    DynamicContextProvider, RestNamespace)

class TokenFromFile(DynamicContextProvider):
    def provide_context(self, info):
        path = Path(os.environ["SJOBOD_TOKEN_FILE"])
        token = path.read_text().strip()
        return {
            "headers.Authorization": f"Bearer {token}"}

catalog = RestNamespace(
    uri=os.environ["SJOBOD_CATALOG_URL"],
    context_provider=TokenFromFile())
```

</div>
<div>

<div class="shot">

![](assets/connect.webp)

</div>

The console writes a shorter version for each table, on its **Connect** tab.

</div>
</div>

**One address and one token.** There is no key to the store to ask for or to keep.

<!--
The token is read from its file for every request, because it expires: a pod's token is replaced in that file by
Kubernetes. The version in the console holds one token for as long as the program runs, which is enough for an
afternoon in a notebook. A commit sent with an expired token is refused with 401 and does not land.

In a context provider the header is spelled headers.<name>. In the context of one request, a few slides on, it is
header.<name>. In a provider, the second spelling is dropped without an error.

The address is the platform's own, followed by /api/catalog.

Sources: `docs/getting-started/python.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

# Two ways to write

![w:1040](assets/02-two-ways.svg)

**Send the rows to the catalog, or write the files yourself.** Either way the catalog makes the new version, and either way the same rules apply.

<!--
The second way is what the Lance library does when it is given the catalog as its namespace: it asks for the table, gets
a key that reaches that table and ends after 15 minutes (vending.ttlSeconds), writes the files, and asks the catalog to
commit. The key can add files, and it cannot make a version current.

Reading has the same two ways. A query sent to the catalog has a limit on the size of its answer
(catalog.queryMaxResponseMb, 16 by default); a table opened with the library is read straight from the store.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `services/catalog/src/catalog/core/vending.py`, `chart/values.yaml`
-->

---

# Which one to use

<table class="plain">
<tr><td></td><td></td><td><strong>rows in a request</strong></td><td><strong>files straight to the store</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>how much at once</td><td>up to 256 MiB</td><td>as much as your compute can write</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-server.svg" alt=""></td><td>many workers, one version</td><td>no</td><td>yes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-workflow.svg" alt=""></td><td>changing rows, and naming the run</td><td>yes, with a merge</td><td>no: only an append or a whole table can</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>sending it again after a lost answer</td><td>a key in the request makes it safe</td><td>you look the commit up yourself</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>a program that cannot reach the store</td><td>works</td><td>does not</td></tr>
</table>

**Start with requests, and move to files when the rows no longer fit in one.** One pipeline can use both.

<!--
256 MiB is catalog.maxBodyBytes; a larger body is answered 413. Each catalog process also takes at most eight writes at
once (catalog.maxConcurrentWrites) and answers 429 with a time to wait beyond that.

The "no" in the third row is about the library: its update, delete, add_columns and merge_insert take no transaction properties, which is
where the run goes. write_dataset takes them, for a new table, an append and an overwrite.

A table with a column marked as classified gives nobody a key to its files, so there the requests are the only way.

Sources: `chart/values.yaml`, `docs/getting-started/python.md`, `services/catalog/src/catalog/api/v1/endpoints/data.py`
-->

---

# Create a table

```python
import lance
import pyarrow as pa

RECORDINGS = ["research", "bronze", "recordings"]
schema = pa.schema([("id", pa.int64()), ("station", pa.string()), lance.blob_field("audio")])
rows = pa.table({"id": [1, 2], "station": ["pier", "pier"], "audio": lance.blob_array(sounds)}, schema=schema)

recordings = lance.write_dataset(
    rows,
    namespace_client=catalog, table_id=RECORDINGS, mode="create",
    data_storage_version="2.2", enable_stable_row_ids=True,
)
```

**This is the ordinary Lance library.** What makes the table governed is one argument, `namespace_client`, and a name in place of an address in the store.

<!--
sounds is a list of bytes, one per row. The name has the warehouse first, then the namespace, then the table.

The last two options are required, and can only be chosen when a table is made. Without them the catalog refuses the
first commit. An append names neither: it takes them from the table.

Stable row ids let a row keep its identity when files are rewritten. Deck 3 shows why that matters.

Sources: `docs/getting-started/python.md`, `lance_docs/lance/format/table/row_id_lineage.md`
-->

---

# Append, merge, update, delete

```python
import lance_namespace as ln

catalog.insert_into_table(
    ln.InsertIntoTableRequest(id=STATIONS, mode="append"), arrow(new))

catalog.merge_insert_into_table(
    ln.MergeInsertIntoTableRequest(id=STATIONS, on=["id"],
        when_matched_update_all=True, when_not_matched_insert_all=True), arrow(changed))

catalog.update_table(
    ln.UpdateTableRequest(id=STATIONS, predicate="id = 2", updates=[["depth_m", "4"]]))

catalog.delete_from_table(
    ln.DeleteFromTableRequest(id=STATIONS, predicate="id = 3"))
```

**Four requests, four new versions.** A merge updates the rows whose `id` is there already and adds the others.

<!--
STATIONS is a small table of measuring stations. It had one row, at version 1. The answers were, in order: 2 rows
inserted, version 2; 1 updated and 1 inserted, version 3; 1 updated, version 4; version 5.

arrow(...) turns a table into the bytes of an Arrow stream, which is what these requests carry:

def arrow(table):
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(sink, table.schema) as writer:
        writer.write_table(table)
    return sink.getvalue().to_pybytes()

An update that matches no row makes no version.

Sources: `lance_docs/ns_catalog/spec.yaml`, `services/catalog/src/catalog/api/v1/endpoints/data.py`
-->

---

# Name the run

<div class="cols">
<div>

<p class="filename">when you write the files</p>

```python
run = {
  "sjobod.run_id": str(uuid.uuid4()),
  "sjobod.job_namespace": "audio-pipeline",
  "sjobod.job": "split-recordings",
  "sjobod.inputs": json.dumps(inputs),
}
lance.write_dataset(
  segments, namespace_client=catalog,
  table_id=SEGMENTS, mode="create",
  data_storage_version="2.2",
  enable_stable_row_ids=True,
  transaction_properties=run)
```

</div>
<div>

<p class="filename">when you send the rows</p>

```python
run = {
  "header.x-sjobod-run-id": str(uuid.uuid4()),
  "header.x-sjobod-job-namespace":
    "audio-pipeline",
  "header.x-sjobod-job": "split-recordings",
  "header.x-sjobod-inputs": json.dumps(inputs),
}
request = ln.InsertIntoTableRequest(
  id=SEGMENTS, mode="append", context=run)
catalog.insert_into_table(request, arrow(more))
```

</div>
</div>

**The same four facts, in two spellings.** A **run** is one execution of a job. Its id is a UUID that your pipeline makes; the job keeps its name from run to run.

<!--
The run id, the job's namespace and the job go together: all three or none. The author is not among them, because the
catalog takes that from the token.

research$silver was created with the property sjobod.requires_run = "true", which its project's admin declares. A write that adds
rows to a table in it must name a run and its inputs.

Sources: `services/catalog/src/catalog/core/run_context.py`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

# Name the inputs

![w:1040](assets/02-inputs.svg)

```python
inputs = [{"table": RECORDINGS, "version": 1}]
```

**Name each table you read, at the version you read.** The catalog refuses an input that does not exist, or that you may not read.

<!--
Name the version that was open when you read, not the newest one when you write: recordings.version on the dataset you read from.
A branch is named with a third member, "branch".

A commit can name up to 64 inputs. A source outside the catalog, such as a website or a folder, is not a table and cannot be
named here.

Under the rule an empty list is refused too. A job that reads no governed table writes its first table in a namespace without the
rule, as recordings is here.

The version itself is not checked: an insert that named version 99 of a table with one version was accepted.

What the catalog does with the inputs is deck 7.

Sources: `services/catalog/src/catalog/core/run_context.py`, `docs/LINEAGE.md`
-->

---

# What a refusal looks like

<p class="filename">adding rows to segments, with no run</p>

```json
{"title": "InvalidInputError", "status": 400, "code": 13, …,
 "detail": "commit refused: a write under a namespace that requires a run names its run (sjobod.run_id) …"}
```

<p class="filename">naming an input that is not there</p>

```json
{"title": "InvalidInputError", "status": 400, "code": 13, …,
 "detail": "commit refused: the input 'research$bronze$absent' … names no table the committer may read …"}
```

<p class="filename">updating segments in place</p>

```json
{"title": "UnsupportedOperationError", "status": 406, "code": 0, …,
 "detail": "update is refused under a namespace that requires a run …; write the rows with … merge_insert …"}
```

**A refusal says what is missing, and nothing was written.** Programs read `code`, which is Lance's own list of errors; people read `detail`.

<!--
Each answer also has type, error and instance, left out here, and the details are cut where the … stand.

An update is refused under the rule because Lance has nowhere to put the run in it. A merge does the same work and can carry
it. A delete is allowed: it adds no rows.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `lance_docs/ns_catalog/spec.yaml`
-->

---

# The library hides the reason

<p class="filename">the same mistake, made with the Lance library: what your program gets</p>

```text
OSError: … Commit result for version 1 is unknown: the commit may or may not have been applied; …
```

<p class="filename">what the library logged just before it</p>

```text
WARN  … External manifest commit for version 1 failed; … Namespace error: Invalid input: commit refused:
a write under a namespace that requires a run names its run (sjobod.run_id) and its inputs (sjobod.inputs) …
```

**When the library commits, a refusal and a lost answer look the same.** Read the warning first, then look for your commit before you try again.

<!--
Both texts are from pylance 15.0.0, the Python package of the Lance library, and shortened. A commit carries the id of its transaction, so a program can look for that id in the
table's versions: docs/getting-started/python.md has the few lines that do it.

One trap, seen in the same run. The name of a new table is taken before its first commit is judged. So when that commit is
refused, a second mode="create" answers "Table already exists", although the table is empty. Repeat it with
mode="append" and the missing properties, and it lands as version 1.

Sources: `docs/getting-started/python.md`
-->

---

# Send it again safely

![w:1000](assets/02-again.svg)

**Give each write a key of its own, and a retry cannot add the rows twice.** The key is a UUID in the header `Idempotency-Key`.

<!--
In the Python client it is one more entry in the context: "header.Idempotency-Key". The two answers are captured: both say
version 6 with one row inserted. The lost answer between them is the story, not part of the capture.

The key is remembered for a day, together with who sent it, where, and what was in it. The same key with other rows is refused, 400:
"idempotency key 8264ca0e-… was used for a different request to … : send a new key". A request that was refused gives its key
back. If the first one is still running, the second is answered 409 and can be sent again.

A stock commit has no such key. There the transaction's own id does the work.

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# When two writers meet

![w:1000](assets/02-two-writers.svg)

**Nobody waits for a lock.** One of them commits first, and Lance decides what that means for the other.

<!--
All four were run with two copies of one table opened at the same version. In the third, the library runs the update again on the new version, up to ten times
(conflict_retries). With that set to 0 it says: "Too many concurrent writers. Attempted 0 retries."

The fourth says "Incompatible transaction: This Append transaction is incompatible with concurrent transaction Overwrite at version
14." The rows were made for a table that is gone, so repeating the same commit cannot help. Read again and build them again.

A request that loses such a race at the catalog's own doors is answered 409, code 14.

Sources: `lance_docs/lance/format/table/transaction.md`, `services/catalog/src/catalog/api/v1/endpoints/data.py`
-->

---

# Many workers, one commit

![w:1040](assets/02-workers.svg)

**A hundred workers can still make one version.** Nothing they write can be seen until the one commit, so a run that dies halfway leaves the table as it was.

<!--
Each worker, with a client it made itself:

table = lance.dataset(namespace_client=client(), table_id=RECORDINGS)
parts = lance.fragment.write_fragments(rows, table, mode="append")
answer = [json.dumps(part.to_json()) for part in parts]

The one that commits, with every worker's answer:

files = [lance.FragmentMetadata.from_json(part) for part in answers]
table = lance.dataset(namespace_client=catalog, table_id=RECORDINGS)
table = lance.LanceDataset.commit(
    table, lance.LanceOperation.Append(files), read_version=table.version,
    namespace_client=catalog, table_id=RECORDINGS, namespace_client_managed_versioning=True)

Two workers were run this way: one new version, two more files, two more rows. The key to the store lasts 15 minutes and is renewed only for a dataset that
was opened through a client, so a dataset sent to a worker stops working after that.

The files of a run that died are left in the store until maintenance removes them.

Sources: `docs/getting-started/python.md`, `chart/values.yaml`
-->

---

# Large objects in blob columns

![w:1000](assets/02-blobs.svg)

```python
table = lance.dataset(namespace_client=catalog, table_id=RECORDINGS)
first = table.take_blobs("audio", indices=[0])[0]
start = first.read(4096)
```

**You can list a million recordings without reading one of them.** A **blob** column keeps large values apart, and gives you a file to read from when you ask.

<!--
The two sounds in recordings were 4 kB and 300 kB. A scan of the table shows for each only a kind, a position and a size; the small one has
kind 0 and the large one kind 1. The limits can be set for each column (inline_size_threshold, dedicated_size_threshold).

A program that cannot reach the store asks the catalog for one value, or for a part of it with a Range header, at
GET /management/v1/table/{id}/blobs?column=audio&row=1. Bytes 0 to 3 of the second sound were answered 206 with "RIFF".

Sources: `lance_docs/lance/guide/blob.md`, `docs/API.md`
-->

---

# Follow the feed

```python
FOLLOWED = "research$bronze$recordings"

def poll(http, cursor, split):
    page = http.get("/management/v1/commit-events", params={"since": cursor, "table": FOLLOWED}).json()
    if page["reset"]:
        raise SystemExit("too far behind: rebuild from the table, then start at 0")
    for row in page["events"]:
        commit = row["event"]["data"]
        if FOLLOWED in [table["name"] for table in commit.get("outputs", [])]:
            version = commit["run"]["facets"]["sjobod_lance"].get("version")
            if version:
                split(row["event"]["id"], version)
    return page["cursor"]
```

**Ask what is new since last time, and store the `cursor` when the work is done.** The catalog has one feed for all tables, and serves you the part you may see.

<!--
http is an ordinary HTTP client that carries the token and the catalog's address. A real one also waits and asks again on
429 and 503.

The question about outputs matters. The feed gives you every event that names your table, also those where it was read: without
that line, each commit to segments would call split again, with the version of segments.

The question about version matters too. When maintenance has removed old versions of the table, it reports that on the same feed, as a run
that names the table and no version. There is nothing to read then.

The event has the name the table had when it was made. If the table may be renamed, compare its tableUuid instead, which a rename keeps.

Run after the two writes to segments, poll called split once, with version 1 of recordings. Asked again from its own cursor, it called
nothing and returned the same cursor: that is what caught up looks like.

Open the table at the version in the event, never at "latest". A change without a run, such as a rename, has no outputs and is passed over
here. A compaction is there as well, with the operation compact_table: the rows are the same, and a program can skip it.

Deck 7 opens the feed: the cursor, the reset, and who sees what.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `services/maintenance/src/maintenance/core/lineage_emit.py`
-->

---

# The same event twice is normal

![w:1000](assets/02-twice.svg)

**Remember the event's id, and do each one once.** The feed promises that an event arrives. It does not promise that it arrives only once.

<!--
The simplest place for the notes is the table you write. The version you read is among its inputs, so
GET /management/v1/table/{id}/provenance on segments answers for the last write to it, with the version of recordings that write named.

The bus drops a copy sent within two minutes of the first. A later one is served again, with the same id.
The event is real; the second copy was put on the stand-in bus by hand.

Sources: `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# Check a version, then tag it

![w:960](assets/02-tag.svg)

```python
catalog.create_table_tag(ln.CreateTableTagRequest(id=SEGMENTS, tag="stable", version=1))
# later, when version 2 is checked
catalog.update_table_tag(ln.UpdateTableTagRequest(id=SEGMENTS, tag="stable", version=2))
# a reader asks for the name
lance.dataset(namespace_client=catalog, table_id=SEGMENTS, version="stable")
```

**A tag is a name for one version, and moving it is how you say "this one is ready".** Whoever opens the tag never sees a version you have not checked.

<!--
Sjöbod has no publish step and does not know what ready means for your data. Which name to use is between you and your
readers.

A tagged version is kept by the clean-up, however old it gets. Making and moving a tag are rights of their own, so a
job can be allowed to write and not to tag.

A tag makes no new version, so moving one is not on the feed.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md`
-->

---

# Promise your columns

<div class="cols">
<div>

<p class="filename">the data contract of segments</p>

```json
{"apiVersion": "v3.0.2", "kind": "DataContract",
 "id": "segments", "version": "1.0.0",
 "status": "active",
 "schema": [{"name": "segments", "properties": [
  {"name": "recording", "physicalType": "int64"},
  {"name": "start_s", "physicalType": "double"}
 ]}]}
```

</div>
<div>

<p class="filename">dropping the column start_s: 409</p>

```json
{"title": "InvalidTableStateError", "code": 19, …,
 "detail": "drop_columns: the commit breaks
  the table's data contract 'segments'
  version 1.0.0: column 'start_s' is gone
  (dropped or renamed). …"}
```

</div>
</div>

**A data contract lists the columns your readers may rely on.** The catalog checks it on every commit, whoever makes the commit. Dropping `text`, which nobody was promised, went through.

<!--
The format is the Open Data Contract Standard, version 3. It is set at POST /management/v1/table/{id}/contract/set by an owner or a modifier of
the table. The refusal is one line in reality and is broken here to fit.

To make a breaking change on purpose, set a contract that allows it, under a higher major version, and commit after.

It is about columns and their types. Rules about values are refused when the contract is set, because no part of
Sjöbod reads the rows to check them.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md`
-->

---

# Run what is due

![w:1040](assets/02-due.svg)

```json
{"table": "research$bronze$many", "version": 7, "jobs": [
  {"operation": "optimize_indices", "options": {"index_names": ["id_idx"]}, …},
  {"operation": "compact", "options": {}, …}]}
```

**Many small writes leave many small files.** Sjöbod notices and says which jobs would help; your compute does them, in the order they are listed.

<!--
Compacting is writing the rows of many small files into fewer large ones. An index has to be told about new rows.

The answer is from GET /management/v1/maintenance/due, shortened. The table had six files of one row. The record was measured by maintenance's
own code and put in the list by the capture. These lines then did the work, and measured again, nothing was due: one file, all rows in the index.

for entry in http.get("/management/v1/maintenance/due").json()["tables"]:
    for job in entry["jobs"]:
        table = lance.dataset(namespace_client=catalog, table_id=job["table"].split("$"))
        if job["operation"] == "compact":
            table.optimize.compact_files(**job["options"])
        else:
            table.optimize.optimize_indices(**job["options"])

A real one stops with a table at its first job that fails. A job runner needs two rights on the table, reader and maintainer, and with those it cannot add, change or
delete a row.

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `scripts/maintain_due_tables.py`
-->

---

# DuckDB

A SQL engine that runs inside your own program. Its `lance` extension reads Lance tables, so an analyst can use SQL on a governed table without a copy.

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>shown to work</td><td>reading Lance tables from an S3 store, written by an older Lance library (8.0.0)</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-help.svg" alt=""></td><td>not shown yet</td><td>reading the tables the catalog holds today, with file version 2.2</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-help.svg" alt=""></td><td>not shown yet</td><td>handing it the catalog's short-lived key</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>does not work</td><td>a table with a classified column: nobody gets a key to its files</td></tr>
</table>

**Try it on your own tables before you build on it.** No test of ours guards this path.

<!--
The way in is to ask the catalog to describe the table with {"vend_credentials": true}. It answers with the table's place in the store and a
key for it, which go into a DuckDB secret, and the table is read with __lance_scan('s3://…').

This slide repeats what docs/DUCKDB.md says about itself. Nothing was run for it.

Sources: `docs/DUCKDB.md`
-->

---

# Follow one pipeline run

![w:940](assets/02-one-run.svg)

**The pipeline needs no library of Sjöbod's.** It is the ordinary Lance library, the four facts about each run, and one feed.

<!--
This is a test in the repository, step for step. It runs against an installed lakehouse with a real store and a real message
bus, and the counts are the test's own. The pipeline writes raw as files, with the run in the transaction properties, and sends the rows
of cleaned to the catalog, with the run in the headers. It then writes to a branch, which is left out here. The run of that test is not part of this deck's captures.

The last step before the tag moves is the one to show people: 24 rows are there, and the reader of the tag still gets the 8 that were checked.

Sources: `tests/e2e-py/byo_scenario.py`, `tests/e2e-py/test_a_bring_your_own_pipeline_runs_end_to_end.py`
-->

---

# What it does not do

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>It starts nothing</td><td>The feed is there to be asked. Something of yours has to ask.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-eye.svg" alt=""></td><td>It cannot see what you read</td><td>An input you do not name is not recorded. A named one must be a table you may read; its version is taken at your word.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>One commit is one table</td><td>A run that writes three tables makes three commits, and can stop between them.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-list-checks.svg" alt=""></td><td>It judges no values</td><td>A contract holds the columns. Whether the rows are right is for your pipeline to check before it tags.</td></tr>
</table>

**Sjöbod records what your pipeline says, and who said it.** The name of the author is the only part it proves itself.

<!--
The author comes from the token, which the sign-in service signed. The run, the job and the inputs are the writer's word.

For the third row: give the three commits one run id, and a reader can find what belongs together. A tag on each, moved last, keeps
readers on the old set until all are done.

Sources: `docs/WRITE-GOVERNANCE.md`, `services/catalog/src/catalog/core/run_context.py`
-->

---

<!-- _class: lead -->

# Any questions?
