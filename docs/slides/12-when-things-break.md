---
marp: true
theme: sjobod
paginate: false
lang: en
title: "When things break"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 12 of 13" -->

# When things break

## Writes stop or wait, and no commit is lost

<!--
For people who run the platform and are on call. It assumes deck 5 (how a write is made), deck 8 (maintenance) and deck 11
(what is installed, and which services belong to the platform).

Sources: `docs/RESILIENCE.md`, `docs/DURABILITY.md`

Two kinds of evidence are used, and each slide says which. The drills are recorded: they ran in CI on 2026-12-26 against
a whole installation, and their results stand in docs/RESILIENCE.md. The answers with a status and a body were captured on
2026-12-27 from the catalog itself in the test stack, with a real Postgres and a real OpenFGA, a stand-in object store and
a stand-in bus. No cluster was used for this deck.
-->

---

# What must never happen

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-git-commit-horizontal.svg" alt=""></td><td><strong>A commit is lost</strong></td><td>somebody was told "version 7", and version 7 is not there</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td><strong>A commit is there twice</strong></td><td>the same rows, counted two times</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td><strong>History and provenance disagree</strong></td><td>a version that nobody made, or a run that made nothing</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td><strong>A check is skipped</strong></td><td>a request let in because nobody could be asked</td></tr>
</table>

**Being unavailable is allowed; these are not.** When Sjöbod cannot do something safely, it says so and does nothing.

<!--
This is the list to hold every later slide against. A refusal costs somebody a retry. Each of these four costs trust in
the data, and some cannot be repaired afterwards.

Each drill in this deck ends with the same comparison: every version in the table's history is a commit that the test
made, with the run it named, and the catalog owes the bus nothing.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `docs/RESILIENCE.md`
-->

---

# What happens when each part goes away

![w:1060](assets/12-ways.svg)

**Three kinds of dependency.** The first stops the work, the second gives you some time, and the third is only noticed later.

<!--
All seven are services your platform runs.

A program that already has a key reads its files straight from the store until the key ends, whatever happens to the
catalog, OpenFGA or Postgres.

With sign-in away nobody gets a new token. The catalog goes on accepting the tokens people already have, until each one
ends.

With Postgres away the catalog answers 503 for commits and for the doors of a project's warehouses. That comes from the
code and the runbook. It is not one of the recorded drills.

Telemetry can be lost: until the gateway has taken them, records wait only in the memory of the pod.

Sources: `docs/RESILIENCE.md`, `docs/runbooks/RUNBOOK-oncall.md`, `docs/adr/0215-each-service-exports-its-telemetry-to-the-platforms-gateway-as-itself.md`
-->

---

# Take away the store

<p class="note">Recorded drill, CI, 2026-12-26</p>

![w:1060](assets/12-store.svg)

**A write that cannot be finished is refused, and never half made.** Nothing of it shows afterwards.

<!--
The 60 seconds are a limit worked out from the catalog's own time-outs for the store at their default values, and not a
measured waiting time. The answer is 503, code 17, and the drill fails if the catalog gives none within the limit.

The whole drill took 30 seconds, from taking the store away to the last check. That is not a recovery time.

Files that a refused write left behind belong to no version. Maintenance finds and removes them, which is deck 8.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Take away OpenFGA

<p class="note">Recorded drill, CI, 2026-12-26</p>

![w:1080](assets/12-openfga.svg)

**"I could not ask" is not the same answer as "no".** A 403 would send somebody looking for a grant that is not missing.

<!--
The whole drill took 31 seconds, outage and recovery together.

Within about ten seconds of an outage the catalog's pods also say that they are not ready. Kubernetes then sends them no
requests, and callers get a 503 from the Gateway in front instead of from the catalog.

The same answer was captured in the test stack, by stopping OpenFGA: 503, code 17, after about two seconds, and an audit
record with the outcome failure and the reason authz_unavailable.

Sources: `docs/RESILIENCE.md`, `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `docs/runbooks/RUNBOOK-oncall.md`
-->

---

# Take away the bus

<p class="note">Recorded drill, CI, 2026-12-26, and captured in the test stack</p>

![w:1040](assets/12-bus.svg)

**Work goes on, and is announced late.** The commit never waited for the bus. What the bus was owed is a row, and a row survives a restart.

<!--
In the drill all three servers of the bus were away for 70 seconds. Two commits and a grant were made in that time, and
all were announced afterwards. No pod was restarted. The whole drill took 131 seconds.

The same thing in the test stack, one step at a time. With the bus away an insert answered 200 and "version": 4. The table
sjobod.events_owed held four rows: three said "sent" and the new one "owed". The commit feed showed three events. After
one turn of the relay the fourth row said "sent" and the feed showed four.

The relay is the timer in the catalog that sends what is owed. Deck 7 follows an event all the way.

Sources: `docs/RESILIENCE.md`, `services/catalog/src/catalog/api/events_relay.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# Take away sign-in, then the secret store

<p class="note">Recorded drills, CI, 2026-12-26</p>

![w:1080](assets/12-sign-in.svg)

**The catalog needs both only now and then, so it can go on for a time without them.** When it has no keys to check a token with, or no key to sign with, it says so and commits nothing.

<!--
Sign-in: the catalog fetches the public keys again every five minutes, and keeps the ones it has when a fetch fails. So a
catalog that is running goes on checking tokens for as long as people have tokens that are still good. One that starts
during the outage has no keys, and answers 503. The drill restarts the catalog to bring that about. It took 135 seconds.

Somebody without a token cannot get one while the service is away, whatever the catalog does.

Secret store: the catalog signs each event it announces, with a key it reads from there. Its login lasts 15 minutes by
default, and the key is dropped at the next look after that, up to five minutes later. An event that cannot be signed
cannot be announced, so the write is refused before the commit. The drill used a login of two minutes and took 294 seconds.

Sources: `docs/RESILIENCE.md`, `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`
-->

---

# Kill the catalog in the middle

<p class="note">Recorded drill, CI, 2026-12-26</p>

![w:1040](assets/12-killed.svg)

**A commit that was answered is there.** A program that got no answer looks at the table before it tries again.

<!--
Killed means SIGKILL: the process gets no time to finish anything. The drill repeats the kill until at least one writer has
lost an answer, and fails if none did, so that it always tests the hard case. It took 53 seconds.

It works because a version is one small file that the store lets only one writer create. Either the file is there and the
version exists whole, or it is not.

How a program looks: the provenance of each new version names the run that made it. An Idempotency-Key on the request does the same job
for the doors that take one, and gives the first answer again.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`, `lance_docs/lance/format/table/transaction.md`
-->

---

# The drills, side by side

<table class="plain">
<tr><td></td><td><strong>taken away</strong></td><td><strong>a request meanwhile</strong></td><td><strong>afterwards</strong></td><td><strong>whole run</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>S3 store</td><td>503</td><td>accepted</td><td>30 s</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>OpenFGA</td><td>503</td><td>accepted</td><td>31 s</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-radio.svg" alt=""></td><td>the bus</td><td>accepted</td><td>announced</td><td>131 s</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-fingerprint.svg" alt=""></td><td>sign-in</td><td>accepted, then 503</td><td>accepted</td><td>135 s</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>secret store</td><td>accepted, then 503</td><td>accepted</td><td>294 s</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-door-open.svg" alt=""></td><td>the catalog</td><td>no answer</td><td>accepted</td><td>53 s</td></tr>
</table>

**Nothing committed was lost in any of them.** The last column is the length of the drill, outage included, and not the time it took to recover.

<!--
Recorded in CI on 2026-12-26. The drills run against a full installation on every push.

The time is mostly how long the outage was made to last. The bus was away for 70 of its 131 seconds, and the secret store
drill waits for a two-minute login to run out.

In the sign-in row, the 503 came after the drill had restarted the catalog, and was the answer to opening a table. The
write before the restart was accepted.

Postgres is missing from the table, because no drill takes it away.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# Many writers, one table

<table class="plain">
<tr><td></td><td><strong>what was done</strong></td><td><strong>what must be true</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-users.svg" alt=""></td><td>8 threads create the same file, 5 times over</td><td>exactly one wins each time</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-ban.svg" alt=""></td><td>somebody creates it again, late</td><td>refused with 412, and the file is unchanged</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>8 programs add 100 rows each to one table</td><td>800 rows, none missing, none twice</td></tr>
</table>

**The store decides which writer wins, so the store has to be tested.** One that accepts the second writer would lose a commit without an error anywhere.

<!--
This is `make e2e-cas`. Run it against your own store before you trust it with the lakehouse. The test fails if any of the
three does not hold.

A recorded load run shows the price of many writers on one table. On 2026-12-20, 16 writers appended to a single table for
210 seconds: 198 appends landed, and 59 were given up after losing the race too often. Nothing was lost or doubled, but a
writer has to expect to be told to try again. Fewer and larger appends are the remedy.

Sources: `tests/e2e-py/test_object_store_cas_e2e.py`, `docs/DURABILITY.md`, `docs/load/2026-12-20-rev282.md`
-->

---

# A pod that tells the truth

<div class="cols">
<div>

<p class="filename">GET /readyz, all well: 200</p>

```json
{"status": "ready",
 "components": {
   "store": "healthy",
   "openfga": "healthy",
   "database": "healthy",
   "bus": "healthy"}}
```

</div>
<div>

<p class="filename">GET /readyz, OpenFGA stopped: 503</p>

```json
{"status": "unhealthy",
 "components": {
   "store": "healthy",
   "openfga": "unavailable",
   "database": "healthy",
   "bus": "healthy"}}
```

</div>
</div>

**A pod that is not ready gets no requests, and is left running.** `GET /livez` answered 200 both times, since a restart would not bring OpenFGA back.

<!--
Captured in the test stack; one more field, which names the catalog's root folder, is left out.

Kubernetes asks both questions. A pod that fails the first gets no requests. A pod that fails the second is restarted.

The store and OpenFGA decide whether the catalog is ready, since almost nothing works without them. So does the key it
signs events with: a pod that has none is not ready. The bus, the secret store and the database are reported and decide
nothing themselves: with one of them away the answer is 200 and "degraded". The signing key and that third answer are
read from the code.

The answer comes from memory. Each dependency is read in the background every five seconds, so asking often costs nothing
and a slow dependency cannot make the probe itself time out. A pod that is about to stop answers 503 "shutting_down", and
was seen to do so here.

Sources: `packages/lakehouse/src/lakehouse/process/probes.py`, `packages/lakehouse/src/lakehouse/process/health.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `docs/adr/0203-a-lakehouse-process-tells-the-truth-about-itself.md`
-->

---

# A loop that dies takes its process with it

![w:1080](assets/12-loop.svg)

<p class="filename">The last line of a process whose loop was made to fail</p>

```text
CRITICAL background_work_ended loop=catalog-events-relay
```

**A pod that answers but has stopped half its work is the worst kind.** It looks well, and nobody comes to help.

<!--
The catalog and maintenance do much in the background: sending events, finishing steps, cleaning up. Each such loop is
watched. If one ends while the process should be serving, the process ends too, and Kubernetes starts it again.

The line and the exit code 70 were captured on 2026-12-27 with the real supervisor and a small loop written to fail; the
line is shortened to its message and one field. The process waits up to three seconds for its last records to leave.

An error inside one request does not do this. The caller gets a 500, and the process serves on.

Sources: `packages/lakehouse/src/lakehouse/process/supervision.py`, `docs/adr/0203-a-lakehouse-process-tells-the-truth-about-itself.md`
-->

---

# After five minutes, an answer

![w:1040](assets/12-deadline.svg)

**The catalog stops the waiting, not the work.** It says what it does not know. The work runs on to its end, so it can still tidy up after itself.

<!--
Captured with the limit set to 3 seconds instead of 300, and an upload that took 6: 503, code 17, "the request did not
finish within 3 s and runs on; its outcome is unknown, so read what it changes before retrying it". The rows of that upload
were not in the table afterwards.

The 500 side is read from the code and was not captured. An answer that has already begun, such as a long download, has no
limit.

After the 503 the catalog refuses a commit to its database that had not begun. A commit of a table can still land after it,
which is why the text says to look first.

The setting is catalog.requestDeadlineSeconds.

Sources: `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `docs/adr/0203-a-lakehouse-process-tells-the-truth-about-itself.md`
-->

---

# Saying no under load

<p class="filename">An insert, while the catalog already holds as many as it may</p>

```text
HTTP/1.1 429
Retry-After: 1
Content-Type: application/problem+json
```

```json
{"title": "ThrottlingError", "status": 429, "code": 21,
 "detail": "the catalog is at its concurrent-write capacity; retry with backoff, or write large
            payloads directly to object storage with vended credentials"}
```

**A catalog that is full says so at once.** Nothing was changed, and the answer says when to come back. The same insert was accepted as soon as the first was done.

<!--
Rows sent in a request pass through the catalog's memory, so it limits how many such writes it holds: 8 at once or
512 MiB together, for each pod, unless the chart is told otherwise. Pages of the commit feed have a limit of their own.

Captured in the test stack with the limit set to one, and a slow upload holding that place. The refusal came within a few
milliseconds. The row count was the same before and after. The long line is broken here.

In a recorded run on 2026-12-19, with 16 workers for ten minutes on one pod, no write was refused in this way and 85 pages
of the feed were.

Sources: `services/catalog/src/catalog/api/load_shed.py`, `chart/values.yaml`, `docs/load/2026-12-19-mixed.md`
-->

---

# Telemetry goes to the platform

![w:1060](assets/12-telemetry.svg)

**Sjöbod sends, and your platform keeps.** Each pod proves who it is with a short-lived token from Kubernetes, so there is no key to store or to leak.

<!--
Telemetry is what a program tells about itself: log lines, traces (the steps of one request, with times) and figures
(counts and durations over time). It is sent in the OpenTelemetry format, which most platforms accept.

The gateway, the stores and the dashboards are not part of Sjöbod. A set of them exists for development only.

The gateway should take audit records only from Sjöbod's own identities, or anybody who can send could write to the audit
trail.

What is on its way can be lost: it waits in the pod's memory until the gateway has taken it.

Sources: `docs/adr/0215-each-service-exports-its-telemetry-to-the-platforms-gateway-as-itself.md`, `packages/lakehouse/src/lakehouse/governed/otlp_identity.py`
-->

---

# Which question goes where

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-activity.svg" alt=""></td><td>Is something wrong, and since when?</td><td><strong>figures</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-waypoints.svg" alt=""></td><td>Why was this one request slow?</td><td><strong>its trace</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scroll-text.svg" alt=""></td><td>What did the catalog say when it failed?</td><td><strong>logs</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>Who was refused, or given access?</td><td><strong>the audit trail</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td>Who wrote this version, and from what?</td><td><strong>the catalog</strong>, not telemetry</td></tr>
</table>

**One id joins them.** Every refusal from the catalog carries the request's trace id in the field `instance`; the same id is on its trace, its log lines and its audit record.

<!--
So the best thing a user can send you is the whole error, and not a picture of half of it.

The last row matters when somebody wants to keep telemetry for years "for the history". The history of the data is kept by
the catalog in its database. Telemetry can be thrown away after some weeks.

In the captures for deck 6, the refusal Bob got and its audit record carry the same id, 1846d9a6033ff29ad9af7b5a916ca218.

Sources: `packages/lakehouse/src/lakehouse/governed/audit.py`, `packages/lakehouse/src/lakehouse/problems/envelope.py`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# An alert, and the test that proves it fires

<div class="cols">
<div>

<p class="filename">deploy/alerting/rules.yml</p>

```yaml
- alert: CatalogEventsOwedAging
  expr: max(catalog_events_owed_
        oldest_age_seconds) > 300
  for: 5m
  labels:
    severity: critical
    service: catalog
```

</div>
<div>

<p class="filename">deploy/alerting/rules_test.yml</p>

```yaml
values: "0+60x20"
alert_rule_test:
  - eval_time: 10m
    alertname: CatalogEventsOwedAging
    exp_alerts: []
  - eval_time: 11m
    alertname: CatalogEventsOwedAging
    exp_alerts: [ … ]
```

</div>
</div>

**An event has waited too long, and somebody should know.** The test feeds the rule a made-up series: at 10 minutes it is quiet, at 11 it fires.

<!--
The rule reads: the oldest event the catalog still owes the bus is more than 300 seconds old, and has been for five
minutes. The series starts at 0 and grows by 60 seconds a minute, so it passes 300 after minute five.

There are 73 rules in the file: 17 are critical and 56 are warnings. Sjöbod ships the rules and does not run them. Your
platform's alerting loads the file.

Both excerpts are quoted from the files. The rule's long line is broken, and the test's expected text is left out.

Sources: `deploy/alerting/rules.yml`, `deploy/alerting/rules_test.yml`
-->

---

# A page at night

![w:1080](assets/12-night.svg)

**The alert names its page in the runbook, and the page says what to do.** Here the only thing to repair is the bus.

<!--
A runbook is a set of written instructions for the person on call. Each entry has the same parts: the symptom, the cause,
how to find out, and what to do.

This is the entry "Events owed not sent", followed for the simplest of its causes. Two others are named there: the relay's
timer has stopped, or the catalog cannot read the key it checks a row with.

The scene is made up from the runbook. It is not a recorded incident.

Sources: `docs/runbooks/RUNBOOK-oncall.md`, `deploy/alerting/rules.yml`
-->

---

# Backup: one point in time

![w:1040](assets/12-backup.svg)

**Three stores have to agree, so nothing may change while they are copied.** A backup of each taken on a different night is not a backup of the lakehouse.

<!--
With the window open a write answers 503 and Retry-After: 60. Captured: "Catalog is in read-only maintenance mode; retry
after the window." A read in the same minute answered 200.

The wait is 900 seconds after the last pod from before the window has stopped. A key handed out just before could still be
used until then.

A store older than the databases has rows that name files which are gone. A store newer than the databases has versions
that nobody can say who made.

The copying is the platform's work, with its own tools. Sjöbod gives the window, the order of the steps and the check to make
afterwards: every file compared by name, size and checksum. The bus and the secret store are not in this backup.

Sources: `docs/runbooks/RUNBOOK-restore.md`
-->

---

# What is not proven

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td><strong>How long a restore takes</strong></td><td>No target is stated, for time or for lost data.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-database.svg" alt=""></td><td><strong>Postgres rolled back to a chosen minute</strong></td><td>Written down, never drilled. The same goes for a snapshot of the store.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td><strong>Postgres taken away</strong></td><td>No drill does it.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-server.svg" alt=""></td><td><strong>Your services</strong></td><td>The drills use the development versions of the store, the bus and the rest.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-radio.svg" alt=""></td><td><strong>Every announcement</strong></td><td>Two rare cases can lose one. Both are counted and raise an alert.</td></tr>
</table>

**What is proven is dump, copy and restore.** A lane builds an estate, backs it up, replaces both stores with empty ones and restores it.

<!--
The two cases. An insert sent without a key, cut short before the catalog had noted who made it: the version is there and
is counted, but not announced. And a maintenance report that could be neither signed nor stored. In neither is a commit
lost.

The proven form is `make backup-restore`. After the restore it checks every record, every access answer and every
provenance row against what was backed up.

If you need a recovery target, measure one on your own platform, with your own amount of data.

Sources: `docs/runbooks/RUNBOOK-restore.md`, `docs/RESILIENCE.md`, `docs/DURABILITY.md`
-->

---

# Follow one bad day

<p class="note">Recorded drill, CI, 2026-12-26</p>

![w:1060](assets/12-bad-day.svg)

**Nobody had to repair anything afterwards.** The people who wrote noticed nothing, and the people who listen heard about it late.

<!--
This is the bus drill again, step by step as the test does it. The test sees the grant in step 6 in the catalog's list of changes to
access and names, which is separate from the commit feed. After the last step shown it also appends once more and
waits until maintenance has handled every announcement.

Compare it with the first list in this deck. No commit was lost, none is there twice, history and provenance agree, and
every write was checked as usual, since OpenFGA was there all along.

Had it lasted longer than ten minutes, the alert two slides before the backup would have fired.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `docs/RESILIENCE.md`
-->

---

<!-- _class: lead -->

# Any questions?

<!--
Where to go next: deck 7 for how events are kept and sent, deck 10 for the steps a stopped request leaves behind, and
deck 11 for how it is all installed.

Sources: `docs/RESILIENCE.md`
-->
