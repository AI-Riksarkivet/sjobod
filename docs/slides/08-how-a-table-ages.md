---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 8 of 13" -->

# How a table ages

## Each write makes it older, and two hands keep it in shape

<!--
Assumes deck 3: a version is a file that lists data files, and a tag or a branch points at a version.

The answers and rows were captured on 2026-12-27 from the catalog and from maintenance's own code, on a real Postgres 19
and a real OpenFGA. The object store and the bus were the test suite's stand-ins. The measurements are pylance 15.0.0 on
a local disk; each note says which.

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# Sjöbod cleans up, and your compute rewrites

![](assets/08-overview.svg)

<!--
The whole deck in one picture. Two hands keep a table in shape.

Maintenance is ours. It deletes old versions and files that nobody uses, and it writes the due list: which tables are
worth compacting, and which indices are behind.

Your compute does that work. It is anything that runs Python and holds a token: a cron job, a notebook, a workflow
engine. Its commits go through the catalog like every other commit.

Why not do it all? A compaction needs as much memory as the table asks for, and a maintenance pod is limited to 512 MiB.
Running it inside the catalog was turned down too: one large table could stop the service that answers everybody.

Sources: `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`, `docs/MAINTENANCE-JOBS.md`, `chart/values.yaml`
-->

---

# A hundred small appends leave a hundred files

![](assets/08-small.svg)

<!--
Lance never adds rows to a file that is already there. Each append writes a new file, and the version lists one more
fragment.

So the shape of a table comes from how it was written. A job that appends every minute makes 1,440 files a day. Nothing
is wrong with any of them, and the rows are the same as in the one large file on the left.

It is the reader who pays. The next slide shows how much.

Sources: `lance_docs/lance/guide/performance.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

# The same scan then takes 303 reads, not 4

![](assets/08-reads.svg)

Read requests for one scan of one column, 200,000 rows.

<!--
A scan of one column, over the same 200,000 rows each time. It costs about three read requests per file, whatever the
file holds.

The bytes hardly matter: 1.6 MB with one file, 2.0 with a hundred, 3.7 with five hundred. It is the number of round
trips that grows.

On this machine the times were 2.6, 12.5 and 70.9 milliseconds, the median of seven cold runs. That was a local disk,
where a request is almost free. On an object store each one is a trip over the network, though many run at once. We have
not measured that, so the slide counts requests.

Finding one row without an index costs the same: 8 reads in one file, 1,506 in five hundred. Measured on pylance 15.0.0,
2026-12-27.

Sources: `lance_docs/lance/guide/performance.md`
-->

---

# Version 4 names four small files

![](assets/08-compaction-1.svg)

<!--
Now the repair. Four appends made four versions and four data files. The newest version, 4, names all of them.

Remember from deck 3 that a version is only a list. Version 3 names a, b and c. The lines for it are left out here, but
they matter in a moment.

Sources: `lance_docs/lance/guide/read_and_write.md`
-->

---

# Compaction adds one large file and deletes nothing

![](assets/08-compaction-2.svg)

<!--
A compaction reads the four files, writes their rows into one new file, and commits a version that names only that one.
Readers of version 6 are fast again.

Nothing is deleted. Version 4 still names the four small files, and somebody may be reading it.

So storage grows first. In a table of 500 appends it went from 71.5 MB to 111.6 MB after the compaction, and to 55.0 MB
after the cleanup. Measured on pylance 15.0.0, 200,000 rows, a local disk.

And version 5? A compaction commits twice. The first commit only reserves numbers for the new fragments and changes no
row.

Sources: `lance_docs/lance/guide/read_and_write.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# The small files go with the versions that name them

![](assets/08-compaction-3.svg)

<!--
This is the other job, and it is Sjöbod's own. A cleanup deletes old versions, and with them each file that no remaining
version names.

So the two jobs do different things. Compaction makes reading cheap. Cleanup makes storage small. Neither replaces the
other: a cleanup without a compaction, on the table with 500 files, removed 16.4 MB of version files and not one data
file, because the newest version still named all 500.

If version 4 had a tag, it would stay, and a, b, c and d with it.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `lance_docs/lance/guide/read_and_write.md`
-->

---

# A pass measures the table and lists what is due

![](assets/08-due-1.svg)

<!--
What starts a pass? A commit. The catalog announces it, and maintenance holds a pass for that table five minutes later.
Commits that arrive while one is held start no second pass, so a burst makes one. Without commits a table is still
looked at every 24 hours.

The pass asks Lance's own planner whether a compaction would do anything. Sjöbod has no rule of its own for what a small
file is. For an index it counts the rows it does not cover yet.

The answer is one row per table in Postgres. This table had 24 fragments, 23 of them worth merging, and an index that
missed 2,300 rows.

A list entry is a measurement at one version. It reserves nothing, so two clients may take the same job. Both work, one
commits, and the other gets a conflict.

Sources: `services/maintenance/src/maintenance/services/due.py`, `services/maintenance/src/maintenance/services/arrival.py`, `services/maintenance/src/maintenance/services/table_pass.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# Your job does the work and commits through the catalog

![](assets/08-due-2.svg)

<!--
Your job asks GET /management/v1/maintenance/due, and sees the tables on which it holds can_maintain. Each job in the
answer is one of Lance's own calls with its options, so the client is short. scripts/maintain_due_tables.py is a working
one, and make maintain-due runs it.

The small files are still there. They go with their versions, as we just saw.

It opens the table through the catalog, never by its storage address. That is how it gets credentials for the files, and
how each commit comes to be judged. There is no door for "job done": the commit is the report. It wakes the next pass,
which measures again and takes the table off the list.

can_maintain is enough for this. Bob may compact and still not append a row. A new index is different: creating one
needs the right to write.

Sources: `scripts/maintain_due_tables.py`, `docs/MAINTENANCE-JOBS.md`, `services/catalog/src/catalog/api/v1/endpoints/maintenance.py`
-->

---

# The index update goes first, or two files remain

![](assets/08-order.svg)

<!--
The jobs of a table come in an order, and the order is part of the contract. Here is why.

Lance merges only fragments that the same index segments cover. Rows the index has not seen lie in fragments of another
kind, so they are never merged with the rest.

The drawing is simplified. Measured on pylance 15.0.0: 40 fragments, of which the index covered 32. With the index
updated first, the compaction left one fragment. The other way round it left two.

Some kinds of index, such as ZoneMap and BloomFilter, forget the rows that a compaction rewrote. For those the list
carries a third job, after the compaction.

Stop a table's jobs at the first one that fails, because each assumes that the ones before it ran.

Sources: `docs/MAINTENANCE-JOBS.md`, `services/maintenance/src/maintenance/services/due.py`
-->

---

# A compaction that loses a row is refused

![](assets/08-lost-row.svg)

<!--
A compaction replaces files, and a client of yours does it. What if the client has a bug?

Lance does not check. It commits a rewrite that loses rows or writes them twice; that was seen on pylance 13. So the
catalog reads both sides, the fragments that go and the fragments that come, and compares every live row. The lower line
on the slide is from its answer.

The values are compared too, and when each row was created and last changed. That costs a full read of both sides, in
the catalog, for every compaction.

This is what makes it safe to let somebody maintain a table who may not write to it.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/services/row_digests.py`
-->

---

# An append during a compaction does no harm

![](assets/08-conflict-1.svg)

<!--
Compactions take time, and writers do not wait for them. What happens to a write that lands in the middle?

An append adds a file that the compaction never looked at. Both stand: the next version names the merged file and e. We
saw this through the catalog: Bob had read version 26, Alice appended version 27, and Bob's compaction landed as 28 and
29.

A merge that only inserts rows behaves the same way.

Sources: `lance_docs/lance/format/table/transaction.md`, `docs/MAINTENANCE-JOBS.md`
-->

---

# A delete in the same files wins, and Bob starts over

![](assets/08-conflict-2.svg)

<!--
Alice deletes a row in b. Bob's merged file was written before that and still holds the row. If his commit landed, the
deleted row would be back.

So Lance refuses it: this Rewrite transaction was preempted by concurrent transaction Delete. Bob's work is lost. He
plans again on the new version, or waits for the next due list.

An update, a merge that matches rows, another compaction and an index update did the same, each on fragments that Bob
had read. A delete in a fragment he had not read let him through.

The other way round is kinder. When the compaction lands first, a delete or an update that was already under way can
still commit. So compaction gives way to writers.

The file Bob wrote is left behind, and no version names it. That story comes near the end. Measured on pylance 15.0.0.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# Versions older than seven days may go

![](assets/08-versions-1.svg)

<!--
Now the cleanup, which is ours. Which versions does it take?

A policy decides. Without one, a version is kept for 7 days. The policy can be set on the table, on a namespace above
it, or on the project, and the nearest one governs alone: its settings are not mixed with those above it. A policy can
also keep a number of versions, or keep every version for good with cleanup_enabled: false.

With both an age and a number, a version goes only when both allow it. The newest version always stays.

A shorter retention deletes history, so setting a policy asks for the right to drop the table.

Sources: `packages/lakehouse/src/lakehouse/records/maintenance_policies.py`, `services/maintenance/src/maintenance/services/expiry.py`, `services/catalog/src/catalog/api/authz/rungs.py`, `chart/values.yaml`
-->

---

# A tag or a branch keeps the version it points at

![](assets/08-versions-2.svg)

<!--
Two things hold a version beyond its age. A tag names it. A branch was cut from it, and still reads its files.

So a tag is how you keep the version you trained a model on, and it is also how storage stays full without anybody
noticing. The files of a tagged version stay with it.

By default Lance refuses the whole cleanup when it meets one old tagged version. A tag kept for years would then stop
every cleanup of that table, so Sjöbod switches that off and leaves only the tagged one.

A tag can only be removed by somebody who may drop the table, because taking it away can end the version.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `services/catalog/src/catalog/api/authz/rungs.py`, `services/maintenance/tests/test_retention_keeps_a_tagged_version.py`
-->

---

# A nine-day-old version may still be in use

![](assets/08-reader.svg)

<!--
This is easy to get wrong. Lance counts a version's age from its own commit. Version 8 was committed nine days ago, so
by a seven-day rule it is old.

But nobody wrote to the table in between, so it was the newest version until five minutes ago. A reader who opened the
table then is reading it now, and its files would vanish under them.

The catalog lends a reader credentials for 15 minutes. So Sjöbod adds a rule of its own: a version is kept until it has
been replaced for as long as a credential lives, whatever the policy says.

A reader who needs longer than that on one version should tag it.

Sources: `packages/lakehouse/src/lakehouse/lancekit/versions.py`, `chart/values.yaml`
-->

---

# With fewer than 20 old versions, a pass removes none

![](assets/08-twenty.svg)

<!--
Each cleanup needs a credential and a hold, and reads every version file. So a pass runs one only when at least 20
versions may go, counted for main and for each branch alone. The setting is minVersionsToExpire. We tried it: with 1 to 19 nothing was removed, and with 20 all 20
went.

On a busy table nobody notices. On a quiet one it matters. Say you delete a row and nobody writes again. The version
that still holds the row grows old, each daily pass counts it, and each pass leaves it. No alert tells you.

If the content matters, ask for a run yourself: POST maintenance/run on the table, with can_drop. It has no such
minimum. The verification of an erasure has none either. That is deck 9.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `services/maintenance/src/maintenance/services/table_pass.py`, `services/catalog/src/catalog/services/maintenance.py`, `services/catalog/src/catalog/services/erasure.py`, `chart/values.yaml`
-->

---

# A cleanup reads the tags once, at its start

![](assets/08-race-1.svg)

<!--
Now a race, in four frames. Lance reads the tags and branches when a cleanup begins, and works from that list until it
is done.

At this moment there is no tag, so versions 1 to 4 may all go.

Sources: `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`, `services/maintenance/src/maintenance/services/expiry.py`
-->

---

# Alice tags version 3 a moment later

![](assets/08-race-2.svg)

<!--
Alice writes a tag. Version 3 is there, so her request succeeds.

The cleanup does not see it. Its list still says none, and nothing in Lance puts the
two in order. Both sides have done what they should so far.

Sources: `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`
-->

---

# Version 3 is deleted, and the tag points at nothing

![](assets/08-race-3.svg)

<!--
The cleanup deletes version 3. Alice holds an answer that says her version is kept, and it is gone.

This is not rare when the two meet. We tagged a version within 12 milliseconds of the start of a cleanup, 60 times. In
24 the tag pointed at nothing. In the other 36 the version was gone before the tag, and Lance refused it, which is fine.
A second round of 60 gave 16. That was pylance 15.0.0 on a local disk, 2026-12-29.

A branch fares the same. On pylance 13 it could not be read in 9 of 60.

Sources: `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`
-->

---

# With a hold in Postgres, the tag has to wait

![](assets/08-race-4.svg)

<!--
Lance has no lock for this, but every tag goes through the catalog, so the catalog can supply one. A client's credential
cannot write tags directly.

Before it deletes, the cleanup writes a row that says: a reclaim holds this table's history. Alice's request finds it
and gets 409, code 14. When she tries again, the version is either there and gets its tag, or gone and the answer says
so.

It works in both directions: a pass that meets a tag being written skips the table and comes back in 15 minutes.

If the holder dies, the row expires 15 minutes after it was last renewed. A live one renews it every five. One that
could not renew it stops before the next step that deletes.

Two cleanups may overlap, and so may two tags. Only the two kinds exclude each other.

Sources: `packages/lakehouse/src/lakehouse/records/history_holds.py`, `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`, `services/catalog/src/catalog/services/tables/refs.py`
-->

---

# A drop takes the name away and leaves the files

![](assets/08-trash-1.svg)

<!--
From tidying to ending. A drop does not touch a file. It takes the name away and marks the table's row in Postgres with
dropped_at and deadline.

The name is free at once, so somebody can create a new table under it. The grants stay on the dropped one, and so do its
tags and versions.

The grace is 7 days in the chart, and a warehouse may set its own, or none. A drop with purge=true skips the trash.

A table that is protected is not dropped at all unless the request says force.

Sources: `packages/lakehouse/src/lakehouse/records/trash.py`, `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `chart/values.yaml`
-->

---

# Until the deadline, an undrop gives it all back

![](assets/08-trash-2.svg)

<!--
An undrop registers the same files under the same name. Data, versions and grants come back as they were, because none
of them had gone anywhere.

It is refused with 409 if another table has taken the name meanwhile. And if several tables were dropped under that
name, the caller has to say which one, by its uuid.

One SQL statement both checks the deadline and claims the row, so an undrop and the end of the grace cannot both win. A
request that dies half way leaves its step in the row, and the catalog finishes it. That is deck 10.

Sources: `services/catalog/src/catalog/api/v1/endpoints/tables.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# After the deadline the drop is final

![](assets/08-trash-3.svg)

<!--
Look at the files: they are still there. The undrop is refused all the same. The clock decides, and it is the database's
clock, so every part of the system agrees.

After the deadline, maintenance has the catalog revoke the table's grants. Deleting the bytes is a separate step, a
daily purge, and it is off by default: trashPurge in the chart.

It is strict when it is on. It runs only after a daily scan that walked every bucket and could account for every
project, warehouse and bucket it met. A live table in a bucket that nobody registered could otherwise lose its files.

Sources: `services/catalog/src/catalog/services/trash_doors.py`, `services/maintenance/src/maintenance/services/trash_task.py`, `services/maintenance/src/maintenance/services/trash_release.py`, `services/maintenance/src/maintenance/services/purge.py`, `chart/values.yaml`
-->

---

# One file here belongs to no version

![](assets/08-stray.svg)

<!--
The last kind of rubbish. Version 3 names a, b and c. File d lies in the bucket too, and no version names it.

Bob's lost compaction left one. So does any writer that dies between its files and its commit.

It is never wrong data, since no reader can find it. It only takes space. So why not delete it now?

Sources: `services/maintenance/src/maintenance/services/orphans.py`, `lance_docs/lance/guide/read_and_write.md`
-->

---

# Its writer may be dead, or about to commit

![](assets/08-alike.svg)

<!--
Because these two look exactly the same from outside. A writer puts its files first and commits last. In between, each
good write looks like rubbish.

Delete d on the left, and you have tidied up. Delete it on the right, and a minute later there is a version that names a
file which is gone.

No list in the store says which it is, and the writer may be a client we know nothing about.

Sources: `lance_docs/lance/guide/read_and_write.md`, `services/maintenance/src/maintenance/services/orphan_check.py`
-->

---

# Only its age decides: seven days

![](assets/08-age.svg)

<!--
So we wait. After seven days we take it that no write is still under way. The rule is Lance's own, and Sjöbod follows
it. Age is counted by the store's clock, so a pod whose clock is wrong deletes nothing too early.

Who deletes them? Lance's cleanup takes every such file, of any kind, even when no version goes. Tried on pylance
15.0.0 with files of 1, 6.9, 7.1 and 20 days, on a local disk. But a pass runs that cleanup only when 20 versions may go.

So there is a second job for each table, the orphan check. It deletes transaction and deletion files, and leaves data
files to the cleanup. It comes back after a day while one of its files is left, and otherwise doubles its interval, up
to 30 days.

On a quiet table a data file such as d therefore stays, like the 19 versions. POST maintenance/run takes it too.

The check leaves some tables alone: those with branches, very long histories or features it does not know. There a
listing cannot prove that a file is unused.

A write that really takes more than seven days before it commits would lose its files.

Sources: `lance_docs/lance/guide/read_and_write.md`, `services/maintenance/src/maintenance/services/expiry.py`, `services/maintenance/src/maintenance/services/orphan_check.py`, `docs/adr/0238-each-tables-orphan-check-deletes-the-residue-above-its-listing-floor.md`, `chart/values.yaml`
-->

---

# What nobody does for you

![](assets/08-limits.svg)

<!--
Jobs that nobody runs. The due list shows them and nothing fixes them. The table gets slower, and no alert fires. Put a
client on a schedule.

Up to 19 old versions stay on a table that nobody writes to, and so does a data file that no version names. Ask for a
run by hand if the content matters.

The due list measures main only. A branch that lives long needs somebody to look after its files. Its old versions are
cleaned up like those of main.

Expired trash keeps its bytes until somebody switches the purge on, after a clean scan.

One more, for questions: a file that a writer overwrites in place is found after the fact, by its etag, and not
prevented. The alert is CommittedFileOverwritten.

Sources: `docs/MAINTENANCE-JOBS.md`, `chart/values.yaml`, `services/maintenance/src/maintenance/services/committed_files.py`, `deploy/alerting/rules.yml`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
Likely ones.

Does a compaction change row ids? Not the stable ones that Sjöbod creates tables with. Deck 3 has them.

Can I keep every version of one table? Yes: cleanup_enabled: false in its policy. Then its unused files stay as well.

What if a worker dies in a pass? Its lease of 60 seconds runs out and another worker takes the table. A pass measures
anew each time, so it can be repeated.

Can I see what a cleanup would take? Yes: POST maintenance/preview, with the same body as maintenance/run.

Sources: `docs/MAINTENANCE-JOBS.md`, `services/maintenance/src/maintenance/services/queue_worker.py`, `services/catalog/src/catalog/api/v1/endpoints/maintenance.py`
-->
