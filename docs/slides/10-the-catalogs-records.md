---
marp: true
theme: sjobod
paginate: false
lang: en
title: "The catalog's records"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 10 of 13" -->

# The catalog's records

## The data stays in Lance. What must hold is a row in Postgres

<!--
Why a lakehouse that keeps its data in files also has a database, what is in it, and how a change that touches three
systems comes out whole. It needs deck 4, for what the catalog is, and deck 5, for what happens around a commit.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `docs/OPERATORS.md`

The rows, answers, statements and error messages in this deck were captured on 2026-12-27 from the catalog itself, with a
real Postgres 19 and a real OpenFGA behind it and a stand-in object store. Where something is quoted from the code or the
documentation instead, the note says so.
-->

---

# What a store of files cannot say

<table class="plain">
<tr><td></td><td><strong>a rule the catalog has to keep</strong></td><td><strong>what it takes</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-warehouse.svg" alt=""></td><td>No two tables share a folder</td><td>seeing all tables at once</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>A protected table is not dropped</td><td>checking and changing in one go</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-rss.svg" alt=""></td><td>A drop is told to those who follow it</td><td>two changes that happen together</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>It can be taken back for seven days</td><td>one clock that everybody trusts</td></tr>
</table>

**An object store changes one file at a time.** That is enough for a Lance commit, which is one file. It is not enough for a rule about two things.

<!--
These records used to be files in the store. Each kind of change then needed its own small protocol of locks and
clean-ups, and every one of them had to be got right alone. Postgres has one mechanism for all of them, the transaction.

Seven days is the grace period that the captured warehouse was given (`delete_profile`, soft). Each warehouse chooses.
-->

---

# Two sources of truth, one id

![w:1040](assets/10-two-truths.svg)

**Each fact has one home.** The table's data and its versions are in the store, where any Lance program can read them. What we decided about the table is in the database.

<!--
The names are in the store too, in a Lance table called __manifest. Lance has a format for that, the directory namespace,
and following it means that a catalog's names can be read without the catalog.

The row in the database also carries the name, as a copy that makes searching and listing quick. When the two disagree,
which happens only in the middle of a change, __manifest is what the catalog goes by.

A table keeps its id when it is renamed. That is why grants, contracts and provenance hang on the id and not on the name.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `services/catalog/src/catalog/services/table_rows.py`
-->

---

# What is in there

<div class="cols three">
<div>

**Things and rules**

`projects`
`warehouses`
`governed_objects`
`contracts`
`labels`
`maintenance_policies`
`roles`

</div>
<div>

**What has happened**

`provenance`
`provenance_links`
`commit_authors`
`committed_files`
`erasure_obligations`
`maintenance_outcomes`

</div>
<div>

**What is still to do**

`events_owed`
`commit_pending`
`commit_turns`
`history_holds`
`maintenance_due`
`idempotency_keys`
`timer_windows`

</div>
</div>

**Thirty-seven small tables, in one schema.** The third column is the unusual one: work that has been begun is itself a row, so that any copy of the catalog can finish it.

<!--
The names are the tables' own; about half of them are shown. Thirty-seven was counted in the captured database and
includes the one in which the migration tool keeps its place.

There are no rows of anybody's data here, and no passwords or keys. Who may do what is not here either: that is
OpenFGA's, which has a database of its own.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/catalog/src/catalog/migrations/versions/r0001_principals.py`
-->

---

# One row for each table

![w:1040](assets/10-one-row.svg)

**Everything that decides whether a table may be touched is in one place.** One row can be read, judged and changed in one statement.

<!--
A namespace has such a row as well, without a folder.

What belongs to a table but is not decided together with it has a table of its own: its contract, its labels, the records
of its commits. Those point at this row, and Postgres deletes them when the row goes.

The row also has a revision, a number that grows with every drop, restore and rename. A request that read revision 1 and
comes back to find revision 2 knows that somebody was there in between.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`
-->

---

# The obvious way, and what is wrong with it

![w:1040](assets/10-check-then-write.svg)

**A protected table has been dropped, and nobody made a mistake.** The answer to a question is old as soon as you have it. Checking twice makes the gap smaller, but it never closes it.

<!--
This is a thought experiment about how one might write it, not something the catalog does.

It is rare on a quiet day. With several copies of the catalog and programs that work through hundreds of tables, rare
things do happen.
-->

---

# Ask and change in one statement

```sql
UPDATE sjobod.governed_objects
   SET dropped_at = now(), deadline = now() + …, dropped_by = …, drop_id = …,
       owed_step = 'drop', owed_by = …, owed_since = now(), revision = revision + 1
 WHERE object_uuid = …  AND  name = …
   AND owed_step IS NULL          -- nobody is in the middle of something
   AND dropped_at IS NULL         -- it is not dropped already
   AND protected IS false         -- it is not protected
   AND revision = …               -- it is as we last saw it
RETURNING object_uuid
```

**Either all of it is true and the table is dropped, or nothing changes.** Postgres lets one statement at a time change a row, so of two that arrive together, the second one looks at what the first one left.

<!--
This is the statement the catalog sent, shortened: it can mark many tables at once, when a whole namespace is dropped,
and it sets a few more columns. The comments were added for this slide.

When no row comes back, the catalog reads the row again to say why. For a protected table:

409 ProtectedTableError, "table 'research$silver$segments' is protected against deletion. Pass force=true to override
(protection only — the same authorization is still required), or clear the flag first."

The time is always now(), the database's own. The clocks of the copies of the catalog are never compared.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# The last word is a constraint

<div class="cols">
<div>

<p class="filename">a second table in the same folder</p>

```text
duplicate key value violates unique
constraint "governed_objects_claimed_path"
Key (claimed_path)=(research-081e9a56/
d015886a-…) already exists.
```

<p class="filename">a second warehouse on the same bucket</p>

```text
duplicate key value violates unique
constraint "warehouses_bucket"
Key (bucket)=(research-081e9a56)
already exists.
```

</div>
<div>

<p class="filename">a step begun by nobody</p>

```text
new row for relation "governed_objects"
violates check constraint
"governed_objects_owed_by"
```

Our code checks first, and gives a friendlier answer. Postgres checks again, whoever is asking.

</div>
</div>

**A bug in our code can be wrong about a rule, and still not break it.** Two tables in one folder would delete each other's files, so this one must not depend on every programmer remembering it.

<!--
We sent these three statements straight to the database, past the catalog, to see them refused.

A folder inside another table's folder is just as bad, and a unique constraint cannot see that. There the catalog takes a
lock on every part of the path before it looks, so that two requests for overlapping places wait for each other. That
rule does depend on our code.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `packages/lakehouse/src/lakehouse/records/governed_objects.py`
-->

---

# One change, three systems

![w:1040](assets/10-three-systems.svg)

**A transaction ends where Postgres ends.** A drop also changes the list of names in the store, and a grant changes OpenFGA. The process can die between any two of them.

<!--
One rule decides the order of the steps, everywhere: if it stops halfway, what is left may be a right too few or a file
too many, never a right too many.

So a new table gets its rights before it can be found, and a dropped one loses them last, once nobody can take the drop
back any more.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# Write down what you are about to do

![w:1040](assets/10-owed-step.svg)

**From step 2 the table is dropped, whatever happens next.** The rest is tidying, and the row says that it is still to be done. Until it is, nobody else can begin something on the same table.

<!--
An undrop, a release, a create, a rename, a register and a deregister work in the same way: write down the step, take it,
clear it.

Why finish a drop that stopped, and not undo it? Because whoever asked may already have been told, and because half of the
work may be done. One direction is easier to get right than two.

Sources: `services/catalog/src/catalog/services/tables/retirement.py`
-->

---

# A timer finishes what stopped

![w:1040](assets/10-timer.svg)

**Nobody has to notice that a process died.** Every half minute the catalog asks its own database what is overdue. "Longer than any request takes" is 15 minutes.

<!--
The wait matters. A slow request is not a dead one, and two that finish the same step at the same time would be a new
problem. That is also why the row says who began the step: it can only be cleared for that one.

An undrop that stopped is finished if the name is back and its place still allows it, and is taken back otherwise. A
create or a rename is settled by what the list of names in the store shows.

Up to 200 steps are handled each time. The 30 seconds are fixed in the code, and this timer cannot be turned off.

Sources: `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/api/name_steps.py`, `services/catalog/src/catalog/services/request_lease.py`
-->

---

# An event is a row first

![w:1040](assets/10-events-owed.svg)

**No table is marked dropped without its event, and no event is sent without its drop.** Sending it over the network can fail and be tried again. Marking it as owed cannot fail on its own.

<!--
The event's row is written a moment earlier, as "intended", and nobody sends it in that state. The transaction in the picture
marks the table dropped and the event owed. If the drop is refused, the event is never sent.

The row holds the event as it was signed, so what is sent later is exactly what would have been sent at once.

Normally the request sends it right away and marks the row sent. The relay, every 10 seconds, takes what is left. A row
that the bus can never take is kept and listed for an administrator, with the reason.

Deck 5 has the changes that happen outside the database: a data commit writes its event right after the commit, and a grant
writes it before and marks it owed when OpenFGA has answered.

Sources: `services/catalog/src/catalog/services/events_owed.py`, `services/catalog/src/catalog/services/tables/retirement.py`, `docs/COMMIT-EVENTS.md`
-->

---

# One copy of the catalog runs a timer

![w:1040](assets/10-one-replica.svg)

**The lock belongs to a connection, so it cannot outlive its owner.** When a process dies its connection closes, and Postgres frees the lock without being asked.

<!--
There is no elected leader, and nothing extra to install for it. Each of the nine timers is decided on its own, so
different copies can run different ones.

Two things are needed. The lock says that nobody else is doing it now, and the row in timer_windows says that nobody has
already done it for this half minute.

Work that was cut short simply runs again in the next window, so everything a timer does must be safe to do twice.

This is read from the code. The timers do not run by themselves in the captured setup.

Sources: `services/catalog/src/catalog/services/timer_windows.py`
-->

---

# Three roles, and none can log in

![w:1040](assets/10-roles.svg)

**A right and a login are two different things.** The role holds the rights and has no password. Whoever needs it gets a login that borrows those rights and stops working by itself.

<!--
Trying it anyway: FATAL: role "sjobod_catalog" is not permitted to log in.

Only the migrator owns the tables. The catalog that serves requests cannot add or drop a column, even if somebody got it
to try: "must be owner of table governed_objects".

A fourth role, the issuer, is the one that creates the logins. It has a password, which only the secret store knows, and
it can hand the three roles out without being able to act as one.

Sources: `docs/OPERATORS.md`, `deploy/fixtures/postgres/chart/files/provision.sql`
-->

---

# A login that expires

![w:1040](assets/10-login.svg)

**A password that leaked last month opens nothing today.** One that is copied now works for an hour at most, and the catalog has moved on to the next one long before that.

<!--
Nothing is restarted for this. The catalog reads the file again when it opens a connection, and closes a connection after
15 minutes of use.

The chart refuses to install with times that do not add up, for example a login that would expire while a request is still
using it.

The hour and the quarter of an hour are defaults: `postgres.catalog.credentials.ttlSeconds` and `refreshSeconds`.

The secret sync is the External Secrets Operator, which the platform provides. The secret store is OpenBao or Vault.

Sources: `chart/values.yaml`, `docs/OPERATORS.md`
-->

---

# What maintenance may touch

<table class="plain">
<tr><td><strong>may</strong></td><td><strong>in these tables</strong></td></tr>
<tr><td>read</td><td>projects, warehouses, the tables' rows, policies, data directories</td></tr>
<tr><td>read and delete</td><td>the fingerprints of committed files, and it deletes them once the files are gone</td></tr>
<tr><td>write</td><td>its own: what is due, how it went, the holds on a table's history</td></tr>
<tr><td>add, and never read back</td><td>events it wants to have sent</td></tr>
<tr><td>nothing at all</td><td>contracts, principals, roles, labels, provenance and the rest</td></tr>
</table>

**Maintenance is the part that deletes files, so it is the part that may do least here.** It cannot un-protect a table, or move a deadline, however wrong its code might be.

<!--
Tried with maintenance's role: updating a table's row gives "permission denied for table governed_objects", and
reading a contract gives "permission denied for table contracts".

The list was read from the captured database's own grants. Left out of the first row are the records of which folders a table
may borrow files from, and the schema's version. Each grant is made by the migration that creates the table, so
it is reviewed together with it.

Deck 8 is about what maintenance does with this.

Sources: `services/maintenance/src/maintenance/`, `services/catalog/src/catalog/migrations/versions/`
-->

---

# How the schema changes

![w:1040](assets/10-migrations.svg)

**The catalog never changes its own tables.** A job does it once for each release, and a pod that finds the schema too old waits, and then says so.

<!--
If the job fails, nothing has changed, and the old release goes on serving.

There is no way back down. A mistake is corrected by the next change, since a step back would have to throw away what was
written in the meantime.

What a pod says when it has waited for nothing: "the catalog's database schema is at revision 0048 and this image needs
0049: the migration Job has not applied it". The sentence is quoted from the code, with the numbers filled in.

It waits for at most 10 minutes (`postgres.catalog.schemaWaitSeconds`), and the job waits 10 seconds for a table that
somebody is using.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/schema.py`
-->

---

# Old and new at the same time

![w:1040](assets/10-floor.svg)

**During an upgrade both releases use the same tables.** So a change adds first, and takes away one release later. The floor is the oldest image that the schema is still right for.

<!--
The floor is a row in the database, set by the change that breaks with the past. An image reads it when it starts and
finds that the schema is newer than it knows.

Without a floor, a release that was rolled back too far would run, and read old meaning into new columns.

0049 and 0032 are the real numbers of this version. The images on the left are examples. The floor itself came with 0033, so
an image from before that refuses every schema newer than its own.

What makes a schema right for an older image is a rule that the author of a change follows, and that tests check in part. The
ADR names one row that images from before 0046 read wrongly: a maintenance policy for a project that has no warehouse yet.

Sources: `services/catalog/src/catalog/core/schema.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# The connections are counted beforehand

<table class="plain">
<tr><td><strong>who</strong></td><td><strong>at most</strong></td><td><strong>why that many</strong></td></tr>
<tr><td>the catalog</td><td>28</td><td>four pods in the middle of an upgrade, with seven each</td></tr>
<tr><td>its timers, and the migration job</td><td>10</td><td>nine timers, and one job</td></tr>
<tr><td>the pods that read and rewrite rows</td><td>24</td><td>four, with six each</td></tr>
<tr><td>maintenance</td><td>6</td><td>three, with two each</td></tr>
<tr><td>OpenFGA, on the same server</td><td>21</td><td>two, with ten each, and its own job</td></tr>
<tr><td><strong>together</strong></td><td><strong>89</strong></td><td>and the server has room for 92</td></tr>
</table>

**An installation that could run out of connections is refused before it is installed.** Otherwise it would fail on the busiest day, when every pod that may exist does.

<!--
The chart does this sum itself when it is rendered, and 89 is what it answers for its default values. The server has 100
connections, of which 8 are kept for people and for Postgres itself. Another installation has other numbers.

A request waits 5 seconds for a free connection and then gets 503. A statement is stopped after 30 seconds.

A pooler between the catalog and Postgres must keep one connection for one client ("session mode"), because the timers'
locks live on the connection.

Sources: `chart/templates/_helpers.tpl`, `chart/values.yaml`
-->

---

# If the database is gone

<table class="plain">
<tr><td></td><td></td><td><strong>gone for an hour</strong></td><td><strong>gone for good, with no backup</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>the tables</td><td>untouched, and a program with a key reads on until it expires</td><td>every version and every name is still in the store</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-door-open.svg" alt=""></td><td>the catalog</td><td>answers 503, and commits nothing</td><td>projects and warehouses have to be made again</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-check.svg" alt=""></td><td>what we decided</td><td>waits</td><td>contracts, protection, labels, trash and open erasures are lost</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td>who made what</td><td>waits</td><td>still written in each version, and no longer quick to ask</td></tr>
</table>

**So this database is backed up, together with the store.** The two belong to the same moment: a row from Monday and files from Friday do not describe the same table.

<!--
If OpenFGA's database is on the same server, everybody's rights go with it.

The answer while it is away is 503 with "Retry-After: 5". Nothing is let through on a guess.

The backup is the platform's to take. The runbook says how to restore the two together, and what to check afterwards.

Sources: `docs/DURABILITY.md`, `docs/runbooks/RUNBOOK-restore.md`
-->

---

# Follow one drop

<div class="cols three">
<div>

<p class="filename">before</p>

```text
name        …$segments
dropped_at
deadline
owed_step
owed_by
revision    1
```

</div>
<div>

<p class="filename">the request is stopped here</p>

```text
name        …$segments
dropped_at  27 Dec 10:16
deadline    3 Jan 10:16
owed_step   drop
owed_by     3f4845d7…
revision    2
```

</div>
<div>

<p class="filename">after the timer</p>

```text
name        …$segments
dropped_at  27 Dec 10:16
deadline    3 Jan 10:16
owed_step
owed_by
revision    2
```

</div>
</div>

<table class="plain">
<tr><td style="width:18%">open the table</td><td style="width:16.2%">200</td><td style="width:34.2%">409, it is changing</td><td>404, not found</td></tr>
<tr><td>undrop it</td><td></td><td>409, retry shortly</td><td>200, it is back</td></tr>
<tr><td>its event</td><td></td><td>owed, from that moment</td><td>sent</td></tr>
</table>

**We stopped the request between the two systems, and the table was never half there.** In the middle it says "wait". Afterwards it is dropped, and can be taken back for seven days.

<!--
Real rows of sjobod.governed_objects, with the other columns left out and the times shortened. No process was
killed: the test raised an error inside the catalog, right after the row was marked and before the name was taken out of the
store. The caller saw a 500. A process that dies there leaves the same rows.

The event became owed and the table became dropped at the same microsecond, 10:16:53.531159, because that is one transaction.

We did not wait for 15 minutes, and we ran the timer by hand. Its first run found nothing old enough and answered settled 0.
Then we made the wait shorter by moving owed_since back in the row, and ran it again: settled 1.

The undrop is the last thing we did. It set the revision to 3.
-->

---

# What the database does not do

<table class="plain">
<tr><td><strong>it does not</strong></td><td><strong>so</strong></td></tr>
<tr><td>take part in a commit's race</td><td>the store decides who gets the next version, and Postgres only writes down who it was</td></tr>
<tr><td>stop somebody who has keys to the store</td><td>files that are deleted there are gone, protected or not</td></tr>
<tr><td>finish at once what stopped</td><td>for about a quarter of an hour the table answers 409, "retry"</td></tr>
<tr><td>run or back itself up</td><td>the platform does. Without it the catalog answers 503</td></tr>
<tr><td>undo a schema change</td><td>the next release corrects it, or a backup is restored</td></tr>
</table>

**It makes the catalog's own decisions safe, and nothing else.** A rule counts for those who come through the catalog.

<!--
The second row is why nobody but the catalog and maintenance should hold lasting keys to the store. Programs get short
ones for one table, and deck 6 is about those.

The third row is a choice: a shorter wait would sometimes finish a step for a request that is only slow.
-->

---

<!-- _class: lead -->

# Any questions?
