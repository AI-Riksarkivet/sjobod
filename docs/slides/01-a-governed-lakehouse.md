---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Sjöbod: a governed lakehouse"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 1 of 13" -->

# Sjöbod

## A governed lakehouse

<!--
The whole of Sjöbod in one sitting. The other twelve decks each open one part. It assumes that the listener has used
tables and files, and nothing else: every other word is explained on the slide where it is needed.

Sources: `README.md`, `docs/architecture/index.md`, `docs/FLOW.md`

The requests and answers in this deck were captured on 2026-12-27 from the catalog itself, with a real Postgres 19 and a
real OpenFGA behind it and a stand-in object store. The pictures of the console show its own made-up project.
-->

---

# A folder of files is not a table you can trust

![w:1040](assets/01-folder.svg)

**The files are there; the answers are not.** They live in people's heads, in a wiki, or in the name of the folder.

<!--
Ask the room which of the four they could answer today for a dataset they use. The last one is the least obvious: a job
that is halfway through writing leaves a folder that looks finished.
-->

---

# From a bucket to a governed table

<table class="plain">
<tr><td></td><td></td><td><strong>a folder in a bucket</strong></td><td><strong>a table in Sjöbod</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-user.svg" alt=""></td><td>who wrote it</td><td>you ask around</td><td>every version names who made it, and the job when it says so</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td>what it was made from</td><td>a line in a README</td><td>the tables it read, each at the version it read</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>who may read it</td><td>whoever has the bucket's key</td><td>the people and programs somebody gave access</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td>a write that is not finished</td><td>looks like data</td><td>cannot be seen: a version is there whole, or not at all</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>last week's data</td><td>overwritten</td><td>an older version you can open, for as long as you chose to keep it</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-rss.svg" alt=""></td><td>knowing it changed</td><td>you look again</td><td>an event for each commit</td></tr>
</table>

**The files stay in your own bucket, in an open format.** What is added is somebody who keeps track.

<!--
The author is whoever signed in for the write. In one rare case, an insert cut short in the wrong moment, the catalog
cannot say who it was; deck 12 has it.

"What it was made from" is as good as what the jobs say: a job names its inputs. A namespace can require that, which is
a few slides on.

Old versions are not kept for ever: 7 days unless a policy says otherwise (`maintenance.olderThanDays`), and longer when
a tag holds one.
-->

---

# What Sjöbod is

![w:1040](assets/01-what.svg)

**Any pipeline, on any compute, reads and writes its tables through one catalog.** The catalog decides who may, records what happened, and announces it.

<!--
A sjöbod is a boathouse: the shed by the water where boats, nets and gear are kept. It does not fish.
-->

---

# What Sjöbod is not

<table class="plain">
<tr><td><strong>it does not</strong></td><td><strong>who does</strong></td><td><strong>why</strong></td></tr>
<tr><td>fetch data from outside</td><td>your job, as a client</td><td>every source is different, and the platform should not prefer one</td></tr>
<tr><td>schedule or run pipelines</td><td>your scheduler</td><td>you have one already</td></tr>
<tr><td>compute, train or query at scale</td><td>your engine</td><td>the lakehouse then depends on none</td></tr>
<tr><td>rebuild files and indexes</td><td>your job, from a list it is given</td><td>heavy work belongs on compute you size yourself</td></tr>
<tr><td>hold tables in other formats</td><td>another catalog</td><td>one format is what lets it promise what it does</td></tr>
</table>

**It keeps, checks and tells. It never moves your data.**

<!--
The last row is permanent, not a gap: Lance only. The commit rule, the judging of a write and the erasure check all read
Lance's own files, and a second format would need all three again.

A small query door exists for the console and for looking at rows. It has a limit on the size of an answer.

Sources: `docs/adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# Any kind of data

![w:1040](assets/01-modality.svg)

**No part of Sjöbod knows what your data is.** Every column is yours, and the examples in this series are sound recordings only because something has to be.

<!--
The test for every shared part is: would this be right for sound as well as for text? If an answer needs the name of a
kind of data, it belongs in the pipeline that writes it.
-->

---

# Rough architecture

![w:1090](assets/01-architecture.svg)

**Every request enters at the catalog.** The console and the operator have no way round it.

<!--
Read it from the top. A person uses the console, a pipeline calls the catalog, and git says what should exist.

Left out to keep the picture readable: the secret store and the telemetry that your platform runs, and that a pipeline
reads and writes a table's files in the store directly, with a key the catalog gives it. "The catalog is a door, not a
pipe" shows that. Maintenance also has lines of its own to the database, the store and the bus. It asks the catalog for a
key to one table before it deletes any of that table's old versions.

The bottom row is not installed by Sjöbod in production. On a developer's machine a small stand-in runs for each.
-->

---

# What it is made of

<p class="layer">ours</p>

<div class="icons four ours">
<figure><img src="assets/icon-door-open.svg" alt=""><figcaption>catalog<span>checks · records · announces</span></figcaption></figure>
<figure><img src="assets/icon-brush-cleaning.svg" alt=""><figcaption>maintenance<span>old versions · trash</span></figcaption></figure>
<figure><img src="assets/icon-layout-dashboard.svg" alt=""><figcaption>console<span>the website</span></figcaption></figure>
<figure><img src="assets/icon-refresh-cw.svg" alt=""><figcaption>operator<span>keeps what git says</span></figcaption></figure>
</div>

<p class="layer">projects we build on</p>

<div class="icons eight">
<figure><img src="assets/icon-table-2-muted.svg" alt=""><figcaption>Lance<span>the tables</span></figcaption></figure>
<figure><img src="assets/icon-archive-muted.svg" alt=""><figcaption>S3 store<span>the files</span></figcaption></figure>
<figure><img src="assets/icon-database-muted.svg" alt=""><figcaption>Postgres<span>the records</span></figcaption></figure>
<figure><img src="assets/icon-shield-check-muted.svg" alt=""><figcaption>OpenFGA<span>who may</span></figcaption></figure>
<figure><img src="assets/icon-fingerprint-muted.svg" alt=""><figcaption>OpenID Connect<span>who is it</span></figcaption></figure>
<figure><img src="assets/icon-radio-muted.svg" alt=""><figcaption>NATS<span>the events</span></figcaption></figure>
<figure><img src="assets/icon-key-round-muted.svg" alt=""><figcaption>OpenBao<span>the secrets</span></figcaption></figure>
<figure><img src="assets/icon-activity-muted.svg" alt=""><figcaption>OpenTelemetry<span>optional</span></figcaption></figure>
</div>

**We built four parts.** Everything below them is an existing project, used as it is. Lance is a library, and your platform runs the rest.

---

# The four parts, one line each

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-door-open.svg" alt=""></td><td>Catalog</td><td>The one door to every table. It speaks the Lance Namespace API, so the ordinary Lance libraries work with it as they are.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-brush-cleaning.svg" alt=""></td><td>Maintenance</td><td>The housekeeping, without anybody asking: old versions, the trash, files no table names, and whether the stores still agree.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-layout-dashboard.svg" alt=""></td><td>Console</td><td>The website. It has no backend of its own: your browser asks the catalog with your token, and gets what you may have.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>Operator</td><td>Reads projects, warehouses, roles and grants written as files in git, and keeps the catalog that way.</td></tr>
</table>

**Only the catalog can say yes.** The console acts with your rights, the other two with their own, and it can refuse each of them.

<!--
Two of them run from the same image: the catalog and maintenance are one Python package set started with two commands.
The catalog itself runs as two groups of pods, so that a request that reads many rows cannot take the memory of the ones
that only check permissions. Deck 4 has that.
-->

---

# Four facts judge every design

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-git-branch.svg" alt=""></td><td>GitOps</td><td>What is installed is what git says. No step somebody ran by hand and forgot.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>Cloud native</td><td>The database, the store and the bus are the platform's. Sjöbod names them and bundles none of them.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>Lance's own way</td><td>What Lance already does is used and not built again: versions, tags, branches, the commit.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>Zero trust</td><td>Nobody is trusted for where they sit. A key to the store is narrow and expires, and the store itself refuses the rest.</td></tr>
</table>

**When two of us disagree, this list decides.** Most of the "why" in this series is one of the four.

<!--
Use this slide later as well: when somebody asks why a thing is not done the easy way, name the fact it would break.
-->

---

# Lance

An open table format for data that is more than numbers. A table is a set of files in a bucket, and every write makes a new **version**.

<div class="cols">
<div>

**Here it:**

* holds every table, and nothing else does
* makes each commit whole, or not at all
* lets you open any version that is still kept

</div>
<div>

**It can also:**

* keep large sounds and pictures beside the rows, and read rows without them
* search by vector and by text
* add a column without writing the others again

</div>
</div>

**Why:** a commit is one small file that may be created only once, so the store itself picks the winner of two writers and no lock server is needed.

<!--
The small file is the manifest: the list of everything a version holds. The store is asked to create it only if it does
not exist (`If-None-Match: *`), and a store that ignores that request cannot hold the lakehouse. Deck 3 opens the format.

Sources: `lance_docs/lance/format/table/transaction.md`, `docs/DURABILITY.md`
-->

---

# The catalog is a door, not a pipe

![w:1040](assets/01-door.svg)

**Decisions go through the catalog; the bytes need not.** Your program asks first, then reads and writes the files itself. A new version counts only once the catalog has made it.

<!--
Two things are worth saying aloud. The key cannot write the file that makes a version current: the store refuses it, so
a client cannot finish a commit by itself. And a small write can also be sent to the catalog as a request, which is
simpler and goes through its memory.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# Where a table lives

![w:1080](assets/01-names.svg)

**The project is about people, the warehouse is about storage.** A project has members, roles and rules. A warehouse is one bucket, and two warehouses can each have a namespace called bronze.

<!--
Underneath, a table is known by an id the catalog makes when the table is created, and not by its name. A rename
therefore moves no file, and rights and history follow. The folder in the bucket carries the id:
s3://<bucket>/837646ad-c305-4344-b512-2ef6e58bc4c3

Bronze and silver are only names here. Sjöbod gives them no meaning.

Sources: `docs/adr/0173-tables-and-namespaces-are-keyed-by-a-minted-uuid.md`
-->

---

# Signing in

![w:1080](assets/01-sign-in.svg)

**Sjöbod keeps no passwords.** Your sign-in service says who a person is, and Kubernetes says who a pod is. The catalog checks both tokens in the same way.

<!--
The picture shows a person. A pod skips the first two steps: Kubernetes gives it a token in a file.

dex~alice is a principal: the name of the sign-in service, then that service's own id for the person. An e-mail address
is never used as the key, since it can change hands.

The catalog fetches the published keys every five minutes and keeps the ones it has when that fails, so a sign-in service
that is away does not lock out those who already have a token.
-->

---

# OpenFGA

A service that answers one question: **may this caller do this to that thing?** Rights are stored as relations, such as "Alice is an owner of recordings".

<div class="cols">
<div>

**Here it:**

* is asked before any table is read or changed
* lets a right on a project reach the tables in it
* gives a role's rights to whoever is in the role

</div>
<div>

**It can also:**

* let a right **expire** by itself
* list everything somebody may see

</div>
</div>

<p class="filename">Bob asks about a table without a right to it</p>

```json
{"title": "PermissionDeniedError", "status": 403, "code": 15,
 "detail": "can_get_metadata required on table:research$bronze$recordings"}
```

**Why:** the rules stand in one model that can be read and tested, not in the code of each door. With no answer from it, a request is refused.

<!--
The last line is a real case: with OpenFGA away a governed write answers 503. It is never let through, and never answered
as though a right were missing.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/RESILIENCE.md`
-->

---

# A key for one table, for 15 minutes

![w:1080](assets/01-credential.svg)

**The catalog has no key to the store either.** It exchanges its pod's identity for a short session, and narrows that to one table and to what the caller may do.

<!--
A client that opened the table through the catalog gets a new session before the old one ends, without anybody noticing.
Whoever copies the key out loses it after the quarter.

A table with a column marked as classified gives out no key at all, not even to its owner. Its rows are read through the
catalog.

Step 3 needs a store that can exchange such a token. For one that cannot, the catalog gives out no keys and clients use
its own doors.

Sources: `services/catalog/src/catalog/core/vending.py`, `docs/architecture/catalog.md`
-->

---

# A write says where it came from

<div class="cols">
<div>

<p class="filename">what the job adds to its write</p>

```python
run = {
  "sjobod.run_id": "6df57a97-93ea-4627-…",
  "sjobod.job_namespace": "audio-pipeline",
  "sjobod.job": "split-recordings",
  "sjobod.inputs": json.dumps([
    {"table": ["research", "bronze",
               "recordings"],
     "version": 2}]),
}
```

</div>
<div>

<p class="filename">the same write without it</p>

```text
400 InvalidInputError

commit refused: a write under a
namespace that requires a run names
its run (sjobod.run_id) and its
inputs (sjobod.inputs) …
```

</div>
</div>

**A project can demand it.** Set `sjobod.requires_run` on a namespace, and nothing beneath it takes rows without a run and its inputs. The run is stored inside the commit, so the two cannot be parted.

<!--
Without the rule a run is welcome but not required. Inputs are checked either way: a job can only name a table it may
read.

The other promise a table can hold is its data contract: the columns its owner says will stay. A commit that drops one is
refused with 409. Deck 5 walks a write through every check.

Sources: `docs/WRITE-GOVERNANCE.md`, `docs/getting-started/python.md`, `docs/DATA-CONTRACT.md`
-->

---

# So you can see where a table came from

<div class="shot wide">

![](assets/lineage.webp)

</div>

**Nobody drew this.** Each arrow is a commit that named its job and its inputs, at the versions it read.

<!--
Click a version on a line to open that commit. The same answer is a request away for a program:
GET /management/v1/table/{id}/upstream, and /downstream for what was made from it.

A table you may not see is left out, and the answer says that it is not complete.

Sources: `docs/LINEAGE.md`
-->

---

# The commit feed

![w:1000](assets/01-feed.svg)

<div class="cols">
<div>

```text
GET /management/v1/commit-events?since=0…

…
seq      2
subject  table:837646ad-c305-…
job      insert.research$bronze$recordings
version  2
author   dex~alice
```

</div>
<div>

**Ask what is new, and remember where you were.** The feed keeps seven days. An event may come twice, and never lacks the version to read.

You get the events of tables you may see.

</div>
</div>

<!--
The answer above is shortened to a few fields of its second event: a real one is an OpenLineage event in a CloudEvents envelope, signed by the catalog. Deck 7
shows one whole.

"Never lacks the version" holds for a write of rows. A change of the table's definition, such as a rename, is another
kind of event. The seven days are the setting nats.streamMaxAgeSeconds.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# Postgres

The database your platform already runs. The tables are not in it: it keeps what the catalog knows **about** them.

<div class="cols">
<div>

**Here it:**

* holds projects, warehouses, contracts and the trash
* keeps each commit's run and inputs
* holds the events that are still to be sent

</div>
<div>

**It can also:**

* make several changes **count together**, or not at all
* refuse what must never be true, such as two tables in one place

</div>
</div>

**Why:** when two requests change the same record, one statement in the database settles which of them did. A table's own commit still needs no database.

<!--
OpenFGA keeps its relations in Postgres as well, in a database of its own.

The programs log in with a login of their own that expires, given out by the secret store. Deck 10 is about these records.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# NATS JetStream

A message bus that remembers. What is published stays on it for a time, so a reader that was away can catch up.

<div class="cols">
<div>

**Here it:**

* carries each commit's event to the feed
* holds maintenance's list of tables to look at

</div>
<div>

**It can also:**

* deliver again what a reader did not finish
* set aside what can never be read

</div>
</div>

**Why:** a commit must not wait for anybody who listens. With the bus gone writes go on, and their events wait in Postgres until it is back.

<!--
A client never connects to the bus. The feed is the contract; what the bus looks like inside may change with any release.

The claim on this slide is drilled: all three nodes of the bus were taken down for 70 seconds, and commits went on.

Sources: `docs/RESILIENCE.md`, `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`
-->

---

# Maintenance

![w:1040](assets/01-maintenance.svg)

**It cleans, and it tells you what to build.** A few minutes after a commit it looks at the table. Heavy work is listed, with the exact options, and runs on compute you choose.

<!--
Each table is looked at about five minutes after a commit and at least once a day. Versions go once twenty of them can.

A dropped table waits in the trash, and can be taken back until its deadline.

`make maintain-due` runs what is on the list, for an estate with no job of its own yet.

Sources: `docs/MAINTENANCE-JOBS.md`, `services/maintenance`
-->

---

# A new project is two files in git

<div class="cols">
<div>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseProject
metadata: {name: research}
spec:
  id: research
  admins: ["dex~alice"]
  maintenancePolicy:
    retentionDays: 30
```

</div>
<div>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseWarehouse
metadata: {name: research}
spec:
  projectRef: {name: research}
  id: research
  bucket: research
  deleteProfile: {mode: soft, graceDays: 7}
```

</div>
</div>

**The operator makes it so, and keeps it so.** What git declares can then only be changed in git: the catalog refuses anybody who tries another way, and names the declaration.

<!--
Tables are not declared here. They are data, and belong to the people who write them.

Roles and grants have a file of their own kind each, so a pipeline's right to write can live in the pipeline's own
repository.

Sources: `docs/OPERATORS.md`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

# The console

<div class="shot wide">

![](assets/table.webp)

</div>

**The same doors, for people.** Look at rows, versions and lineage, and give or take back access. It shows what you may see and no more.

<!--
Every picture of the console in this series is made by the console's own test suite, so it cannot show a page that is no
longer there.

Hiding a button is a courtesy. The refusal is the catalog's.

Sources: `docs/getting-started/console.md`
-->

---

# Where the state lives

<table class="plain">
<tr><td></td><td></td><td><strong>holds</strong></td><td><strong>if it is lost</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>S3 store</td><td>every table: rows, versions, indexes</td><td>the data is gone. Back this up first</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-database.svg" alt=""></td><td>Postgres</td><td>the catalog's records, and everybody's rights</td><td>the files remain, and nobody may open them until it is restored</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>Secret store</td><td>signing keys, and what database logins are made from</td><td>no service can sign in anew</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-radio.svg" alt=""></td><td>NATS</td><td>seven days of events, and the list of upkeep</td><td>a follower starts again from the tables themselves</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-door-open.svg" alt=""></td><td>Sjöbod's own pods</td><td>nothing</td><td>they start again</td></tr>
</table>

**Two things need a backup, taken at one point in time:** the store and the database.

<!--
"At one point" matters: a database that is newer than the store names files that are not there. The runbook closes the
lakehouse for writing, waits until every key given out has ended, and takes both.

How fast that must go, and how much may be lost, is not stated by Sjöbod: it is the platform's to decide.

Sources: `docs/DURABILITY.md`, `docs/runbooks/RUNBOOK-restore.md`
-->

---

# Follow one table

![w:1080](assets/01-follow.svg)

**Seven steps, and nobody wrote any of it down by hand.**

<!--
The versions, the refusal, the event and the answer in step 7 are the catalog's own, from the run this deck was made from.
Step 4 is what a job would do there: that run cut up no sound. The tables are research$bronze$recordings and
research$silver$segments, and the silver namespace carries the rule that a write names its run, which is why step 5 is
refused.
-->

---

# Where to go next

<table class="plain">
<tr><td></td><td></td><td><strong>decks, in this order</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-workflow.svg" alt=""></td><td>I write pipelines</td><td>Bring your own pipeline · Lance, underneath · Provenance and events · How a table ages</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-server.svg" alt=""></td><td>I run the platform</td><td>Who may do what · Installed from git · When things break · The catalog's records</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>I answer for the data</td><td>A write, end to end · Who may do what · Provenance and events · Erasing a person</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-code.svg" alt=""></td><td>I will change the code</td><td>all of them, as they are numbered</td></tr>
</table>

**Or start by using it:** the page "Use Sjöbod from Python" takes you from a token to a table with its lineage.

<!--
Say plainly that Sjöbod is a work in progress and holds no production data yet.
-->

---

<!-- _class: lead -->

# Any questions?
