---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 1 of 13" -->

# Sjöbod: a governed lakehouse

## Bring any compute. The catalog decides, records and announces.

<!--
The whole system in one sitting. The other twelve decks each open one part. This one assumes that you have used an object store and a REST API, and
nothing about Lance.

A sjöbod is a boathouse, where boats and nets are kept. It does not fish.

The answers come from the catalog running on real Postgres 19 and a real OpenFGA on 2026-12-27. The object store and the bus were the
test suite's stand-ins (moto S3, and a bus with no broker). The tables, jobs and rows are examples, and the numbers on versions and events in the drawings only show an order.

It is a work in progress, and holds test data only.

Sources: `README.md`, `docs/architecture/index.md`
-->

---

# A bucket of files cannot tell you how a file came about

![](assets/01-problem.svg)

<!--
Everybody has seen this folder. The answers are in a wiki, or in the head of somebody who has moved on.

The store knows its own access rules and a time for each file. It does not know that the last file was made from the first one, by which job, or
whether it is the one to use.

Sjöbod answers the first two for a table by itself. For the third, a pipeline puts a tag on the version that counts. And it settles a question that
the folder never asked: who may read and write each table.

Sources: `README.md`, `docs/LINEAGE.md`
-->

---

# Sjöbod puts one door in front of the bucket

![](assets/01-whole.svg)

<!--
This picture comes back through the whole deck. Your job is on the left. The door is the catalog, a REST service. Behind it are your bucket, with
the tables' files, and a database that remembers who wrote what and from what. Each commit ends in an event that others can follow.

It is a lakehouse: tables that lie as files in an object store. The bucket is yours, and the files are in an open format, Lance.

The exception to "one door": an operator who holds the bucket's own key can write past it. An hourly check looks for that.

The console and the housekeeping are left out here, and come later.

Sources: `README.md`, `docs/architecture/index.md`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# Any program that speaks Lance can be your job

![](assets/01-jobs.svg)

<!--
Sjöbod has no client library. It serves the Lance Namespace API, a published specification, so pylance and lancedb talk to it as they are. You give
them the catalog's address and a token:

    catalog = lance_namespace.connect("rest", {"uri": address, "headers.Authorization": "Bearer " + token})
    recordings = lance.dataset(namespace_client=catalog, table_id=["research", "bronze", "recordings"])

A program in another language can use the same doors over HTTP.

Which engine runs the job, and what starts it, Sjöbod does not know and does not ask. Deck 2 writes such a job from start to end.

Sources: `docs/getting-started/python.md`, `docs/catalog-openapi.json`, `docs/adr/0155-the-medallion-is-tier-governance-in-the-catalog.md`
-->

---

# An append adds files and leaves the old ones alone

![](assets/01-files.svg)

<!--
This is what a table is. The rows lie in data files. A version is a small file that lists the data files it consists of.

Two recordings were written first. Then one was appended: one new data file, and one new version that names both. Version 1 is still whole, so you can
read the table as it was.

Creating the version's file is the commit. The store creates it only if that number is free, so two writers can never both make version 3.

Old versions do not stay for ever. By default maintenance removes them once they are 7 days old and 20 of them have gathered. A policy can set
other numbers, and a version that a reader needs for longer gets a tag.

A deletion works the same way: a new version that leaves the rows out. Deck 3 opens these files.

Sources: `lance_docs/lance/format/table/transaction.md`, `chart/values.yaml`, `docs/DURABILITY.md`
-->

---

# A write leaves a version, an author and an event

![](assets/01-swap-1.svg)

<!--
Here somebody creates a table of recordings. The sound lies in the table, as a column of large values. The catalog reads the schema and never listens.

dex~alice is how the catalog names a person: the sign-in service, then its id for them.

A name has the form warehouse$namespace$table. Bronze and silver are words the project chose, and nothing in Sjöbod reads them.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`
-->

---

# Swap the sound for photos, and nothing else changes

![](assets/01-swap-2.svg)

<!--
Same door, same checks, same record, same event. The platform asks for no column of its own, and the catalog has no branch for sound, pictures or text.

This is a rule we hold every design against: would it be right for audio, too? Where an answer needs the name of a kind of data, it belongs in the
pipeline.

The one place that looks at content is the console, which plays a sound and shows a picture when a value's bytes say that it is one.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`
-->

---

# One append: the door decides before anything is committed

![](assets/01-append-1.svg)

<!--
Now one append, in three pictures. Deck 5 has every step.

First the door asks. May this person write to this table? Does the namespace want a run to be named, and is one? A run is one execution of a job. Naming
it is optional unless the namespace, or one above it, was created with the run rule.

A table's owner can also set a contract, a list of columns that others rely on. A commit that would break it is refused.

If the service that knows the rights does not answer, that is no yes. The write is refused with 503.

Sources: `docs/WRITE-GOVERNANCE.md`, `services/catalog/src/catalog/core/write_judge.py`, `docs/DATA-CONTRACT.md`
-->

---

# One new file in the bucket is the commit

![](assets/01-append-2.svg)

<!--
From this moment every reader sees version 3. Before it, none did.

The database takes no part in it. What is committed is decided in the bucket alone, so the bucket is right when the two disagree.

Sources: `lance_docs/lance/format/table/transaction.md`, `services/catalog/src/catalog/services/tables/writes.py`
-->

---

# Then the catalog writes down who did it, and tells

![](assets/01-append-3.svg)

<!--
A row with the author, the job and the inputs, and the event, are stored together in the database. Then the event is sent.

The order matters. A version nobody was told about can be found, because it is there. An event about a version that never came could not be taken
back.

So if the process dies in between, a check that runs every 10 minutes finds the version and announces it. One case is left out: a plain append sent
without an Idempotency-Key, cut off in the instant after its commit. It is counted, an alert fires, and it is never announced.

Sources: `docs/RESILIENCE.md`, `docs/adr/0177-the-commit-is-the-outbox.md`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# Alice and Bob ask for the same, and only Alice gets in

![](assets/01-two.svg)

<!--
Both are signed in, and both send the same request. The difference is a grant: Alice holds the right to write to this table, Bob does not.

Every request for a table is checked, also a read, and also one from another pod of our own. No caller is trusted for where it runs.

Bob's whole answer is "can_write_data required on table:research$bronze$recordings", so he knows which right to ask for. Rights can be given on a table, a
namespace, a warehouse or a project, to a person or to a role. Deck 6 is about them.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `docs/AUTHZ.md`
-->

---

# A big job gets a key to one table, for 15 minutes

![](assets/01-key.svg)

<!--
Rows can go through the door, as in the film. A job with a lot of data writes its files to the bucket itself, and reads them there, with a key the
catalog gives it. The store refuses it everything outside that table. One exception: a table made as a clone has files that lie with its source, and
its key can read those too.

It still cannot commit alone: the key does not allow it to create the file that makes a version count. That step goes through the door, and is
judged like any other.

15 minutes is the default. A key cannot be called back, so somebody who loses a right can go on for as long as their key lasts.

A table with a column marked as classified gives out no key at all, and is read through the door.

The job asks for its key with its own token, which the drawing leaves out.

Sources: `services/catalog/src/catalog/core/vending.py`, `chart/values.yaml`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# A named run joins what it read to what it wrote

![](assets/01-lineage-1.svg)

<!--
Nobody draws this graph. Each commit named its job and its inputs, and the catalog kept that. So it is as good as what the jobs say.

A job that names no input leaves no link, unless the namespace has the run rule, where it is refused.

The catalog checks that each named input exists and that the writer may read it. It cannot check that the job really read it.

Sources: `docs/LINEAGE.md`, `docs/WRITE-GOVERNANCE.md`
-->

---

# One question finds the tables made from a bad recording

![](assets/01-lineage-2.svg)

<!--
A recording turns out to be wrong. GET /management/v1/table/{id}/downstream names the tables that were written from it, at any distance: segments, and
the words counted from them. The photos have nothing to do with it.

The other direction is /upstream: where does this table come from?

The answer is about tables. Which rows in them came from that one recording, the job has to have kept in a column of its own.

An answer says "complete": false when something is left out, such as a table that the caller may not see. The walk stops at 20 links or 500 tables, and says
so in the same way.

The same links are what an erasure follows when a person asks to be forgotten. That is deck 9.

Sources: `docs/LINEAGE.md`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# The console draws it, and shows only what you may see

<div class="shot">

![](assets/lineage.webp)

</div>

<!--
The same for people, in the browser: which tables this one was made from, and by which jobs. There are tabs for rows, versions and access too.

The console is static files with no server behind them. The browser signs in and asks the catalog with that person's own token. So the console can show
nothing that the catalog would refuse them.

The picture is of made-up tables.

Sources: `docs/getting-started/console.md`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# The next step starts when your scheduler reads the feed

![](assets/01-feed.svg)

<!--
Sjöbod copies nothing from one table to the next, and starts no job. It says what happened, and your scheduler decides what to do.

The scheduler asks, and nothing calls it. GET /management/v1/commit-events?since=41 answers with what came after event 41, and with the next cursor. The follower keeps the cursor itself, so it can be
down for a night and carry on where it was.

A follower sees the events of tables it may see, with its ordinary token. It needs no login to the message bus.

Events are kept for 7 days by default. A follower that was away for longer is told so with "reset": true, and reads the tables again. An event can come twice, under the same
id.

Sources: `docs/COMMIT-EVENTS.md`, `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`
-->

---

# Four parts are Sjöbod's, and they stand on six services

![](assets/01-whose.svg)

<!--
Sjöbod's own: the catalog, which is the door. The console for people. Maintenance, which removes old versions and empties the trash. And the operator,
which creates the projects and grants that git declares.

Your platform's: the object store. Postgres for the records. OpenFGA, which answers "may this person do this?". The sign-in. NATS, which carries
the events. A secret store for signing keys and database logins.

Sjöbod names these services in its settings and brings none along, except OpenFGA, which its chart installs unless you turn that off. Telemetry is
a seventh, and optional.

On a developer's machine a small stand-in takes the place of each. Sjöbod's own pods hold nothing that has to be backed up. Postgres and the bucket do.

Sources: `README.md`, `docs/DURABILITY.md`, `chart/values.yaml`
-->

---

# Without the bus, writes land and their events wait

![](assets/01-dark-1.svg)

<!--
Now take away one part at a time. First the bus that carries the events.

Commits go on. Each event stays as a row in the database, and is sent when the bus is back. Nothing has to be restarted. A follower gets 503 from the
feed in the meantime, and then reads on from its cursor.

CI does this on every push: all three nodes away for 70 seconds, and no announcement lost.

Sources: `docs/RESILIENCE.md`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Without the database, the door lets nobody in

![](assets/01-dark-2.svg)

<!--
Without the records the catalog cannot say which table is meant, or what it may do with it. So it refuses: 503, try again later. It does not answer 403, which
would look like a missing right.

The files are untouched. A job that already holds a key can read on until the key ends.

The same holds for the rights service: when OpenFGA is away, every governed door answers 503. And without the bucket no write lands, because the
bucket is where the commit happens.

There is a drill for OpenFGA and one for the bucket. There is none for Postgres in that suite.

Sources: `docs/RESILIENCE.md`, `docs/DURABILITY.md`
-->

---

# Kill the catalog, and every commit it confirmed stands

![](assets/01-dark-3.svg)

<!--
The drill: four writers commit without a pause, and the catalog's process is killed in the middle. Afterwards each commit that was confirmed is there, once. One
whose answer was lost is there once or not at all.

That is because the commit is a file in the bucket, and the store creates it whole or not at all. A new catalog process has nothing to recover from
its own disk.

A client that got no answer should look before it sends again, or send the same Idempotency-Key. Deck 12 goes through all the outages.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Compute, schedules, ingest and other formats stay outside

![](assets/01-outside.svg)

<!--
What Sjöbod does not do. It runs no job and has no workflow engine. It fetches nothing from other systems. It has a small query door for looking at rows, and
is no SQL engine. It has no model registry.

It holds Lance tables and no other format. A create that asks for another is refused with 400. That is a decision and not a gap: to judge a commit, the
catalog has to open the files, and it can do that properly for one format. If you need Iceberg tables, use a catalog made for Iceberg.

Two more limits. Two tables cannot be committed together, because each commit is one file in one table. And rebuilding a table, such as
merging its small files, is your job's work: maintenance only lists what is due.

Sources: `services/catalog/src/catalog/core/formats.py`, `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
Where to go next. If you write pipelines: decks 2, 3, 7 and 8. If you run the platform: 6, 11, 12, then 10. If you answer for the data: 5, 6, 7 and 9. If you
will change the code: all of them, in order.

Or start with the page "Use Sjöbod from Python", which goes from a token to a table with its lineage.

Sources: `docs/getting-started/python.md`, `docs/slides/PLAN.md`
-->
