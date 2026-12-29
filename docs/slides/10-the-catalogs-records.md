---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 10 of 13" -->

# The catalog's records

## One statement is the judgement, and somebody finishes what a request left

<!--
Assumes deck 4 (what the catalog is) and deck 5 (what happens around a commit).

Rows, answers and the order of events were captured on 2026-12-29 from the catalog's own code on a real Postgres 19 and a real OpenFGA. Where
another day is meant, the note says so. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker).
Long names and ids are shortened on the slides with an ellipsis.
-->

---

# Versions are files, and what was decided about a table is a row

![](assets/10-overview.svg)

<!--
Two places. The object store holds the table's versions, and __manifest, which is a Lance table too and says which name is which table. A commit is
one conditional write there, and no row takes part in deciding it.

Postgres holds what somebody decided about the table: is it protected, is it in the trash, where does it lie, which contract does it have.

Why not all of it in the store? An object store changes one object at a time. That is enough to commit a version. "No two tables share a place" is a
rule about two records, and that takes a transaction.

The row also has a copy of the name, for search and listing. While a rename is under way the two can differ, and then __manifest is right.

There are 37 tables in the schema sjobod at revision 0050, Alembic's own included.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `packages/lakehouse/src/lakehouse/records/governed_objects.py`
-->

---

# Delete the row, and thirteen kinds of record go with it

![](assets/10-children.svg)

<!--
Thirteen kinds of record point at the table's row in governed_objects by its uuid, with ON DELETE CASCADE. So one DELETE takes them all, and no
cleanup job can forget one. A rename changes no uuid, so contract and labels stay where they are.

A drop does not delete the row. That comes after the grace period, when the files are gone too.

The two on the right have no such link, on purpose. Provenance must still answer "what was made from it". An erasure obligation is the record of
a person's request, and has to outlive the table it was about.

A maintenance policy and the list of foreign places a table may read have no link either. When a dropped table ends, the catalog's code deletes those
itself.

The thirteen: cadence_stamps, commit_authors, commit_marks, commit_pending, commit_turns, committed_files, contracts, data_directories,
hidden_branches, history_holds, labels, maintenance_due, maintenance_outcomes. Read from pg_constraint at revision 0050.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/catalog/src/catalog/core/rows.py`, `services/catalog/src/catalog/services/object_endings.py`
-->

---

# Suppose a drop looked first, and changed the row after

![](assets/10-two-steps-1.svg)

<!--
This is the mistake, not what the catalog does. Bob's request asks whether the table is protected. It is not. Now the request holds an answer, and
an answer grows old. The change comes in a second statement, and nothing keeps the row still between the two.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# Alice protects the table in between, and it is dropped anyway

![](assets/10-two-steps-2.svg)

<!--
Alice got her 200, Bob got his 200, and the table is protected and in the trash. No code did anything wrong when read by itself. The fault lies in the
gap between the two statements, and with two replicas of the catalog the gap is always there.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# So the question stands inside the change

![](assets/10-one-step-1.svg)

<!--
One UPDATE. Its WHERE holds every condition the drop has: the name is still the one Bob used, nobody is in the middle of a step, the table is not in
the trash, it is not protected, and the revision is the one that was judged.

Alice is a moment earlier here, and her transaction is still open. Postgres lets one of them change a row at a time, so Bob's statement waits. Nobody
had to ask for a lock.

```sql
UPDATE sjobod.governed_objects AS o SET dropped_at = now(), owed_step = 'drop', …
 WHERE o.object_uuid = asked.object_uuid AND o.name = asked.dropped_as
   AND o.owed_step IS NULL AND o.dropped_at IS NULL AND o.protected IS false
   AND (asked.revision IS NULL OR o.revision = asked.revision)
RETURNING o.object_uuid
```

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# When Alice is done, Postgres asks Bob's question again

![](assets/10-one-step-2.svg)

<!--
Bob's WHERE was true when his statement began and false when it could act. Postgres tests it again on the row as Alice left it, so it changes 0 rows. The
catalog sees that one row is missing, looks up why, and answers 409: the table is protected against deletion.

Captured on 2026-12-27 with two connections: Bob's statement began 12 ms after Alice's and returned 0.5 ms after her COMMIT, 251 ms later. Had she
rolled back, it would have dropped the table.

A cascade works the same way with up to 1,000 tables in a statement. It counts the rows that come back, and rolls everything back when one is missing.

force=true overrides the protection and no other condition.

The second look is at the locked row only. A rule about other rows gets none, and that is the next problem.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# A purge empties a whole folder, so no table may lie in another's

![](assets/10-inside.svg)

<!--
A client may register a dataset that lies where it likes in the warehouse. Alice has a table at research/imports/audio. Bob wants to register one at
audio/part-1. When Alice's table is dropped and its grace period is over, everything under its place is to be deleted, and Bob's files are under it.

Maintenance looks once more before it deletes, and refuses while a live table lies in the place. That saves Bob's files, but then Alice's would never go.
So the catalog refuses the second table from the start.

Two tables at exactly the same path are easy to refuse: a unique index on claimed_path does it. "Beneath" is something a unique index cannot say.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/maintenance/src/maintenance/services/purge.py`
-->

---

# A claim locks its own folder alone, and shares those above

![](assets/10-locks.svg)

<!--
These are advisory locks: a lock on a number the program chooses, here a hash of the path. Postgres gives it no meaning of its own.

Alice claims research/imports/audio. She takes that key alone, and research and research/imports shared. Bob claims a folder beneath hers, so audio is one of
the folders above his, and he needs it shared. That is the key they meet on, and he waits. Erin claims text beside it, shares both folders above, and is
done at once.

All keys are taken in one statement and in one order, so two claims cannot deadlock. A claim that waits longer than 10 seconds gives up with 409.

In the capture Erin was done 7 ms after she began, while Alice held her transaction open for 300 ms.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `services/catalog/src/catalog/services/row_locks.py`
-->

---

# Bob waited, looks again, and finds Alice's row

![](assets/10-found.svg)

<!--
The locks only put the claims in line. What refuses Bob is a search, in a statement of its own after the locks. In READ COMMITTED each statement
sees what was committed before it began, so this one sees the row he waited for. In one statement with the locks, it would see the table as it was
before the wait.

"Beneath p" is a range in the index: path >= 'p/' AND path < 'p0', since 0 is the character after the slash.

The unique index holds whatever code sends the row. This rule holds only for code that comes through this function, and every writer of a place in the
catalog does.

The answer does not say whose table it is, since Bob may have no right to know of it. The catalog's log has the name. In the capture the refusal came
3 ms after Alice's commit.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `services/catalog/src/catalog/services/table_bases.py`
-->

---

# A drop has two systems to change, and no transaction spans them

![](assets/10-drop-1.svg)

<!--
The row says that the table is in the trash. __manifest says that the name exists. One is in Postgres and the other in the object store, and neither can
take part in the other's transaction. Whichever comes first, the process can die before the second.

Sources: `services/catalog/src/catalog/services/tables/retirement.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# The row says first what is owed, and then the request dies

![](assets/10-drop-2.svg)

<!--
The same UPDATE that marks the table as dropped also writes owed_step = drop, with the request's id and the time. From here on the drop is decided.

While a step is owed, nobody else may act on the table. Describe and a second drop answer 409, "the drop of table research$silver$segments is
unfinished; the catalog settles it within about 15 minutes, so retry then". An undrop is told that the drop is still settling.

The person who sent the drop got a 500 or silence. The drop stands all the same.

In the capture the request was stopped by raising an error that no code handles right after the mark. No process was killed.

Sources: `services/catalog/src/catalog/services/trashing.py`, `services/catalog/src/catalog/services/table_claims.py`
-->

---

# A timer finds the owed step and takes the name out

![](assets/10-drop-3.svg)

<!--
The timer catalog-owed-steps runs every 30 seconds. It asks for rows with a step owed for more than 15 minutes, looks in the store at what is still
missing, and does that.

A table's drop is always completed and never taken back. The event about it was stored in the transaction that marked the row, so others may
have been told already. One direction is also easier to get right than two.

A namespace is the exception. If somebody made a table in it meanwhile, it cannot be dropped, so the timer withdraws the drop and the namespace stands.
Tables already taken out stay in the trash.

An undrop that stopped is finished if the name is back, and withdrawn otherwise.

Sources: `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# Nothing is owed any more, and the drop is done

![](assets/10-drop-4.svg)

<!--
The row is still there, and so are the files: the table is in the trash for its grace period, seven days in this warehouse. An undrop now answers 200, and the table
is back with the protection and contract it had.

The deadline was written into the row at the drop, by the database's clock. A later change of the grace period does not move it.

What happens when the deadline passes is deck 8.

Sources: `services/catalog/src/catalog/services/trashing.py`, `services/catalog/src/catalog/api/owed_steps.py`
-->

---

# A rename that dies halfway leaves the table with no name

![](assets/10-rename-1.svg)

<!--
Lance's directory namespace has no rename. The old name goes in one commit of __manifest and the new one comes in the next. If the process dies between
them, neither is there, and both answer 404. The rows and files are untouched, and the row still holds the table's place.

A client cannot tell this 404 from a table that never was. That is worse than a stopped drop, which says 409. It takes a process that dies in the short time
between two commits, and then lasts until the timer comes. An ordinary error there is undone by the request itself.

Sources: `services/catalog/src/catalog/services/tables/rename.py`, `services/catalog/src/catalog/api/name_steps.py`
-->

---

# The row knew where it was going, so the timer finishes it

![](assets/10-rename-2.svg)

<!--
owed_detail holds the new name and the location. The timer looks at what __manifest has. The new name: complete the row. The old name: withdraw. Neither:
register the new one.

If the new name was taken meanwhile, or its namespace is gone, the old name is registered again. If other tables have taken both, the step stays owed and an
operator has to free one.

Captured: after the timer phrases answered 200, and the row was at revision 3.

Create, register and deregister leave their step in the same way.

Sources: `services/catalog/src/catalog/api/name_steps.py`, `services/catalog/src/catalog/services/tables/rename.py`
-->

---

# Fifteen minutes, because slow and dead look the same from outside

![](assets/10-lease.svg)

<!--
Drawn to scale. A request that fails with an ordinary error knows that it failed. It hands the step over by setting owed_since to 1970, and the next tick takes
it.

A process that was killed says nothing. One that waits for the store says nothing either. If the timer came after a few seconds, it would finish steps of
requests that are still working on them. So each step belongs to its request for 15 minutes, by the database's clock, and then to the timer.

A request that wakes up after that finds that the step is no longer its own, and changes nothing more on the row.

Sources: `services/catalog/src/catalog/services/request_lease.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# Every replica has the timer, and one of them gets the lock

![](assets/10-lock.svg)

<!--
No leader is elected. Each replica asks for the timer's lock without waiting, pg_try_advisory_lock. Whoever gets it then claims the window in the row, and
does the work. The others go to sleep until the next window.

Why both? The lock says that nobody is at it now. The row says that nobody has done this window already. The lock ends with its connection, so a dead pod
holds nothing, and the next window finds it free. Lost in the middle of the work, it stops the work: that is checked at least every 5 seconds.

The window is named by the database's clock, so the pods' clocks are never compared.

There are nine such timers, each decided on its own. The price is one extra connection for each timer that runs. A Kubernetes lease would do the same with a second system
to ask.

Sources: `services/catalog/src/catalog/services/timer_windows.py`, `services/catalog/src/catalog/api/timers.py`
-->

---

# Five windows, three pods, and each window ran once

![](assets/10-windows.svg)

<!--
A real run: three timers on one database, with a period of 2 seconds instead of 30 and work that sleeps for half a second. In windows two to five all three asked
within a few milliseconds of each other.

Which pod wins is chance, and it does not matter. "Once" is for work that ends. A tick that fails has used up its window, and the next one tries again, so all timer work
must be safe to repeat.

An alert, LakehouseTimerStopped, fires when a timer has claimed no window for more than three periods.

Sources: `services/catalog/src/catalog/services/timer_windows.py`, `deploy/alerting/rules.yml`
-->

---

# An Idempotency-Key is claimed before anything is done

![](assets/10-key-1.svg)

<!--
The key is a row too: the caller, the key, the door, the table and a hash of the request. INSERT … ON CONFLICT DO NOTHING lets one attempt in. Its hold lasts 60 seconds and is
renewed every 20 while it works.

The same request again finds the row there and gets 409: held by an attempt that has not finished.

The same key with another body, or for another table, gets 400: send a new key. The caller is part of the primary key, so two people may use the same one.

Sources: `services/catalog/src/catalog/services/idempotency_records.py`, `services/catalog/src/catalog/api/idempotency.py`
-->

---

# Once it is answered, the row gives the same answer again

![](assets/10-key-2.svg)

<!--
The status and the body are kept in the row for 24 hours. The retry never reaches the table.

planned_versions was filled in on the way: before each commit the attempt writes down which version it is about to make. This case does not need it. The next one does.

Sources: `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# A lost attempt wrote down which version to look in

![](assets/10-key-3.svg)

<!--
The first attempt died before it could store its answer. Its 60 seconds are over, so the retry takes the key over. The row says: version 2 was planned. The key also lies inside
the version, as a transaction property (deck 5). So the retry reads version 2, finds its own key, and answers what the first would have answered. In the capture the table had 4 rows
afterwards: the 3 it began with and the one that was inserted.

Had version 2 been somebody else's, the retry would go on and plan the next one. If a planned version cannot be read, it answers 409 and does not guess.

Send a key with an update above all. Without one, an update answered with 503 can have landed, and sending it again adds 10 a second time.

For the capture, the hold was set to the past by hand.

Sources: `services/catalog/src/catalog/services/idempotency_records.py`, `services/catalog/src/catalog/services/tables/commits.py`
-->

---

# Old pods still run when the schema moves

![](assets/10-rollout.svg)

<!--
A release brings a Job that migrates, and new pods. A new pod waits up to 10 minutes for a schema it can use, and does not change it itself: its role may not. The old pods
serve until the new ones are ready. For that time old code works on the new schema.

So a release adds first and takes away one release later. Revision 0050 is an example: two new columns that may be empty, and the image before it writes the table without them.

There are no down migrations. Going back would have to throw away what was written since.

The picture is not to scale.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/migrations/versions/r0050_the_project_of_a_table_provenance_names.py`, `chart/templates/catalog-migrate.yaml`
-->

---

# The floor is the oldest image the schema still serves

![](assets/10-floor.svg)

<!--
The floor is a row in the database, schema_floor. A migration that old images cannot live with raises it. Today the schema is at 0050 and the floor at 0032.

An image built for 0049 finds a schema it does not know, reads the floor, knows that revision, and starts. That is what makes a rollback possible. An image from below the floor refuses to
start. An image ahead of the schema waits for the Job.

Images from before revision 0033 do not know of a floor at all. They refuse any schema newer than their own, which comes to the same.

Whether a floor is right is the judgement of whoever writes the migration. Tests cover part of it.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/migrations/versions/r0033_the_schema_records_the_oldest_image_it_serves.py`, `docs/OPERATORS.md`
-->

---

# A migration gives up after ten seconds, since others queue behind it

![](assets/10-queue.svg)

<!--
An ALTER TABLE needs the table for itself. While it waits for one long read, everybody who comes after it waits too, and they would not have been in each other's way. A migration that
is patient is an outage. So lock_timeout is 10 seconds.

All pending revisions run in one transaction. When it gives up, nothing is left behind, and Kubernetes starts the Job again.

A second migration Job waits for the first on an advisory lock, and for that wait there is no limit.

Captured on 2026-12-27, from 0047 to 0049, with an index in place of the ALTER: the first Job ended with exit 1 after 12 seconds and the schema was still at 0047. The
second one succeeded once the table was free.

Sources: `services/catalog/src/catalog/core/schema.py`, `chart/templates/catalog-migrate.yaml`
-->

---

# Logins overlap, so requests go on while they expire

![](assets/10-login.svg)

<!--
Drawn to scale from the chart's defaults, with a new file reaching the pod after two minutes. Every 15 minutes the secret store makes a new login,
good for 60 minutes, and it is put into the pod's mounted file.

The pool reads the file each time it opens a connection, and replaces a connection older than 15 minutes when it is next asked for. No pod restarts.

The worst case: a login 15 minutes old, 2 more until the next file, a connection of 15 minutes, and a request of 5. That is 37 minutes, and the chart
refuses numbers whose sum is not under the hour.

Why so careful? When the secret store drops a login, its open sessions are ended too, and a request running on one would fail.

Captured on 2026-12-27: revoking a login ended its session, and the next query ran on the next login.

Sources: `chart/files/database-credential.json`, `chart/templates/_helpers.tpl`, `packages/lakehouse/src/lakehouse/database.py`
-->

---

# The database itself refuses maintenance a change to a table's row

![](assets/10-role.svg)

<!--
Maintenance deletes files, so it may do least here. It reads which tables are in the trash and what their deadline is. If its code were wrong, or somebody took it over, it still could not
lift a protection or move a deadline.

There are three roles, sjobod_migrator, sjobod_catalog and sjobod_maintenance, and none of them can log in. A login is made as a member of one of them.

The catalog is held back too. It may insert into provenance and read it, and cannot change or delete a row there. It cannot alter a table.

Maintenance does write rows of its own, such as its due list and each table's last outcome, and it may insert an event it owes the bus.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `services/catalog/src/catalog/migrations/versions/r0012_trash_columns.py`, `services/catalog/tests/test_maintenance_writes_only_its_own_rows.py`
-->

---

# Restored from two different days, a row names files that are gone

![](assets/10-backup.svg)

<!--
The example: the database was copied on Friday, the table was dropped with no grace period on Sunday, and the buckets were copied on Monday. The row says that the table stands.

Nothing repairs this by itself. The other way round is no better: versions that the database has never heard of are counted, and announced for nobody.

So both are copied while nothing can change. First the read-only window, then 900 seconds until the credentials handed to clients have run out, then the catalog's database, OpenFGA's database
and the buckets.

If the catalog's database is lost with no backup, the rows, versions and names are still in the buckets, and any Lance program reads them. Gone is what was decided: projects and warehouses,
contracts, protection, labels, the trash and open erasures.

Deck 12 has the order of a restore.

Sources: `docs/runbooks/RUNBOOK-restore.md`, `docs/DURABILITY.md`
-->

---

# What the records do not give you

![](assets/10-limits.svg)

<!--
A dependency was added. With Postgres away the catalog's table doors answer 503, though the files could be read. Deck 12 has the outages.

A process killed in the middle of a drop or rename holds that one table for about a quarter of an hour. Other tables notice nothing.

A timer promises one replica at a time and one claim per window. It does not promise that work cut short was not partly done, so each step looks at the store before it acts.

And a backup is a backup only if all the stores were still when it was taken.

Sources: `docs/RESILIENCE.md`, `services/catalog/src/catalog/services/request_lease.py`, `services/catalog/src/catalog/services/timer_windows.py`, `docs/runbooks/RUNBOOK-restore.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
