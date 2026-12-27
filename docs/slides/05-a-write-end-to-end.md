---
marp: true
theme: sjobod
paginate: false
lang: en
title: "A write, end to end"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 5 of 13" -->

# A write, end to end

## Judged before it counts, announced after

<!--
What happens between "here are some rows" and "everybody who follows this table has heard". It needs deck 3, for what a
Lance commit is, and deck 4, for what the catalog is.

Sources: `docs/FLOW.md`, `docs/WRITE-GOVERNANCE.md`, `docs/DATA-CONTRACT.md`

The requests, refusals, transaction properties, rows and events in this deck were captured on 2026-12-27 from the catalog
itself, with a real Postgres 19 and a real OpenFGA behind it, a stand-in object store and a stand-in bus. Where something
is quoted from the code or the documentation instead, the note says so.
-->

---

# Three promises about a write

<table class="plain">
<tr><td></td><td><strong>the promise</strong></td><td><strong>what it saves you from</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>It is judged before it counts</td><td>finding out next week that a column everybody reads is gone</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td>It lands whole, or not at all</td><td>reading a table that somebody is halfway through writing</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-rss.svg" alt=""></td><td>It is announced afterwards</td><td>a job downstream that waits for news that never comes</td></tr>
</table>

**A refused write leaves no version behind.** And a version that the catalog made has passed every check there is.

<!--
The middle promise is Lance's own, and deck 3 explains it. The other two are the catalog's, and this deck is about them.

The third has one known hole, and the "limits" slide names it. Do not skip it.
-->

---

# The whole path

![w:1040](assets/05-path.svg)

**One moment divides the path: the commit.** Before it, a write can be refused and nothing has happened. After it, nothing can be refused any more. What is left is to write it down and to tell others.

<!--
The rest of the deck walks this picture from left to right.

Two ways lead through it. A program can send its rows to the catalog, which then writes the files itself. Or a stock
Lance client writes the files straight to the store and asks the catalog for the commit only. The checks are the same.

A plain append through the catalog is the one place where "write" and "commit" are a single call into Lance. What that
costs is on the "limits" slide.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# May you, and is it allowed here?

![w:1040](assets/05-judge.svg)

**Two questions, always in this order.** Rights come first, so that somebody without them learns nothing about the rules of the place.

<!--
The third step is asked only for a write that adds data. The rule it looks for is the next slide.

"Turned off" is a warehouse that its admins have deactivated: it takes no writes until it is active again.

Bob, who has no right on the table, sent the very same request as Alice: 403, "can_write_data required on
table:research$silver$segments". Nothing about runs or inputs.

An OpenFGA that does not answer is not a yes: the write is answered 503.

Sources: `services/catalog/src/catalog/core/write_judge.py`
-->

---

# The run rule

<div class="cols">
<div>

<p class="filename">declared once, on a namespace</p>

```text
POST /v1/namespace/research$silver/create

{"properties":
  {"sjobod.requires_run": "true"}}
```

</div>
<div>

<p class="filename">an append that names no run</p>

```text
400 InvalidInputError

commit refused: a write under a
namespace that requires a run names
its run (sjobod.run_id) and its
inputs (sjobod.inputs) in the
request's Context headers
x-sjobod-run-id and x-sjobod-inputs
```

</div>
</div>

**A run is one execution of a job, and its inputs are the tables it read.** Beneath this namespace no rows arrive without both, so every table there can say what it was made from.

<!--
The rule is set when the namespace is created, by an admin of its project, and binds every namespace beneath it. A
namespace that does not declare it asks for nothing, but a run is welcome there too.

A warehouse cannot declare it, only a namespace in it. "true" is the only value: anything else is refused, so that nobody
believes a rule is on when it is not.

Sources: `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`, `services/catalog/src/catalog/core/write_judge.py`
-->

---

# What the rule refuses, and why

<table class="plain">
<tr><td><strong>under the rule</strong></td><td><strong>answer</strong></td><td><strong>because</strong></td></tr>
<tr><td>create, insert or merge, with a run</td><td>goes on</td><td>the run fits in the commit</td></tr>
<tr><td>the same without a run</td><td>400</td><td>you can send it again, with one</td></tr>
<tr><td>an input you may not read</td><td>400</td><td>nobody may claim a table they cannot see</td></tr>
<tr><td>update, add a column, register a table</td><td>406</td><td>these requests have no place to put a run</td></tr>
<tr><td>rename a table in from outside</td><td>400</td><td>its rows were written without the promise</td></tr>
<tr><td>delete rows, drop a column</td><td>goes on</td><td>it adds no data</td></tr>
</table>

**The rule would be worth little with a side door.** So a write that cannot carry a run is refused, not let through with a warning.

<!--
To change values under the rule, write them with merge_insert, which carries a run.

The answer for an input that does not exist and for one you may not read is the same sentence, so it cannot be used to
find out which tables there are: "names no table the committer may read (can_read_data)".

The first three rows were captured, and the update in the fourth. The rest is read from the code. The ADR says
406 for the rename; the code answers 400.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `docs/WRITE-GOVERNANCE.md`
-->

---

# Where the run is written

<div class="cols wide-right">
<div>

<p class="filename">sent with the rows</p>

```text
x-sjobod-run-id:
  31b0935a-a872-42e9-…
x-sjobod-job-namespace:
  audio-pipeline
x-sjobod-job:
  split-recordings
x-sjobod-inputs:
  [{"table": ["research",
     "bronze", "recordings"],
    "version": 2}]
```

</div>
<div>

<p class="filename">read back from version 2 of segments, with Lance</p>

```text
sjobod.run_id         31b0935a-a872-42e9-91af-…
sjobod.job_namespace  audio-pipeline
sjobod.job            split-recordings
sjobod.inputs         [{"table":["research",
                        "bronze","recordings"],
                        "version":2}]
sjobod.author         dex~alice
sjobod.operation      insert
sjobod.traceparent    00-ee45b0e72359c2c77f60…
```

</div>
</div>

**Inside the commit itself.** The run is part of the version, so the two arrive together, and a copy of the table's files carries both.

<!--
Lance calls these transaction properties: small pieces of text that a commit may carry. Any Lance library can read them,
with or without a catalog.

The last three were added by the catalog: who the caller was, by their token and not by their word; what they did; and
the trace of the request.

The database keeps a copy, because "what was made from this table?" cannot be answered by opening every version of every
table. The copy can be compared with this original.

Sources: `services/catalog/src/catalog/core/run_context.py`, `docs/adr/0156-the-audit-grilling-amends-0155.md`
-->

---

# Names nobody else may use

<div class="cols">
<div>

<p class="filename">Alice's commit says that Bob made it</p>

```text
400 InvalidInputError

commit refused: sjobod.author names
'dex~bob', but the commit is
'dex~alice''s; it names the verified
caller
```

</div>
<div>

<p class="filename">Alice's commit fills in what the catalog fills in</p>

```text
400 InvalidInputError

commit refused: the sjobod.* transaction
properties a commit may carry are
['sjobod.author', 'sjobod.inputs',
'sjobod.job', 'sjobod.job_namespace',
'sjobod.run_id'], not ['sjobod.operation']
```

</div>
</div>

**Everything that starts with `sjobod.` is spoken for.** A program may state its run, its job and its inputs. Who it is comes from its token, and it cannot write that down differently.

<!--
Both were sent by a stock Lance client that wrote its own files and asked the catalog for the commit.

That client shows its user something less helpful: "Commit result for version 4 is unknown". Lance knows a lost race, but
no refusal with a reason. The reason is in the catalog's answer and in its log.

The same holds for a namespace: a property such as sjobod.tier is refused, "the platform's".

Sources: `services/catalog/src/catalog/core/run_context.py`
-->

---

# A data contract

<div class="cols">
<div>

```json
{"apiVersion": "v3.0.2",
 "kind": "DataContract",
 "id": "segments",
 "version": "1.0.0",
 "status": "active",
 "schema": [{
   "name": "segments",
   "properties": [
     {"name": "recording",
      "physicalType": "int64"},
     {"name": "start_s",
      "physicalType": "double"}]}]}
```

</div>
<div>

The owner of a table names the columns that others may build on, and their types.

A column that is not named, here `text`, may change freely.

The contract states what the table **already is**. One that the table does not meet is refused, and says which column is wrong.

</div>
</div>

**A promise from the people who write a table to the people who read it.** The format is an open standard, the Open Data Contract Standard, so the same file can be used elsewhere.

<!--
It is set with POST /management/v1/table/{id}/contract/set, by the owner or by somebody with the modifier right, and it
is one row in the catalog's database. It cannot be declared in git through the operator: a producer keeps the file in
their own repository and sends it from there.

Captured: a contract that called recording "required" was refused with 409, "column 'recording' is nullable, and the
contract states it required".

A column can also be stated as required, or as the primary key.

Sources: `docs/DATA-CONTRACT.md`, `docs/adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md`
-->

---

# Checked on every commit

<div class="cols">
<div>

<p class="filename">dropping a column the contract names</p>

```text
409 InvalidTableStateError

drop_columns: the commit breaks the
table's data contract 'segments' version
1.0.0: column 'start_s' is gone (dropped
or renamed). A breaking change is made by
setting a contract that allows it, under
a higher major version, and committing
after
```

</div>
<div>

<table class="plain">
<tr><td><strong>the commit</strong></td><td></td></tr>
<tr><td>adds a column</td><td>lands</td></tr>
<tr><td>drops or renames a named one</td><td>409</td></tr>
<tr><td>gives it another type</td><td>409</td></tr>
<tr><td>lets it be empty when it was required</td><td>409</td></tr>
<tr><td>touches a column nobody named</td><td>lands</td></tr>
</table>

</div>
</div>

**A break has to be said first, and done second.** Change the contract under a new major version, and then the table.

<!--
There is no way round it: a stock client's commit is held to the contract as well, because the catalog finishes that
commit too.

A commit answers only for what it breaks itself. An old branch that never met the contract does not stop the next writer
on it.

If the contract cannot be read, no commit passes.

Sources: `docs/DATA-CONTRACT.md`, `services/catalog/src/catalog/services/contracts.py`
-->

---

# No promise that nobody keeps

<p class="filename">a contract that also promises "at most four hours old"</p>

```text
406 UnsupportedOperationError

the contract states slaProperties: a quality or service-level rule is a check on data or on time,
and the catalog checks a contract's schema on every commit and nothing else. Remove the rule; a
pipeline that vets its data tags the version it vetted
```

**The standard allows such rules, and we refuse them.** Taking the file and ignoring that part would be the easy way, and somebody downstream would believe that it is being checked.

<!--
What to do instead: the pipeline checks its own data and then puts a Lance tag, such as "stable", on the version that
passed. A reader opens the tag and not the newest version. Nobody else can say what "good" means for a table.

The same reasoning refuses "unique" on a column that is not the primary key.

Sources: `docs/WRITE-GOVERNANCE.md`, `services/catalog/src/catalog/services/contracts.py`
-->

---

# Labels describe, and decide nothing

<div class="cols">
<div>

<div style="height:256px;overflow:hidden;border-radius:10px;box-shadow:0 4px 18px rgba(58,31,42,.22)"><img src="assets/table.webp" alt="" style="display:block;width:1000px;max-width:none;margin:-648px 0 0 -375px"></div>

</div>
<div>

* A project's admin decides **which labels exist**, and which values they take
* A table's owner **puts them on**
* **No check reads them.** A label opens nothing and refuses nothing

</div>
</div>

**Bronze, silver and gold are labels, if you want them.** The run rule is declared on its own, so that renaming a label can never switch a check off.

<!--
A label is for people, and for finding tables. Whoever wants to restrict a table gives and takes back rights in OpenFGA.

The picture is the console's page of a table, with a project made up for the documentation.

Earlier the two were one thing: a "tier" described a table and also decided which rules held for it. They were taken
apart so that each can change without the other.

Sources: `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`
-->

---

# The gap every event system has

![w:1040](assets/05-gap.svg)

**Two systems cannot change at the same instant.** The table is in the store and the news is on the bus, and a process can always die between them.

<!--
A transaction that spans both would close the gap, and there is none: an object store cannot take part in one.

So the order matters, and what happens afterwards matters more. A version nobody heard of can be found again, since it is
there. An event about a version that never came cannot be taken back, since somebody may have acted on it. That is why
the catalog commits first.
-->

---

# The commit is the outbox

![w:1040](assets/05-outbox.svg)

**The version already holds what the event has to say.** So an event that was never written can still be made: a timer finds the version, sees that nobody recorded it, and sends what was missing.

<!--
Many systems write each event to an "outbox" table in the same transaction as the change. Here the change is a file in
the store, so the file itself is the outbox: author, run, inputs and time are all in it.

The author is the one exception. The timer does not believe the name in the version, but the name that the catalog wrote
down when it checked the token. Otherwise somebody able to write a version into the store could have the catalog sign an
event in another person's name. The limits at the end have the one case where no name was written down.

The timer runs every 10 minutes, and leaves a version alone for its first 10 (`catalog.commitReconcile.periodSeconds`,
`graceSeconds`). A second, slower one reads every table once an hour, for versions that no request filed. Both look back
one day.

Sources: `docs/adr/0177-the-commit-is-the-outbox.md`, `services/catalog/src/catalog/api/commit_reconcile.py`
-->

---

# When the change is not a commit

![w:1040](assets/05-filed.svg)

**A grant leaves no version to find.** So its event is written down before the change, together with how to check later whether the change happened.

<!--
The same goes for a drop, an undrop, a rename and a deregister.

"How to tell" is called the evidence: for this grant, that OpenFGA holds the relation; for a drop, that the table's row
carries this drop's own number.

A row left as intended belongs to its request for 15 minutes. After that the timer that sends owed events looks at the
evidence.

Sources: `docs/adr/0205-a-changes-announcements-are-filed-before-it-and-a-failed-doors-are-finished.md`, `services/catalog/src/catalog/api/announcing.py`
-->

---

# One event, one id

![w:1040](assets/05-one-id.svg)

**The id is worked out, not drawn at random.** Whoever makes the event, and however often, arrives at the same id. A reader that has seen it knows that it has nothing new to do.

<!--
This is what makes "send it again if in doubt" safe, and the whole deck rests on that.

Without the key, anybody who can read a table's files could work out the id of an event that is yet to come, and take it.

The two numbers on the right are the same on purpose. The id is a real one, from the catalog.

Sources: `services/catalog/src/catalog/core/commit_ids.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Losing a race politely

![w:1040](assets/05-turn.svg)

**Only one of two commits can be the next version, and the loser goes next.** Without that, a program that commits quickly would win every time, and a slower one would never land.

<!--
This was measured before it was built: against a tight loop of appends, a schema change lost all ten of its tries.

A turn is one row in the database, for one branch of one table. Others wait for at most 30 seconds, and a turn that is not
used is gone after 30, so a program that dies while it holds one blocks nobody for long.

A stock client that loses is given the next turn in the same way. Its own Lance library tries again and knows nothing
about it.

After ten lost tries the answer is 409, "the commit lost the race for the next version 10 times; retry it".

The version numbers are an example.

Sources: `docs/adr/0186-a-commit-that-lost-its-race-takes-its-refs-turn.md`, `services/catalog/src/catalog/services/commit_turns.py`
-->

---

# The fence around history

![w:1040](assets/05-fence.svg)

**Nobody tags a version while old versions are being deleted.** Lance reads the list of tags once, when a clean-up begins, so a tag written a moment later would point at files that are about to go.

<!--
Measured with 60 such races and no fence: 20 tags ended up naming a deleted version, and 9 branches could not be read.

Several tags can be written at the same time, and so can several clean-ups run. It is the two kinds
that exclude each other. Creating a branch is stricter: one at a time. Ordinary commits are not held up at all.

A hold is a row that lasts 15 minutes and is renewed while the work goes on, so a program that dies stops
the other kind of work for a quarter of an hour at most.

Sources: `docs/adr/0176-a-tables-history-is-fenced-between-reclaims-and-ref-writes.md`, `packages/lakehouse/src/lakehouse/records/history_holds.py`
-->

---

# Files are remembered as they were

![w:1040](assets/05-files.svg)

**A committed file should never change again, and maintenance checks that.** A program that may add files to a table can, in most stores, also write over one that is there.

<!--
The fingerprint is the ETag, which the store itself gives to what it holds.

This finds an overwritten file; it does not prevent one. Somebody then restores the older copy that a store with
versioning keeps, and looks up in its access log who did it. The alert is CommittedFileOverwritten.

The path and the size are from the append at the end of this deck.

Sources: `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `deploy/alerting/rules.yml`
-->

---

# Kill it anywhere

![w:1040](assets/05-kill.svg)

**What a dead process leaves behind is found and finished, with one exception.** No person has to notice it first. The exception is a plain append that dies right after its commit, and the limits at the end explain it.

<!--
The clean-up of stray files is maintenance's, and deck 8 has it.

"Sent twice" happens when the bus took the event and the process died before it could write that down. The bus drops a
repeat within two minutes by itself. After that, readers recognise the id.

The drill for this: the catalog was killed outright while four writers were committing. Every commit that had been
answered was there once, and no run was there twice.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Who finishes what a dead request began

<table class="plain">
<tr><td></td><td><strong>timer</strong></td><td><strong>looks for</strong></td><td><strong>how often</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-send.svg" alt=""></td><td>the relay</td><td>events that are written down and not yet sent</td><td>10 seconds</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-list-checks.svg" alt=""></td><td>owed steps</td><td>a drop or a rename that stopped halfway</td><td>30 seconds</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-search.svg" alt=""></td><td>the reconciler</td><td>versions nobody announced, in tables a request had filed</td><td>10 minutes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>the walk</td><td>the same, in every table there is</td><td>1 hour</td></tr>
</table>

**They run inside the catalog, and only one copy of the catalog runs each at a time.** Nothing else has to be installed or scheduled.

<!--
The catalog has nine such timers. The other five clean up used retry keys, carry out erasures, delete branches past their
deadline, trim the index of names, and grant what the installation declares.

The periods are the chart's defaults: `catalog.eventsRelay.periodSeconds`, `catalog.commitReconcile.periodSeconds` and
`walkPeriodSeconds`. The 30 seconds of the owed steps are fixed, and that timer cannot be turned off.

How the copies agree on who runs one is in deck 10.

Sources: `services/catalog/src/catalog/api/timers.py`, `chart/values.yaml`
-->

---

# Follow one append: the request

<div class="cols">
<div>

<p class="filename">Alice's job sends one row, with its run</p>

```text
POST /v1/table/research$silver$segments/
     insert?mode=append

x-sjobod-run-id: 31b0935a-a872-42e9-…
x-sjobod-job:    split-recordings
x-sjobod-inputs: [{"table": ["research",
  "bronze", "recordings"], "version": 2}]

200  {"num_inserted_rows": 1, "version": 2}
```

</div>
<div>

<p class="filename">the event it owes, while the bus is away</p>

```text
sjobod.events_owed

event_id    33dc8784-5d46-868d-98c7-…
topic       lineage
state       owed
owed_at     10:16:43.104
settled_at
```

</div>
</div>

**We took the bus away first, and the append still succeeded.** Its event waited in the database. When the bus was back the relay sent it, and the same row read `sent`, settled at 10:16:44.228.

<!--
The job namespace header is left out here, and the ids are shortened. The bus in this run is the test suite's stand-in,
told to fail every publish, and the relay's tick was started by hand rather than waited for.

Alice only ever sees the 200. She does not wait for the bus.
-->

---

# Follow one append: what it left

<table class="plain">
<tr><td></td><td><strong>where</strong></td><td><strong>what is there now</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>the S3 store</td><td>one data file of 698 bytes, and version 2 with the run inside</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td><code>commit_pending</code></td><td>"a commit to this table is coming", filed before it</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td><code>committed_files</code></td><td>two rows: path, size and ETag of each new file</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-user.svg" alt=""></td><td><code>commit_authors</code></td><td>version 2 was made by <code>dex~alice</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td><code>provenance</code></td><td>version 2, by <code>split-recordings</code>, from version 2 of recordings</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-rss.svg" alt=""></td><td><code>events_owed</code></td><td>one event, <code>sent</code></td></tr>
</table>

**The version holds the rows, the run and the author by itself.** The database holds what makes it quick to ask, and what is still to be done.

<!--
The names in the middle column are tables in the schema sjobod of the catalog's database.

The first new file is the data file. The second, of 463 bytes, is the small one in which Lance describes the commit.

provenance and events_owed were written in one transaction, so neither is written down without the other.

commit_pending keeps its row until the reconciler has read the table, which is after 25 minutes at the earliest.

commit_authors has no fingerprint of the manifest for this version, since the row was written after the commit. For a
write that sends an Idempotency-Key both are written before.
-->

---

# What it does not promise

<table class="plain">
<tr><td><strong>it does not</strong></td><td><strong>what that means for you</strong></td></tr>
<tr><td>know whether a run is true</td><td>it checks that the inputs exist and that you may read them, not that you did</td></tr>
<tr><td>look at your values</td><td>a contract holds columns and types. Whether the numbers make sense is your job's to say</td></tr>
<tr><td>announce every append, whatever happens</td><td>killed in the moment right after its commit, a plain append is counted and raises an alert, but is never announced</td></tr>
<tr><td>prevent an overwritten file</td><td>it finds one, and tells you</td></tr>
<tr><td>make many writers of one table fast</td><td>versions are made one after another, however many write</td></tr>
</table>

**Send an `Idempotency-Key` with an append, and it will be announced even then.** The catalog writes down who is asking before it commits, and a repeated request is not a second append.

<!--
Why the third row exists: a plain append is one call into Lance that writes and commits together, and only afterwards
does the catalog know which version it became. If the process dies exactly there, the version stands without a recorded
author, and the timer will not announce in a name it cannot vouch for. The alert is CatalogCommitsUnauthored.

An append to a table with a primary key does not have this gap, with or without the key: there the name is written first too.

The same alert covers a version that somebody wrote into the store without the catalog.

An Idempotency-Key is a header with a UUID that the client chooses. Captured: the same append sent twice under one key
answered "version 3" both times, and there was one version 3.

Sources: `services/catalog/src/catalog/services/commit_authors.py`, `services/catalog/src/catalog/services/tables/writes.py`, `docs/RESILIENCE.md`
-->

---

<!-- _class: lead -->

# Any questions?
