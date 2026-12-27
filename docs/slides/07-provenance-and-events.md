---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Provenance and events"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 7 of 13" -->

# Provenance and events

## What a table was made from,<br>and who gets to know

<!--
Two things follow a commit: a record of where the rows came from, and an event that tells others. This deck shows that the
commit, its record and its event cannot disagree for long. It needs deck 5, for how a commit is made.

The requests and answers were captured on 2026-12-27 from the catalog itself, with a real Postgres and a real OpenFGA behind it. The
object store and the message bus were stand-ins.

Sources: `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`
-->

---

# Where did these rows come from?

<style scoped>
.shot img { object-view-box: inset(16.6% 1.5% 45.5% 38%); width: 100%; height: auto; max-height: none; }
</style>

<div class="shot">

![](assets/lineage.webp)

</div>

**The Lineage tab answers for one table.** It shows the tables behind it, the jobs in between, and which version each job wrote.

<!--
Provenance is where something comes from. Lineage is the same thing followed over many steps.

The picture is the console with its own made-up project. "Last written … by … with the job … from …" is the record of one commit. The drawing below
it is that record followed step by step.

Sources: `docs/LINEAGE.md`
-->

---

# The inputs first, then the commit

![w:1000](assets/07-order.svg)

**Nothing here is worked out afterwards.** The pipeline says what it read, as part of the write, and the catalog writes it down.

<!--
Why step 2 comes before the commit: Postgres and the object store cannot commit together. If the catalog stopped between the two,
a version could exist whose source nobody had written down. An erasure has to find every table that was made from another, so the link is
written first. If the commit then fails, a link too many is left, and it is never removed, since nobody can tell that case from a lost answer.

Step 4 is one transaction in Postgres. A commit has its record and its event, or neither yet; a few slides on, a timer finds the
second case.

Sources: `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`, `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# What a commit leaves behind

![w:1000](assets/07-left-behind.svg)

**The record and the event are written in one transaction.** So the catalog never writes down one without the other.

<!--
The tables are sjobod.provenance, provenance_links, provenance_tables and events_owed. A table is stored by its id and not by its
name, so a rename does not break the history.

One exception, on purpose: when Postgres does not answer right after the commit, the event is sent once without a row, and the write is still
answered. The reconcile timer writes the record later.

Sources: `services/catalog/src/catalog/services/provenance.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Up and down the graph

![w:1000](assets/07-graph.svg)

<p class="filename">GET /management/v1/table/research$gold$words/upstream, one of its two links</p>

```json
{"output": "de28215f-…", "input": "099f8fcb-…", …, "commit": {…,
  "version": 1, "operation": "create_table", "author": "dex~alice", …,
  "job_namespace": "audio-pipeline", "job": "count-words", "input_version": 2, …}}
```

**Two questions: what is this made from, and what was made from this.** Ask the second one before you change a table.

<!--
One more way to get a link: registering a table that is a shallow clone of another. That link names no commit.

The answer has a list of tables, each with how many steps away it is, and a list of links, each with the last commit that made it. It is
shortened here.

An answer goes at most 20 steps far and names at most 500 tables. When there is more, it says "complete": false. A third request,
provenance, answers for one version of one table: its author, run and inputs.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`, `services/catalog/src/catalog/services/provenance.py`
-->

---

# A table you may not see

![w:1000](assets/07-hidden.svg)

**Bob learns that something is missing, and not what.** The answer says `"complete": false`, and that recordings was reached through something hidden.

<!--
Bob was given a right on words and on recordings, and none on segments. The captured answer to Bob has one table,
recordings, with "depth": null and "via_hidden": true, and no links.

A hidden table is judged like any other: with the right to see its description, can_get_metadata. The answer about one commit works the
same way: Bob's provenance of words has an empty list of inputs and "complete": false.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`, `docs/LINEAGE.md`
-->

---

# Why there is no lineage service

<table class="plain">
<tr><td></td><td></td><td><strong>a service beside the catalog</strong></td><td><strong>rows in the catalog</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td>how many records</td><td>two, and they can differ</td><td>one</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>how fresh</td><td>as fresh as the last event it read</td><td>written right after the commit</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-user.svg" alt=""></td><td>who can add a claim</td><td>whoever may post to it</td><td>only a write to that table</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-eye.svg" alt=""></td><td>who may read it</td><td>a second set of rules</td><td>the rules the tables have</td></tr>
</table>

**An erasure depends on this record, so it has to be the catalog's own.** What it leaves out is columns and job history; a lineage tool of yours can add those.

<!--
There was a choice of four, and the ADR has them: a graph database inside Postgres, a full lineage product inside Sjöbod, a small service of our own, and
passing events on to a tool of yours. The last was refused because Sjöbod would then hold a key to your system. It publishes, and you read.

Sources: `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# The commit feed

<p class="filename">GET /management/v1/commit-events?since=1, when nothing is new</p>

```json
{"events": [], "cursor": 1, "reset": false}
```

<p class="filename">the same question a moment later</p>

```json
{"events": [
   {"seq": 2, "event": {"id": "1c089904-5dd2-86c5-be29-1c52942b466a@COMPLETE",
                        "type": "sjobod.lineage.run.complete.v1",
                        "time": "2026-12-27T10:24:34.419550Z", "data": {…}, …}}],
 "cursor": 2, "reset": false}
```

**The feed is a list you read from where you left off.** The **cursor** is your place in it. When you get back the cursor you sent, and no events, you have read everything.

<!--
Deck 1 introduced the feed and deck 2 followed it from Python. The next slides are about what it promises.

Without since you get the newest page, which is how a new follower finds its place: ask with limit=1 and keep the cursor. since=0 starts at the
oldest event there is. A page reads 100 messages, or up to 500 if you ask. With table= or namespace= you get only the events that name them.

Both answers are from the run that "Follow one event" tells near the end, the second one shortened.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Store the cursor after the work

![w:1000](assets/07-cursor.svg)

**If your program stops before step 4, it asks after 1 again and gets the same event.** The other way round, that event would be lost to you.

<!--
Always take the cursor from the answer and never work it out from the events. It also moves past events that were not for you, so an empty page can
still move it.

The feed keeps no list of its readers. Your place is yours to keep, and two programs that follow the same table do not disturb each other.

The number says nothing about the order of commits. For one table, the version in the event does.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# At least once

![w:1000](assets/07-three-senders.svg)

**An event has three chances to be sent, so it can arrive twice.** Its id is worked out from the commit, so every copy has the same one.

<!--
The first is the ordinary case. The second is for a bus that was away: the row is still marked owed. The third is for a catalog
that stopped between the commit and the row: a timer reads the table's own versions, finds one without a record, and writes both. It looks at
commits between 10 minutes and one day old. A plain append killed right after its commit is the exception: nobody
was recorded for it, so it is counted and raises an alert, and is not announced.

The times are catalog.eventsRelay.periodSeconds and catalog.commitReconcile.periodSeconds, graceSeconds and horizonSeconds.

The bus itself drops a second copy that comes within two minutes.

Two rare cases give one commit a second id: a release that changes how the id is worked out, and a store that failed at the moment the
catalog read the commit back. A follower that goes by table and version is right in both.

Sources: `chart/values.yaml`, `docs/COMMIT-EVENTS.md`, `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# When you have been away too long

![w:1000](assets/07-reset.svg)

**The feed keeps events for seven days, and says so when you missed some.** The tables are still there, so you can start your own copy over.

<!--
Seven days is nats.streamMaxAgeSeconds. The answer was captured by removing the oldest messages from the stand-in bus and asking with an old cursor. The two
weeks are the story's.

The missed events cannot be read again. What they pointed at can: describe the table, list the versions it still has, and rebuild from those.

The provenance records are not on this clock: they stay in Postgres when the events are gone.

Sources: `chart/values.yaml`, `docs/COMMIT-EVENTS.md`
-->

---

# You get only the events you may see

![w:1000](assets/07-visible.svg)

**An event is shown whole, or not at all.** The rights are asked for each time you read, so a right that is taken away stops counting at once.

<!--
This is the same Bob, and the captured answer to Bob had the events of recordings only.

The third line surprises people. Bob may read words, and still does not get its event, because the event names segments as its input.

One thing does leak, and is accepted: the cursor moves for hidden events too, so anybody signed in can see how much is happening, though not where.

An event with an input that the catalog cannot identify is shown only to an account that gets every event on the estate: the estate's owner, and
whoever has the role event_reader. Give that role to a program you trust with every table's name, columns and place in the store.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# One event, opened

<div class="cols">
<div>

<p class="filename">the envelope: CloudEvents</p>

```json
{
 "specversion": "1.0", …,
 "id": "cbc81be0-…@COMPLETE",
 "source": "urn:sjobod:catalog",
 "type":
   "sjobod.lineage.run.complete.v1",
 "subject": "table:099f8fcb-…",
 "time": "2026-12-27T10:11:11.433215Z",
 "data": {…}
}
```

</div>
<div>

<p class="filename">data: OpenLineage</p>

```json
{
 "eventType": "COMPLETE", …,
 "run": {"runId": "cbc81be0-…", "facets": {
   "sjobod_lance": {"version": 1,
     "operation": "create_table", …},
   "sjobod_author": {"sub": "dex~alice", …},
   "parent": {…}, "sjobod_signature": {…}}},
 "inputs": [{"name":
   "research$bronze$recordings", …}],
 "outputs": [{"name":
   "research$silver$segments", …}]
}
```

</div>
</div>

**Two open standards, one inside the other.** CloudEvents is the envelope: what kind of event, about what, when. OpenLineage is the letter: which run read which tables and wrote which.

<!--
A facet is OpenLineage's word for a named block of extra facts. The four shown matter most: the version to open, the author, the run it belongs
to, and the signature. The facets with a name that starts with sjobod_ are ours, and have published schemas.

Both halves are the event of the first commit to segments, shortened. A real one is about two pages long, with the table's columns and its
place in the store.

A change that writes no rows, such as a rename, has the type sjobod.lineage.dataset.v1 and no run.

Sources: `packages/lakehouse/src/lakehouse/events/openlineage.py`, `spec/facets/sjobod/SjobodLanceFacet.json`, `docs/COMMIT-EVENTS.md`
-->

---

# A run and its parent

![w:1000](assets/07-parent.svg)

**Your run can make many commits, and each commit is a small run of its own.** The commit names yours as its parent, so a tool can put them together again.

<!--
The run id on the left is the one the catalog works out from the commit, which is why a copy of the event has the same id. The parent's is the one your
pipeline sent.

Why not use your run's id for the commit? Two commits of one run would then be two events with one id, and a reader that
does each id once would skip the second.

The two ids are from the captured commit to segments.

Sources: `docs/adr/0191-a-rename-is-one-renamed-dataset-and-a-commit-names-its-writers-run-as-parent.md`
-->

---

# The bus stays inside

![w:1000](assets/07-internal.svg)

**Your program reads the feed, and never the bus.** The bus can only let a reader into a whole topic, and a topic has everybody's tables in it.

<!--
NATS JetStream is a message bus that also keeps what was sent, for a time. Your platform runs it.

The feed costs you one thing: you have to ask. How soon you know is how often you ask. In return, each event is judged against your own rights, a
restart loses nothing, and you need no way in to the platform's network beyond the web address you have already.

The names of topics and streams can change with any release. The feed is the contract.

Sources: `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`, `docs/adr/0207-the-lakehouse-runs-no-dapr-and-each-pod-asks-the-bus-for-a-session.md`
-->

---

# What is on the bus

<table class="plain">
<tr><td></td><td><strong>stream</strong></td><td><strong>what is in it</strong></td><td><strong>who reads it</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td>LINEAGE</td><td>commits, renames and drops, and what maintenance removed</td><td>the catalog, for the feed; maintenance, to know what changed</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>CATALOG_CONTROL</td><td>rights given and taken, renames, tags, contracts</td><td>the catalog, for the console's Events page</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-brush-cleaning.svg" alt=""></td><td>MAINTENANCE_TASKS</td><td>the next look at each table</td><td>maintenance</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>STORE_EVENTS</td><td>what the object store says was written</td><td>maintenance</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>DLQ</td><td>messages your platform's own readers gave up on; none of Sjöbod's</td><td>you</td></tr>
</table>

**The bus carries news and holds no truth.** If all of it were lost, the tables, the rights and the provenance would still be there.

<!--
There are two more that only maintenance uses: one for tasks that are to start later, and one that notes which worker has which table.

The first two keep messages for seven days. The catalog reads them by number, without a list of readers, so every copy of the catalog sees everything.

STORE_EVENTS is how a file that is overwritten in place is noticed; deck 8 has that.

Sources: `chart/templates/nats-stream-job.yaml`, `chart/values.yaml`
-->

---

# Signed events

![w:1000](assets/07-signed.svg)

**A signature proves who wrote an event, wherever it has been since.** The bus only knows who may send on a topic.

<!--
The forged event was put on the stand-in bus in the capture. The feed did not serve it, and its cursor moved past it.

The signature is Ed25519, over the event's own content written in one fixed way (RFC 8785), so any language can check it. A checker has only the public key and
can therefore not make a signature itself.

A signer publishes its current key and at most one before it. So a key can be replaced while events signed with the old one are still on
the bus. Replace it at most once in the time the events are kept, or older ones stop passing.

A catalog without its key refuses the change, 503, and does not make it. The check has three settings (signing.doors): off, observe, and
enforce, which is the default.

Sources: `packages/lakehouse/src/lakehouse/events/signing.py`, `docs/LINEAGE.md`, `docs/OPERATORS.md`
-->

---

# Telling people is a client's job

![w:1000](assets/07-notifier.svg)

**Sjöbod sends no mail and has no inbox.** It publishes what happened and whom it is about, and answers whether a person may be told.

<!--
There was an inbox once, and it was retired. How people want to be told is different everywhere, and a program that does it needs nothing that other
clients do not have.

The notifier asks at POST /management/v1/decisions/check, for the right can_be_notified. It needs the role decider for that, and event_reader if it
serves everybody.

Sources: `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`, `docs/COMMIT-EVENTS.md`
-->

---

# An event that names nobody reaches nobody

<table class="plain">
<tr><td></td><td><strong>what the event says</strong></td><td><strong>who can be told</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>author: dex~alice</td><td>Alice</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>author: kubernetes~system:…</td><td>nobody: this is a pod, unless the event also says for whom it worked</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>author: admin</td><td>nobody: this is a role, not a person</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>no project</td><td>the author still, but not those who follow the project</td></tr>
</table>

**Whether a person can be told is decided when the event is made.** A notifier can only use the names that are in it, and nothing fails when they are missing.

<!--
That silence is the danger. A feature whose event names nobody works, passes its tests, and nobody ever hears of it. So whoever adds an event asks first: who should know?

"For whom it worked" is the field originator, for a service that acts for a person. A change of rights names the person it concerns in its own field, subject.

Sources: `docs/COMMIT-EVENTS.md`, `spec/facets/sjobod/SjobodAuthorFacet.json`
-->

---

# Send it to your own lineage tool

![w:1000](assets/07-graph-tool.svg)

**The events are ordinary OpenLineage, so a tool that reads OpenLineage can take them as they are.** Your engines tell the same tool what Sjöbod cannot know, such as columns.

<!--
The follower is a loop like the one in deck 2: ask, post data on, keep the cursor. It runs as an account of yours, and sees the tables that account
may see.

An engine often knows a table by its place in the store and not by its name. Each event of a write has both, so the tool can see that they are one table.

One thing to know about Marquez, the tool this was checked against (0.51.1): it ignores a rename, so the new name appears as a new table there.
That is read from its source. This deck has not run one.

Sources: `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`
-->

---

# Follow one event

![w:930](assets/07-one-event.svg)

**The bus was away, and nothing went missing.** The event was a row in the database before anybody tried to send it.

<!--
Captured in one run. The commit was made at 10:24:34.420, the row was written at 34.447 and marked sent at 34.511, after the bus was brought back and the
relay was run by hand. In an installation the relay runs every ten seconds and leaves an event alone for its first five.

Between the two, the feed answered {"events": [], "cursor": 1, "reset": false}, while the provenance request already had version 2. For that short
time the record knows more than the feed.

The id is the same in the row, on the bus and in the feed.

Sources: `services/catalog/src/catalog/api/events_relay.py`, `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# What it does not do

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-help.svg" alt=""></td><td>It does not prove the inputs</td><td>They are what the writer said. The catalog checks that each is a table the writer may read. Its version is taken at the writer's word.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-globe.svg" alt=""></td><td>It stops at the catalog's edge</td><td>A website or a folder that a job read is not a table, so it is not in the graph.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>It knows tables, not columns or rows</td><td>“segments came from recordings”, and not which column or which row did.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>It does not call you</td><td>You hear of a commit when you ask next.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-ban.svg" alt=""></td><td>It does not guess an author</td><td>A version that nobody was recorded for gets no event. The operator is told instead.</td></tr>
</table>

**The inputs are as good as what the writer said.** Who wrote, and which version, are the catalog's own knowledge.

<!--
A namespace can require a run and its inputs (deck 2), and that is the cure for the first line's worst case, where nobody said anything. It cannot make a
wrong answer right.

The time of a commit is the one in the version itself. When a pipeline writes the files, that is the clock of the pipeline's machine. The catalog keeps the
time it wrote the record as well, and its own timers go by that one.

The last line has two ways to happen: a commit made behind the catalog's back with a key of its own, and a crash at exactly the wrong moment in an insert
that had no Idempotency-Key.

Sources: `services/catalog/src/catalog/api/authz/write_doors.py`, `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0187-a-re-announcement-is-signed-only-for-the-author-the-catalog-recorded.md`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

<!-- _class: lead -->

# Any questions?
