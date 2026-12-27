---
marp: true
theme: sjobod
paginate: false
lang: en
title: "How a table ages"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 8 of 13" -->

# How a table ages

## Sjöbod decides what is due and cleans up; your compute does the heavy jobs

<!--
What happens to a table after it is written, and who looks after it. The listener knows deck 1, and from deck 3 what a
version, a fragment, a tag and a branch are.

The measurements were taken on 2026-12-27 with pylance 15.0.0 on a local disk. The requests and answers were captured
the same day from the catalog itself, with a real Postgres and a real OpenFGA behind it and a stand-in object store. The
passes of maintenance ran as its own code runs them, started by hand and not by the queue.

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/FLOW.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# Every write leaves something behind

![w:1040](assets/08-leftovers.svg)

**Nothing is wrong with the table; it is only getting older.** A write never changes an old file, so each one adds a little to read past and a little to keep.

<!--
A data file and its rows are a fragment in Lance's words. An index is a ready-made answer to "which rows have this
value"; it holds the rows that were there when it was built or last updated. Lance still finds the others, by reading them.

Sources: `lance_docs/lance/guide/performance.md`, `lance_docs/lance/guide/read_and_write.md`
-->

---

# What it costs to do nothing

<table class="plain">
<tr><td><strong>the same 200 000 rows</strong></td><td><strong>written 500 times</strong></td><td><strong>after the two jobs</strong></td></tr>
<tr><td>data files</td><td>500</td><td>1</td></tr>
<tr><td>reads to fetch one column</td><td>1 503</td><td>6</td></tr>
<tr><td>reads to find one row by its id</td><td>1 507</td><td>19</td></tr>
<tr><td>bytes read to find that row</td><td>5.4 MB</td><td>0.08 MB</td></tr>
</table>

<table class="plain">
<tr><td><strong>another table, every row updated 20 times</strong></td><td><strong>all versions kept</strong></td><td><strong>old ones removed</strong></td></tr>
<tr><td>bytes in the store</td><td>1 121 MB</td><td>53 MB</td></tr>
</table>

**On an object store, each of these reads is a request.** The rows are the same; what grows is the number of times you have to ask.

<!--
Measured on a table of an id, a station, a length in seconds and 64 numbers a row, with an index on the id built after
the first of 500 appends of 400 rows. "The two jobs" are an index update and a compaction. Reads are what Lance itself
counted (`io_stats_incremental`), with its caches empty. The time went from 46 ms to 3 ms for the column and from 49 ms to 3 ms for the row, on a
local disk where a read costs almost nothing.

One update rewrites the rows it touches into new files. The old files stay for as long as an old version names them.

Sources: `lance_docs/lance/guide/performance.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

# Two kinds of work

![w:1040](assets/08-two-kinds.svg)

**Deleting needs a judge; writing again needs a machine.** Sjöbod does the first kind by itself. For the second it gives you a list.

<!--
Deleting is a decision: is there a policy, a tag, a clone, a reader that still needs this? The catalog has those answers.
Compaction reads and writes the whole of the small files, so its size is the size of your data.

Sources: `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `services/maintenance/src/maintenance/services/table_pass.py`
-->

---

# Why Sjöbod builds nothing itself

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>The size is yours</td><td>One table needs a laptop, the next one forty machines. You already choose that for your pipelines.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-server.svg" alt=""></td><td>No engine to depend on</td><td>A job is a few lines with the ordinary Lance library, under any scheduler.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>You know when</td><td>At night, after the last load, or never for a table nobody reads.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>The same checks</td><td>The job commits through the catalog, like any other write.</td></tr>
</table>

**Asked to build an index, the catalog answers no.** It says where to do it instead.

<!--
The answer to CreateTableScalarIndex, captured, status 406:
"the catalog builds no index. Build it on your own compute: open the table through this catalog and call pylance's
create_index or create_scalar_index; the commit goes through version/create, which judges it"

The price is honest to name: a table that nobody runs the jobs for keeps its small files. It stays correct, and it gets slower.

Sources: `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# A commit starts it

![w:1010](assets/08-starts.svg)

**Nobody has to plan it.** A table that changes is looked at soon after, and one that does not is looked at once a day.

<!--
The five minutes are `maintenance.queue.commitPassDelaySeconds` (300), counted from the first write of a burst. The
daily look is `maintenance.queue.recheckHours` (24).

If an event is lost, the daily visit still comes: it is a schedule of the table's own and does not depend on the event.

Sources: `services/maintenance/src/maintenance/services/arrival.py`, `services/maintenance/src/maintenance/services/queue.py`, `chart/values.yaml`
-->

---

# One queue, one table at a time

![w:1040](assets/08-queue.svg)

**A busy table does not crowd out a quiet one.** Its writes share one task, and two workers never clean the same table at once.

<!--
The queue is a stream on NATS JetStream with one message kept for each table. The chart runs two workers
(`maintenance.worker.replicas`).

A worker says every 20 seconds that it is still at work. If it dies, its task goes to another after a minute. A task that
fails ten times is set aside, and an alert says so. A pass that runs for half an hour raises an
alert, and after an hour its worker stops and the task is handed out again.

Sources: `services/maintenance/src/maintenance/services/queue.py`, `services/maintenance/src/maintenance/services/queue_wire.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`, `chart/values.yaml`
-->

---

# What one pass does

![w:1000](assets/08-pass.svg)

**A pass looks first and deletes second.** It never rewrites a data file and never makes a new version of the table.

<!--
Step 1 is asked only when a look with maintenance's own reading right finds something that could be deleted. Most visits
to a quiet table end without a key.

One thing makes a version during a pass: if a table still carries Lance's own cleanup setting, the pass asks the catalog
to remove it, and the catalog commits that.

Sources: `services/maintenance/src/maintenance/services/table_pass.py`, `services/maintenance/src/maintenance/services/expiry.py`
-->

---

# What is due, and why

<p class="filename">GET /management/v1/maintenance/due, asked by Bob</p>

```json
{"table": "research$bronze$recordings", "version": 74,
 "compaction": {"fragments": 73, "candidate_fragments": 72, "tasks": 1, …},
 "indices": [{"name": "id_idx", "index_type": "BTree",
              "unindexed_rows": 7200, "segments": 1}],
 "jobs": [{"operation": "optimize_indices", "options": {"index_names": ["id_idx"]}, …},
          {"operation": "compact", "options": {}, …}],
 "policy": "research$bronze$recordings", …}
```

**The entry says what is wrong and what to run.** 73 files that could be one, and 7 200 rows the index has never seen.

<!--
Captured. Left out with …: the table's id, when it was measured, the target size, and the table's name repeated in each job.

Bob sees this table because he may maintain it (`can_maintain`). The list holds nobody else's tables, and shows no names
of others. Lance's own planner decides whether a compaction is worth it, so the list and the job agree.

Sources: `services/maintenance/src/maintenance/services/due.py`, `docs/MAINTENANCE-JOBS.md`
-->

---

# The order matters

![w:1040](assets/08-order.svg)

**A compaction only joins files that the same index covers.** So the index goes first, and the list is written in that order.

<!--
Measured with pylance 15.0.0: 32 files of 100 rows, an index, then 8 files more. Index first gave 1 file, compact first
gave 2.

A few kinds of index lose the rows a compaction moves (ZoneMap, BloomFilter, Fm, Json, RTree). For those the list ends
with one more index update, so it reads index, compact, index.

If a job fails, stop there: each job assumes that the ones before it ran.

Sources: `docs/MAINTENANCE-JOBS.md`, `services/maintenance/src/maintenance/services/due.py`
-->

---

# Run it on your own compute

<p class="filename">the two jobs of that entry</p>

```python
def opened():
    return lance.dataset(namespace_client=catalog, table_id=["research", "bronze", "recordings"])

opened().optimize.optimize_indices(index_names=["id_idx"])

table = opened()
plan = Compaction.plan(table, {})
Compaction.commit(table, [task.execute(table) for task in plan.tasks])
```

**It is the ordinary Lance library, opened through the catalog.** Each `task` can run on a machine of its own; one of them commits.

<!--
`catalog` is `lance_namespace.connect("rest", …)` with Bob's token. These calls were run against the catalog as
dex~bob, who may read and maintain the table and may not write to it: 73 files became 1, and the entry left the list.

Never open the table by its address in the store for this: such a commit goes past the catalog, and the store refuses it.

A working example that reads the list and runs every job is `scripts/maintain_due_tables.py` (`make maintain-due` in
development).

Sources: `docs/MAINTENANCE-JOBS.md`, `scripts/maintain_due_tables.py`
-->

---

# Policies: who decides what is kept

<table class="plain">
<tr><td><strong>a policy can say</strong></td><td><strong>if nobody says it</strong></td></tr>
<tr><td>how many days an old version is kept</td><td>7 days</td></tr>
<tr><td>how many versions are kept</td><td>no count, only the days</td></tr>
<tr><td>keep everything, delete nothing</td><td>off</td></tr>
<tr><td>do not list compaction, or index updates</td><td>both are listed</td></tr>
<tr><td>how many rows a file should hold</td><td>Lance decides</td></tr>
<tr><td>at least this many hours between two passes</td><td>no limit</td></tr>
</table>

**One policy governs a table: the nearest one.** Its own, or else its namespace's, or else its project's. Two policies are never mixed.

<!--
"Never mixed" surprises people: a table policy that sets only the number of versions does not take the days from the
project. It takes the platform's default, or for a count alone, no limit in days.

It also means that the owner of a table can set a policy that wins over one above it that keeps everything. Setting a
table's policy needs `can_drop`. Bob, who may only maintain, was answered 403.

Sources: `packages/lakehouse/src/lakehouse/records/maintenance_policies.py`, `services/catalog/src/catalog/schemas.py`, `chart/values.yaml`
-->

---

# Reclaiming old versions

![w:1040](assets/08-reclaim.svg)

**A tag is how you say "keep this one".** The others go once they are old enough and at least 20 can go together. The newest never does.

<!--
The picture shows the default of seven days. A version also stays while a key that was given out when it was the current one
still works, 15 minutes at most: somebody may be reading it.

The 20 is `maintenance.minVersionsToExpire`, counted on main and on each branch apart, so that a pass is worth its requests; the picture shows only two of them. No
amount of time makes up for it: a table with 19 old versions keeps them until one more joins, or until somebody who may
drop the table asks for a cleanup (`POST /management/v1/table/{id}/maintenance/run`).

Once a version is gone it cannot be opened again. Tag what a report or a model was made from.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `chart/values.yaml`, `lance_docs/lance/guide/tags_and_branches.md`
-->

---

# Only one of them cleans

![w:1040](assets/08-one-reclaimer.svg)

**Lance can clean up as part of a commit, and here it may not.** The writer who triggers it knows nothing of your policy.

<!--
The setting is `lance.auto_cleanup.*` in the table's own configuration. The catalog refuses a commit that turns it on, and
the pass has it removed from a table that arrives with it, such as one registered from elsewhere.

Lance's cleanup respects tags. What it cannot know is a policy that keeps everything, or a key that was given out and may
still be reading an old version.

Sources: `docs/adr/0102-the-sweep-is-the-one-reclaimer-lance-s-commit-path-auto.md`, `packages/lakehouse/src/lakehouse/lancekit/auto_cleanup.py`
-->

---

# A drop is not the end

![w:1010](assets/08-trash.svg)

**You have seven days to change your mind.** After that nobody can bring the table back, and the bytes may still be there.

<!--
Seven days is `catalog.trashGraceDays`; a warehouse can set its own number, or none at all, which makes a drop final at
once. A drop can also ask for the bytes to go at once.

Step 5 is the point people miss. `maintenance.trashPurge` is off as shipped, so the store keeps the bytes of
dropped tables until your platform turns it on. It is off because a deletion on that scale should be somebody's choice. When on, it
also waits for a scan that found nothing it could not explain.

Sources: `packages/lakehouse/src/lakehouse/records/trash.py`, `services/maintenance/src/maintenance/services/audit.py`, `chart/values.yaml`
-->

---

# A deleted branch waits too

![w:1040](assets/08-branch.svg)

**Deleting a branch hides it first.** A branch can hold weeks of somebody's work, so it gets the same time to come back as a table.

<!--
Captured when somebody tried to use the name again, status 409:
"a deleted branch 'relabel' is kept until 2027-01-03T…: restore it at branches/restore, or create the name after that"

Restoring needs `can_drop`, and answered {"restored": ["relabel"]}. The delete can also be told to destroy at once.

While it is hidden, the version it was cut from is kept with a tag of the catalog's.

Sources: `docs/adr/0229-a-deleted-branch-is-hidden-whole-until-its-deadline.md`, `chart/values.yaml`
-->

---

# A clone holds its source by a tag

![w:1040](assets/08-clone.svg)

**A shallow clone is a table that borrows another table's files.** The source does not know, so the catalog ties a tag to the version that is read.

<!--
Lance writes nothing in the source when it is cloned. Without the tag, version 42 would grow old and be removed, and the
clone would break weeks later.

The tag is made when the clone is registered with the catalog, and removed when the clone ends. A clone
that was never registered is not known, and nothing holds its source.

The version numbers are only an example.

Sources: `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`, `packages/lakehouse/src/lakehouse/records/clone_sources.py`
-->

---

# Files that no version names

![w:1040](assets/08-orphans.svg)

**A writer that dies halfway leaves files nobody will ever read.** They are deleted once they are seven days old, and never on a guess.

<!--
Lance's own cleanup removes most of them, whenever a pass has old versions to remove. It does not look at some transaction and deletion files, and those would stay for
ever. A task of its own for each table finds them, first after a day, then after two, four, and so on up to 30 days.

If any file of the table cannot be judged, the check deletes nothing. It also leaves alone a table with branches, and one
whose policy keeps everything.

Sources: `services/maintenance/src/maintenance/services/orphan_check.py`, `services/maintenance/src/maintenance/services/orphans.py`, `docs/adr/0238-each-tables-orphan-check-deletes-the-residue-above-its-listing-floor.md`
-->

---

# Files changed behind our back

![w:1040](assets/08-overwritten.svg)

**A committed file must never change.** The store cannot promise that alone, so the catalog writes down what each commit added and every pass looks again.

<!--
A key to write into a table's folder can also write over a file that is there. Lance reads a file of the same size without
noticing.

Fingerprint here is the store's own ETag. The alert is `CommittedFileOverwritten`. This detects, and does not prevent: the
file is put back from the store's older copy, if your store keeps older copies.

A registered table's files from before it was registered are not on record.

Sources: `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `services/maintenance/src/maintenance/services/committed_files.py`, `deploy/alerting/rules.yml`
-->

---

# Maintenance has no key either

![w:1040](assets/08-no-key.svg)

**The part that deletes asks permission like everybody else.** Its own identity can read the store, and nothing more.

<!--
In the store's own words the key holds GetObject and DeleteObject for one table. It has no PutObject, so it cannot fake a
file, and it may not delete under the folder where tags live.

If the catalog is away, maintenance deletes nothing.

Sources: `docs/adr/0197-maintenance-writes-only-under-a-vend-and-no-workload-holds-a-store-key.md`, `services/maintenance/src/maintenance/services/credentials.py`, `services/catalog/src/catalog/core/vending.py`
-->

---

# Two rounds besides the tables

<table class="plain">
<tr><td></td><td></td><td><strong>every hour: the audit</strong></td><td><strong>every night: the scan</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-compare.svg" alt=""></td><td>compares</td><td>the catalog's records and the rights</td><td>the same, and the files in the store</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-activity.svg" alt=""></td><td>costs</td><td>no walk through a bucket</td><td>a walk through every bucket</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>finishes</td><td>drops past their deadline, tables that lost their schedule</td><td>the bytes of old drops, if switched on</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-help.svg" alt=""></td><td>a difference it finds</td><td colspan="2">is reported; repairing it is off until you turn it on</td></tr>
</table>

**A pass looks at one table. These look for what no table would tell.** A folder nobody owns, or a right to a table that is gone.

<!--
The audit runs at the full hour (`maintenance.queue.auditSchedule`), the scan at 00:30 UTC (`scanSchedule`). The
repairs are `driftRepair`, `tupleRebuild` and `tombstoneSweep`, all off as shipped.

Sources: `services/maintenance/src/maintenance/services/audit.py`, `services/maintenance/src/maintenance/services/reconcile.py`, `chart/values.yaml`
-->

---

# Follow one table for a week

![w:1040](assets/08-week.svg)

**Two short jobs a week keep it young.** The versions are cleaned without you; the files and the index wait for your jobs.

<!--
Real numbers from recordings: 24 writes of 100 rows a day, a policy that keeps 24 versions, one pass at the end of each day, and Bob's
two jobs on day 3 and day 6. The week was run in half a minute, one day after the other, and each pass was told that
an hour had gone by since the last write, so that no key was still in use.

Day 1: 26 versions stay, since only two could go and a pass waits for 20.
Day 3: 27 versions and not 24, since the jobs themselves made three.
Day 7: 24 writes behind again, and that is fine. Nothing here has to be at zero.

Sources: `services/maintenance/src/maintenance/services/table_pass.py`, `docs/MAINTENANCE-JOBS.md`
-->

---

# What this does not do

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-workflow.svg" alt=""></td><td>It does not compact</td><td>If nobody runs the listed jobs, the table keeps its small files.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-branch.svg" alt=""></td><td>It does not list branches</td><td>Old versions on a branch are removed; its small files are for you to notice.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>It does not empty the trash as shipped</td><td>The bytes of a dropped table stay until your platform turns that on.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>It does not clear the last few</td><td>Fewer than 20 old versions stay, however old, until more join them or you ask.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>It is not a backup</td><td>A removed version is gone, and a lost bucket is your store's to restore.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>It cannot stop an overwrite</td><td>It notices one afterwards.</td></tr>
</table>

**Look at the list now and then.** An empty list means that nothing is due on the tables you maintain.

<!--
An empty page is not an empty list: read on while the answer carries a `page_token`.

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/DURABILITY.md`, `chart/values.yaml`
-->

---

<!-- _class: lead -->

# Any questions?
