---
marp: true
theme: sjobod
paginate: true
lang: en
title: "How a table ages"
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 8 of 13" -->

# How a table ages

## Sjöbod decides what is due and cleans up; your compute does the heavy jobs

<!--
What happens to a table after it is written, and who looks after it. From deck 3 the listener knows what a fragment, a manifest, a tag and a branch are.

Requests, answers, rows, file listings and traces were captured on 2026-12-27 from the catalog and maintenance's own code, with a real
Postgres 19 and a real OpenFGA. The object store and the bus are the test suite's stand-ins, so milliseconds show the order of steps and what
overlaps, not what production takes. The passes were started by the test and not by the queue; the queue's slide is from the code.
The measurements are pylance 15.0.0 on a local disk, the same day.

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# Who does what

![w:1090](assets/08-loop.svg)

**No pod of Sjöbod compacts a table or builds an index.** A maintenance pod is limited to 512 MiB, and a build needs as much memory as the table asks for. The alternative, a bounded build in the catalog's pods, was turned down: one large table could take down the service that answers every request.

<p class="src">services/maintenance · ADR 0162 · chart/values.yaml, resources.maintenanceWorker</p>

<!--
"Your compute" is anything that runs Python and holds a token: a cron job, a notebook, a workflow engine.
The catalog's own data doors do write rows, and those pods have a memory limit of their own. What they do not do is rewrite a table to make it faster.
The price of this split: a table whose jobs nobody runs keeps growing fragments. The due list shows it, and nothing fixes it.

Sources: `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `chart/values.yaml`
-->

---

# What small appends cost a reader

![w:1130](assets/08-scan-cost.svg)

**About three read requests per fragment, whatever the fragment holds.** It is the same 200,000 rows each time, and the bytes only grow from 1.6 to 3.7 MB. On a local disk a request is nearly free; on an object store it is a round trip, though many run at once.

<p class="src">measured: pylance 15.0.0, cold session, median of 7 runs, local disk, no index</p>

<!--
The table has an id, a station, a length in seconds and an embedding of 64 numbers. The scan reads one column of it.
Finding one row by its id, without an index, costs the same: 8 reads in one fragment, 1,506 in 500.
The time axis would look steeper on an object store, but we have not measured that, so the slide says only what a disk showed.

Sources: `lance_docs/lance/guide/performance.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

# Compaction makes storage grow first

![w:980](assets/08-storage.svg)

<div class="cols">
<div>

**A compaction copies rows into new files.** The old files stay, because the old versions still name them. Both jobs together took 0.22 seconds; the storage came back only when the old versions went.

</div>
<div>

**500 versions are not free either.** Here their manifests alone were 16.4 MB, because each one lists every fragment. Updating every row 20 times left 1,121 MB for a table of 53 MB.

</div>
</div>

<table class="plain tight">
<tr><td><strong>finding one row by its id</strong></td><td><strong>reads</strong></td><td><strong>bytes</strong></td><td><strong>time</strong></td></tr>
<tr><td>500 fragments, index covers the first</td><td>1,507</td><td>5.4 MB</td><td>48.9 ms</td></tr>
<tr><td>index updated, one fragment</td><td>19</td><td>0.08 MB</td><td>3.1 ms</td></tr>
</table>

<p class="src">measured: 200,000 rows in 500 appends, one BTree index on the first, pylance 15.0.0, local disk</p>

<!--
So there are two different kinds of work. Compaction and index updates make reads cheap; cleanup makes storage small. Neither replaces the other.
Cleanup without compaction removed the 16.4 MB of manifests and not one data file, because the latest version still named all 500.
Order matters too: with the index updated first the table compacted to one fragment, and with the compaction first to two, because Lance merges
only fragments that the same index segments cover.

Sources: `docs/MAINTENANCE-JOBS.md`, `lance_docs/lance/guide/read_and_write.md`
-->

---

# One policy governs a table, whole

<div class="cols wide-left">
<div>

```python
rows = {(row.kind, row.key): row
        for row in await session.exec(
            select(PolicyRow).where(or_(*wanted)))}
if (own := rows.get(("table", table_uuid))) is not None:
    return policy_record(own)
for namespace_uuid in reversed(namespace_uuids):
    if (nearest := rows.get(("namespace", namespace_uuid))) …:
        return policy_record(nearest)
tenant = next((row for (kind, _), row in rows.items()
               if kind == "project"), None)
return policy_record(tenant) if tenant … else None
```

<p class="filename">POST /management/v1/table/research$bronze$recordings/policy/describe</p>

```json
{"set": false, "effective": {
   "kind": "namespace", "id": "research$bronze",
   "retention_days": 14, "cleanup_enabled": true, …}}
```

</div>
<div>
<table class="plain tight">
<tr><td><strong>set on</strong></td><td><strong>settings</strong></td></tr>
<tr><td>project <code>research</code></td><td><code>retention_days: 30</code><br><code>compact_interval_hours: 24</code></td></tr>
<tr><td>namespace <code>research$bronze</code></td><td><code>retention_days: 14</code></td></tr>
<tr><td>the table</td><td>nothing yet</td></tr>
<tr><td>chart default</td><td>7 days, all three on</td></tr>
</table>

**Look at what is missing.** The project's 24 hours do not reach the table. The nearest policy supplies every setting, and nothing is merged in from above.

</div>
</div>

So a table owner's own policy governs that table, whatever is set above it. The cost: whoever sets one value on a table takes over all of them, and gets the chart's defaults for the rest.

<p class="src">packages/lakehouse/src/lakehouse/records/maintenance_policies.py · governing_policy</p>

<!--
One SELECT reads the candidates for the table, every namespace above it, and the project that holds the bucket.
Setting a policy needs the right to drop the table, because a short retention deletes history. Bob, a maintainer, was refused with 403.
A policy can name the settings retention_days, retain_versions, cleanup_enabled, compact_enabled, optimize_indices_enabled,
target_rows_per_fragment and compact_interval_hours.
cleanup_enabled: false keeps every version, for a table that must keep its history.

Sources: `packages/lakehouse/src/lakehouse/records/maintenance_policies.py`, `services/maintenance/src/maintenance/services/plan.py`
-->

---

# A commit wakes a pass

![w:1000](assets/08-wake.svg)

**A burst of commits makes one pass**, because a second follow-up for the same table is refused while one is held. When a pass ends it schedules the next one, for the time when 20 versions will be old enough to go, and no later than 24 hours. The older design walked every table on a clock, and paid for the size of the estate whatever had changed.

<p class="src">services/maintenance/src/maintenance/services/arrival.py, queue.py, queue_worker.py · from the code, not a capture</p>

<!--
Two workers by default. Each runs one task at a time.
The next pass also comes earlier when a manifest that no commit can use any more has waited out its grace.
A pass covers the table and each of its branches, since each branch is a dataset with versions of its own.
MAINTENANCE_TASKS keeps one message per subject, and the subject carries the table's uuid. That is what refuses the second task of a table.
The worker checks the signature of the event before it acts on it: the bus says who may publish, not who wrote it. Deck 7 has the signature.

Sources: `services/maintenance/src/maintenance/services/queue_wire.py`, `services/maintenance/src/maintenance/services/arrival.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# One pass, as it ran

![w:1130](assets/08-pass.svg)

<div class="cols">
<div>

**346 calls, and 42 of them delete.** 267 are reads from the store, 31 are SQL and one is an authorization check. The table had 25 versions and a policy of `retain_versions: 4`, so 21 went: 77 objects became 35, and no data file was among the 42, since the table had only grown.

</div>
<div>

**The reading is done twice on purpose.** The first count uses maintenance's own login, which can only read. Only a pass that has something to delete asks the catalog for a credential of that one table.

</div>
</div>

<p class="src">trace of run_table_pass · services/maintenance/src/maintenance/services/table_pass.py</p>

<!--
The 42 files were 21 manifests and 21 transaction files, 46,443 bytes in all.
Of 314 store requests, 267 are GET, 42 POST with ?delete and 5 HEAD.
Asking for a credential on every pass filled an identity store once: it could not restart at 107,485 vended identities. Hence the probe.
The hold covers 269 of 1,033 milliseconds. It is taken just before the deletes and given back right after.
Three more reads follow the deletes: the due measurement, the recorded files against a listing, and the bases the table names.

Sources: `services/maintenance/src/maintenance/services/table_pass.py`, `services/maintenance/src/maintenance/services/credentials.py`
-->

---

# The part that deletes

<div class="cols wide-left">
<div>

<pre><code>opened = _open(target, …)
if (refused := _refusal(opened, target)) is not None:<i>1</i>
    return refused
_count(opened, result=result, …)
if not policy.cleanup_enabled:
    return result
if (vend := target.write_options) is None:<i>2</i>
    return result
with _history_held(result, target, policy) as hold:<i>3</i>
    if _dropped_since(target):<i>4</i>
        result.trashed = target.table_uuid
        return result
    if _policy_changed_since(target, policy):<i>4</i>
        result.skipped = POLICY_CHANGED
        return result
    _reclaim_versions(opened, …, vend=vend, policy=policy)
    if hold is not None and hold.lost:<i>5</i>
        return result
    _reclaim_data_directories(opened.ds, …)
_reclaim_staged_manifests(opened.ds, …)</code></pre>

</div>
<div>
<ol class="marks">
<li>A table with features this version of Lance cannot be trusted to clean is left alone, and counted.</li>
<li>No credential of this table means that nothing is deleted.</li>
<li>From here no tag and no branch can be written.</li>
<li>Asked again <strong>inside</strong> the hold. Minutes may have passed since the pass was planned, and somebody may have lengthened the retention.</li>
<li>The hold could not be renewed, so a tag may have been written meanwhile. Stop.</li>
</ol>
</div>
</div>

**What may have changed is asked again right next to the delete.** A pass that stops here costs one repeat; a wrong delete costs a version that nobody can bring back.

<p class="src">services/maintenance/src/maintenance/services/expiry.py · expire_versions · shortened: logging and the except clauses left out</p>

<!--
The function never raises: a failure is in the result, and the pass goes on with the table's branches.
"Skipped" outcomes are POLICY_CHANGED and HISTORY_FENCED; both are tried again later.
A drop does not take the hold. It was considered: a drop refused while maintenance cleans costs more than one cleanup under the table's own policy.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# Which versions stay

![w:1130](assets/08-versions.svg)

<div class="cols wide-left">
<div>

```python
if not _versions_due(result, policy):   # fewer than 20
    return
opened.ds.cleanup_old_versions(
    older_than=policy.older_than,
    retain_versions=policy.retain_versions,
    versions=cleanup_candidates(opened.versions,
        readable_for=policy.readable_for, now=target.now),
    error_if_tagged_old_versions=False)
```

</div>
<div>

**"In use" is Sjöbod's own rule.** A credential the catalog lent lives 15 minutes, so a version replaced less than 15 minutes ago may still be read. Lance alone would delete it under the reader.

</div>
</div>

<p class="src">expiry.py · _reclaim_versions; packages/lakehouse/src/lakehouse/lancekit/versions.py · cleanup_candidates</p>

<!--
The drawing is an example with a policy of retain_versions: 2 and no age. With both an age and a count, a version goes only if both let it.
By default Lance raises an error as soon as any tagged version is older than the limit. One tag kept for years would then stop every cleanup, hence the last argument.
The 20 is minVersionsToExpire in the chart. The cost of it is on the limits slide.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `packages/lakehouse/src/lakehouse/lancekit/versions.py`, `chart/values.yaml`
-->

---

# A tag against a cleanup

![w:1120](assets/08-tag-race.svg)

**Lance reads the tags once, when a cleanup starts.** Measured with a tag or branch written a few milliseconds into a cleanup, 60 races each: the tag named a deleted version in 20, and the branch could not be read in 9. Lance has no lock to take, so the catalog, which every tag write passes, supplies one.

<p class="src">ADR 0176 · measured on pylance 13.0.0</p>

<!--
The whole answer in the lower half is: "table research$bronze$recordings: a reclaim holds this table's history until
2026-12-27T11:21:32.970582+00:00, so no refs may start; retry once it ends".
"Decided anew" means that the version is either still there and gets its tag, or gone and the answer says so. Neither is a tag on nothing.
The catalog never lends a credential that can write under _refs/, so no client can go round the door.
The reclaims are maintenance's own cleanup, maintenance/run, version/delete and the verification of an erasure.

Sources: `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`, `packages/lakehouse/src/lakehouse/records/history_holds.py`
-->

---

# The hold is a row, and a lock guards it

<div class="cols wide-left">
<div>

<pre><code>SET LOCAL lock_timeout = '10s'
SELECT pg_advisory_xact_lock(
         hashtextextended('sjobod.history:' || uuid, 0))<i>1</i>
DELETE FROM sjobod.history_holds
 WHERE table_uuid = … AND expires_at &lt;= clock_timestamp()<i>2</i>
SELECT … FROM sjobod.history_holds
 WHERE table_uuid = …<i>3</i>
SELECT clock_timestamp()
INSERT INTO sjobod.history_holds
  (token, table_uuid, work, taken_at, expires_at) …
COMMIT</code></pre>

<p class="filename">sjobod.history_holds, while the pass deleted</p>

```text
work        reclaim
held_by     sjobod-maintenance
taken_at    2026-12-27 11:06:32.970582+00:00
expires_at  2026-12-27 11:21:32.970582+00:00
```

</div>
<div>
<ol class="marks">
<li>Without the lock, two transactions could each insert a row and not see the other's.</li>
<li>A holder that died is out after 15 minutes. A live one renews every 5.</li>
<li>Any row that excludes this work refuses it: 409.</li>
</ol>
<table class="plain tight">
<tr><td><strong>may not overlap</strong></td></tr>
<tr><td>a reclaim and a tag write or branch move</td></tr>
<tr><td>a reclaim and a branch create</td></tr>
<tr><td>two branch creates</td></tr>
<tr><td>work on a hidden branch and anything</td></tr>
</table>
</div>
</div>

**Two reclaims may overlap, and so may two tag writes.** The race is between the two kinds. The lock lasts for one short transaction and the row for the whole cleanup, so no database connection waits for the store.

<p class="src">packages/lakehouse/src/lakehouse/records/history_holds.py · _take, _EXCLUSIVE</p>

<!--
The SQL is what ran, from the trace, with parameters filled in as words. It took 7 milliseconds on the test stack.
The transaction is short; the row outlives it. That is the difference between a lock and a hold.
A hold that cannot be renewed is reported as lost to the work under it, which then stops deleting.
Time is the database's clock_timestamp(), so two pods with different clocks agree.

Sources: `packages/lakehouse/src/lakehouse/records/history_holds.py`, `docs/adr/0179-branch-creates-take-turns-and-leases-run-on-the-stores-clock.md`
-->

---

# The due list

<div class="cols wide-left">
<div>

<p class="filename">GET /management/v1/maintenance/due</p>

<pre><code>{"tables": [{
  "table": "research$bronze$recordings",
  "version": 25,
  "compaction": {"fragments": 24,
                 "candidate_fragments": 23, "tasks": 1},<i>1</i>
  "indices": [{"name": "id_idx", "index_type": "BTree",
               "unindexed_rows": 2300, "segments": 1}],<i>2</i>
  "jobs": [
    {"operation": "optimize_indices",
     "options": {"index_names": ["id_idx"]}, …},<i>3</i>
    {"operation": "compact", "options": {}, …}],
  "policy": "research$bronze$recordings",
  "evaluated_at": "2026-12-27T12:18:27.438250Z"}],
 "page_token": null}</code></pre>

</div>
<div>
<ol class="marks">
<li>From Lance's own planner, <code>Compaction.plan</code>. Sjöbod has no rule of its own for what a small fragment is.</li>
<li>Rows no index segment covers yet. More than 4 segments also makes an index due.</li>
<li>In the order to run them. An index update after the compaction would leave two fragments where one was possible.</li>
</ol>

One row per table in `sjobod.maintenance_due`, written by the pass and deleted with the table.

</div>
</div>

**A job is Lance's own call and its options, not a format of ours.** You see the tables on which you hold `can_maintain`. The list measures `main` only: a branch's own fragments are not in it.

<p class="src">services/maintenance/src/maintenance/services/due.py · compaction_due, due_jobs, evaluate_due</p>

<!--
Captured; "uuid", "target_rows_per_fragment" and each job's "table" are left out of the slide.
ZoneMap, BloomFilter, RTree, Fm and Json indices lose the rows a compaction rewrites, so for them a third job updates them afterwards.
A product-quantized vector index is not due before its table has the 256 rows needed to train it.
The list is a measurement at a version, not a lock: two clients may take the same job. The next slides show what then happens.

Sources: `services/maintenance/src/maintenance/services/due.py`, `services/maintenance/src/maintenance/services/index_health.py`, `docs/MAINTENANCE-JOBS.md`
-->

---

# Doing a job

<div class="cols wide-left">
<div>

<pre><code>def run_job(namespace, job):
    dataset = lance.dataset(
        namespace_client=namespace,<i>1</i>
        table_id=job.table.split(_DELIMITER))
    match job:
        case CompactJob():
            plan = Compaction.plan(dataset, job.options)
            if plan.tasks:
                Compaction.commit(dataset,<i>3</i>
                    [task.execute(dataset)<i>2</i>
                     for task in plan.tasks])
        case OptimizeIndicesJob():
            dataset.optimize.optimize_indices(
                **job.options.model_dump(exclude_none=True))</code></pre>

<p class="filename">sjobod.commit_authors, after Bob ran both jobs</p>

```text
version  author      
27       dex~alice   an append that landed meanwhile
28       dex~bob     ReserveFragments
29       dex~bob     Rewrite: 25 fragments are now 2
```

</div>
<div>
<ol class="marks">
<li>The stock Lance library, connected to the catalog. Credentials for the files come with it.</li>
<li>Each task can run on a different machine.</li>
<li>The commit goes to <code>version/create</code>, where the catalog judges it.</li>
</ol>

**Bob may compact and may not write rows.** A commit that is a `Rewrite` needs `can_maintain`; an append needs `can_write_data`. And the catalog compares the rewrite with what it replaces, because Lance itself commits a rewrite that loses rows.

</div>
</div>

<p class="src">scripts/maintain_due_tables.py · run_job · make maintain-due</p>

<!--
Types are left out of the excerpt. The comments beside the authors are ours; version 26 was the index update.
The judge of a rewrite is _refuse_a_rewrite_that_changes_rows. That Lance accepts such a rewrite was seen on pylance 13.
Creating the first index on a table needs can_write_data: Bob got 403 for that and 200 for updating it.
What the judge cannot see: a maintainer's credential may write data files, so it could overwrite one. A later slide shows how that is found.
Doors of our own for compaction plans were turned down: they would be a second judge beside version/create.

Sources: `scripts/maintain_due_tables.py`, `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/api/authz/rungs.py`
-->

---

# Compacting while others write

![w:1120](assets/08-conflict.svg)

**An append does not disturb a compaction; a delete in the same fragments does.** The second commit got `OSError: Retryable commit conflict for version 33: This Rewrite transaction was preempted by concurrent transaction Delete at version 33`. The work is lost, and the client plans again on the new version.

<table class="plain tight">
<tr><td><strong>lands between plan and commit</strong></td><td><strong>the compaction</strong></td></tr>
<tr><td>an append; a merge that only inserts</td><td>commits</td></tr>
<tr><td>a delete, an update, a merge with matches, another compaction</td><td>is refused, if it changed a fragment the job rewrote</td></tr>
<tr><td>a new index or an index update</td><td>is refused, if the index covers a fragment the job rewrote</td></tr>
</table>

<p class="src">captured through the catalog · order and versions are real, the distances are not</p>

<!--
The table was measured on plain pylance 15.0.0. A delete in a fragment the job did not touch let the compaction through; that was tried through the catalog.
For the other rows, that other fragments do not matter is Lance's documentation and not a measurement of ours: there everything overlapped.
That page also says that a new index does not conflict on a table with stable row ids. On pylance 15.0.0 it did.
The other way round is kinder: a writer that read before the compaction landed can still commit its append, delete, update or merge.
So compaction gives way to writers, and never the reverse.
v34 is the half that did land: a compaction first reserves fragment numbers in a commit of its own. It changes no rows.
The files Bob wrote for the refused attempt are left in data/. Lance's cleanup takes them once they are 7 days old.

Sources: `lance_docs/lance/format/table/transaction.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# A dropped table waits in the trash

![w:1060](assets/08-trash.svg)

<div class="cols">
<div>

```text
409 cannot undrop 'research$bronze$recordings':
its grace period ended at 2026-12-27T11:05:37…,
so the drop is final and the trash purge reclaims
its bytes
```

</div>
<div>

**The clock decides, not the purge.** Past the deadline an undrop is refused even if every file is still there. The estate's grace is 7 days, and a warehouse may set its own, or none.

</div>
</div>

<p class="src">columns of sjobod.governed_objects · packages/lakehouse/src/lakehouse/records/trash.py; trash_task.py</p>

<!--
The captured row: dropped_at 2026-12-27 11:06:37, deadline 2027-01-03 11:06:37, dropped_by user:dex~alice, dropped_as research$bronze$recordings.
For the refusal the test moved the deadline back with SQL.
A release revokes the table's grants and deletes no byte. The purge deletes bytes, signed with a credential for that one record, and takes _versions/ last,
so that a purge that stops half way can still be recognized as a table and finished.
Owed steps are deck 10's mechanism.

Sources: `services/maintenance/src/maintenance/services/trash_task.py`, `services/maintenance/src/maintenance/services/purge.py`, `packages/lakehouse/src/lakehouse/records/governed_objects.py`
-->

---

# Files that no version names

![w:1090](assets/08-orphans.svg)

<div class="cols">
<div>

```json
{"event": "maintenance_orphan_check",
 "outcome": "stranded",
 "orphans": {
   "stranded":           {"files": 1, "bytes": 512},
   "lance_will_reclaim": {"files": 2, "bytes": 8981}},
 "removed": 0, "next_check_hours": 24}
```

</div>
<div>

**Lance's cleanup never looks above the floor.** A writer that dies there leaves a file no cleanup finds. Sjöbod waits 7 days, since the file may belong to a commit still in progress, and then deletes it.

</div>
</div>

<p class="src">services/maintenance/src/maintenance/services/orphan_check.py · _decide, _delete_aged; orphans.py · _classify_against_floor</p>

<!--
Captured with a file _deletions/3-7-1.arrow put there by the test. With the grace set to 0 the same check answered "reclaimed", removed 1, and set the next check to 48 hours.
The interval doubles from one day up to 30 while a table is clean, and falls back to a day when something is stranded.
Only two directories are ever deleted from. An unreferenced data file is Lance's to reclaim, and an unknown key is only reported.
Not checked at all: a table with branches, a shallow clone, a table with write-ahead-log shards or unknown features, and one with more than 500 versions,
50,000 referenced files or 100,000 listed files. There a listing cannot prove that a file is unused.
Turned down: a commit without data that raises the floor. It costs a version each time, and frees nothing until the older versions go.

Sources: `services/maintenance/src/maintenance/services/orphan_check.py`, `services/maintenance/src/maintenance/services/orphans.py`, `docs/adr/0238-each-tables-orphan-check-deletes-the-residue-above-its-listing-floor.md`
-->

---

# A file that changed after its commit

<div class="cols">
<div>
<p class="filename">sjobod.committed_files, written with the commit</p>

```text
path   data/00000000011101110111001018cc….lance
size   2511
etag   5f5c02270b1147e606afe5a444fc38c1
```

<p class="filename">the pass, after the test flipped one byte</p>

```json
{"event": "committed_file_overwritten",
 "path": "data/00000000011101110111001018cc….lance",
 "recorded": {"size": 2511,
   "etag": "5f5c02270b1147e606afe5a444fc38c1"},
 "found":    {"size": 2511,
   "etag": "3de2a399c5f21321d66573153bcd8153"}}
```

</div>
<div>

```python
now = held.get(file.path)      # from a listing
if now == file.identity or (
        now is None and file.path not in named):
    continue
overwritten.append(file.path)
log.error("committed_file_overwritten", …)
```

A file that is gone is fine if no version left names it: a cleanup took it. If one does, it is reported too.

</div>
</div>

**The size is the same, so no reader would have noticed.** Lance takes a published file for immutable and stores no checksum of it. Anybody who may write to the table can put a new object over an old key, because a credential policy cannot refuse that. So Sjöbod finds it afterwards: alert `CommittedFileOverwritten`.

<p class="src">services/maintenance/src/maintenance/services/committed_files.py · check</p>

<!--
The object store has the older copy only if the bucket keeps versions, and those expire. That is why the alert does not wait before it fires.
Prevention would need If-None-Match on every put, and the stock Lance library sends it only for manifests. Requiring it would refuse every ordinary write.
The store's change event brings the table's pass forward; without it the daily pass finds the overwrite. It is one listing per pass and not one request per file. ADR 0184 still says a HEAD per recorded file; the code lists.
An append without an idempotency key records its files just after the commit. If that fails, CommittedFilesUnrecorded fires.

Sources: `services/maintenance/src/maintenance/services/committed_files.py`, `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`
-->

---

# The drift report

<div class="cols">
<div>
<p class="filename">the hourly audit, no bucket walk</p>

```json
{"counts": {"unreachable_namespaces": 0,
            "orphan_buckets": 0, "orphaned_trash": 0},
 "unavailable": [
   {"category": "ghost_tables",
    "reason": "fga:tuples: VendUndecided: the
      catalog's door could not be asked …"}, …],
 "skipped": [
   {"category": "unregistered_datasets",
    "reason": "this run walks no storage: …"}, …]}
```

<p class="filename">sjobod.drift_counts, after the daily scan</p>

```text
unregistered_datasets   1
absent_datasets         0
```

</div>
<div>
<table class="plain tight">
<tr><td><strong>category</strong></td><td><strong>means</strong></td></tr>
<tr><td><code>ghost_tables</code></td><td>grants for a table that is gone</td></tr>
<tr><td><code>ungoverned_tables</code></td><td>a table without its grants</td></tr>
<tr><td><code>unregistered_datasets</code></td><td>a dataset in a bucket that no name points to</td></tr>
<tr><td><code>absent_datasets</code></td><td>a name whose files are gone</td></tr>
<tr><td><code>orphan_buckets</code></td><td>a bucket no warehouse holds</td></tr>
</table>

Five of thirteen. They compare three things that no transaction joins: the store, Postgres and OpenFGA.

</div>
</div>

**"Not checked" is never written as 0.** Here the test left the catalog's door unreachable, and eight categories say so by name. The purge of the trash depends on it: it runs only after a scan that walked every bucket and found the stores in agreement.

<p class="src">services/maintenance/src/maintenance/services/reconcile.py · CATEGORIES; purge.py · report_is_clean</p>

<!--
The report repairs nothing by default. Rebuilding missing grants, revoking stray ones and sweeping leftovers are three switches in the chart, all off, each with a dry run first.
Of the thirteen, a finding in ghost_projects, ghost_warehouses, unreferenced_projects or orphan_buckets stops the purge. For the others a finding does not,
though most of them must at least have been checked.
Why so strict: the purge looks for live tables only in the buckets it knows. A live table in a bucket nobody registered could otherwise lose its files.
MaintenanceDriftRising fires when a category grows.

Sources: `services/maintenance/src/maintenance/services/reconcile.py`, `services/maintenance/src/maintenance/services/purge.py`, `services/maintenance/src/maintenance/services/drift_counts.py`
-->

---

# When something stops half way

<table class="plain tight">
<tr><td><strong>what happens</strong></td><td><strong>what the system does</strong></td><td><strong>what tells you</strong></td></tr>
<tr><td>a worker dies in a pass</td><td>its lease of 60 s runs out, and another worker gets the task; its hold ends within 15 min</td><td><code>MaintenanceTasksEnded</code>, if every delivery died</td></tr>
<tr><td>a worker loses the bus</td><td>with no answer it ends its own process before the lease runs out, so no second pass runs beside it</td><td>the pod restarts</td></tr>
<tr><td>the commit event is lost</td><td>the table's next scheduled pass finds the commit within 24 h</td><td>nothing: the pass is late</td></tr>
<tr><td>the store refuses a pass's reads</td><td>the failure is recorded, and the table is tried again in 15 min</td><td><code>MaintenanceDatasetsFailing</code></td></tr>
<tr><td>a pass takes over 30 min</td><td>counted; after 60 min the process ends</td><td><code>MaintenancePassesOverran</code></td></tr>
<tr><td>the catalog refuses the pass a credential</td><td>nothing is deleted from that table</td><td><code>MaintenanceTableParked</code></td></tr>
<tr><td>an orphan check cannot finish</td><td>it decides nothing and runs again</td><td><code>MaintenanceOrphanChecksFailing</code></td></tr>
<tr><td>nobody runs the due jobs</td><td>the table gets slower</td><td><strong>no alert</strong>: look at the due list</td></tr>
</table>

**A pass can be repeated at any point**, because it measures the table again and does not rely on what an earlier one had done. That is why a dead worker needs no recovery step of its own.

<p class="src">queue_worker.py · Worker; deploy/alerting/rules.yml · from the code, not provoked on a cluster</p>

<!--
A task that fails altogether is delivered again, at most 10 times, after a random delay that is at most 900 seconds. Then a worker ends it, MaintenanceTasksEnded fires, and the table is tried again a day later.
A table that has neither a schedule nor a task, such as a new one whose first event was lost, is queued by the hourly audit. If the audit itself stops, MaintenanceAuditNotCompleting fires.
A worker survives a short cut of the bus: only silence for nearly the whole lease ends it.
The claim in MAINTENANCE_CLAIMS covers one gap the lease leaves: an acknowledgement held up in the network and applied after the lease ran out.
Parked: maintenance lost its grant on the table, or the table's own state forbids the credential, for example a base path nobody approved.
Outages of Postgres, OpenFGA and the store are deck 12.

Sources: `services/maintenance/src/maintenance/services/queue_worker.py`, `deploy/alerting/rules.yml`, `services/maintenance/src/maintenance/services/audit.py`
-->

---

# What this does not do

<div class="cols">
<div>
<table class="plain">
<tr><td><strong>limit</strong></td><td><strong>so</strong></td></tr>
<tr><td>Nobody compacts for you</td><td>run <code>make maintain-due</code>, or your own client, on a schedule</td></tr>
<tr><td>A branch's fragments and indices are not on the due list</td><td>look after a long-lived branch yourself</td></tr>
<tr><td>Up to 19 old versions stay for as long as nothing more is written</td><td>ask for a run by hand if the space or the content matters</td></tr>
<tr><td>The trash is not emptied by default</td><td>set <code>trashPurge</code> after a clean scan</td></tr>
</table>
</div>
<div>
<p class="filename">delete old versions now, without the minimum of 20</p>

```http
POST /management/v1/table/{id}/maintenance/preview
POST /management/v1/table/{id}/maintenance/run
{"retain_versions": 1}
```

```json
{"ok": true, "old_versions_removed": 1, "bytes_removed": 2722}
```

**The third limit matters most for deck 9.** An old version can hold a deleted row. If only a few versions are old, the pass finds them, counts them, and leaves them, every day, with no alert.

</div>
</div>

A run by hand needs `can_drop`, not `can_maintain`: it deletes history. Two more limits: the numbers in this deck come from small tables on one machine, and the disk figures say nothing exact about an object store.

<p class="src">services/catalog · maintenance/preview, maintenance/run; chart/values.yaml, minVersionsToExpire</p>

<!--
The rule of 20 was checked: with 1 to 19 reclaimable versions a pass removed none, and with 20 it removed all 20.
The answer is captured, from deck 9's table. maintenance/run takes the same history hold as a pass, so a tag write meanwhile gets 409.
A run by hand still leaves tagged versions.

Sources: `chart/values.yaml`, `docs/OPERATORS.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
Likely ones.
Why not compact on a schedule inside the cluster? See the second slide: memory. A chart that ran your engine would also choose it for you.
Does compaction change row ids? Not the stable ones Sjöbod creates tables with; deck 3 has them.
Can two clients take the same job? Yes. Both work, one commits, the other gets the conflict and finds nothing left to do.
Can I keep every version of one table? Yes: set cleanup_enabled to false in its policy, or tag the versions you want.

Sources: `docs/MAINTENANCE-JOBS.md`
-->
