---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Erasing a person"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 9 of 13" -->

# Erasing a person

## The catalog reads the stored rows itself, and names whatever still holds them

<!--
BEFORE THIS IS SHOWN: have the legal wording checked. This deck says what the system does. It makes no claim about what
any law asks for, and does not say that using it is enough. The deadline of 30 days is only a setting.

The listener knows deck 1, from deck 3 what a version, a tag, a branch and a deleted row are, from deck 7 how a table is
known to be made from another, and from deck 8 how old versions are removed.

The requests, answers and rows were captured on 2026-12-27 from the catalog itself, with a real Postgres and a real
OpenFGA behind it and a stand-in object store. The person is made up: speaker-4071. Days were passed by moving the
clock of the catalog's timer, not by waiting.

Sources: `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`, `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`
-->

---

# "Delete me" meets files that never change

![w:1040](assets/09-delete-me.svg)

**What makes a table safe to read also makes it slow to forget.** A delete makes a new version, and every version before it is still there.

<!--
This is the same property that deck 3 praised: nobody's reading is disturbed by a write, and last week can be opened again.
A person's rows are in last week too.

Sources: `lance_docs/lance/format/table/versioning.md`
-->

---

# Where one row can live

![w:1040](assets/09-where.svg)

**One row, seven places to look.** Forgetting one of them means that the person is still there.

<!--
An index is a sorted copy of the values, so it holds the name by itself. A branch shares the files of the version it was
cut from, and then adds its own.

In the captured run, two rows of one person were in two data files and in two files of an index of recordings, and in
one file of segments.

Sources: `services/catalog/src/catalog/services/erasure.py`, `docs/adr/0100-an-erasure-is-verified-on-bytes-index-segments-held.md`
-->

---

# A delete is not an erasure

<table class="plain">
<tr><td><strong>after this step, on recordings</strong></td><td><strong>rows a reader finds</strong></td><td><strong>files holding the name</strong></td></tr>
<tr><td>nothing yet</td><td>2</td><td>4</td></tr>
<tr><td>the rows are deleted, the index is dropped</td><td>0</td><td>4</td></tr>
<tr><td>the files are rewritten on main and the branch, old versions removed</td><td>0</td><td>0</td></tr>
</table>

**After a delete the table looks clean, and not one byte is gone.** A search says "no such person", and the files still say who it was.

<!--
Measured: every object under the table's folder was read and searched for the text speaker-4071. After the delete it was
still in the same two data files and the same two index files.

A delete in Lance writes a small file that says "skip these rows", and leaves the data file alone. The row counts are
those of main.

Sources: `lance_docs/lance/format/table/versioning.md`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# An erasure is an obligation

<p class="filename">POST /management/v1/table/research$bronze$recordings/erasure, sent by Alice</p>

```json
{"predicate": "speaker = 'speaker-4071'"}
```

<p class="filename">the answer, 202</p>

```json
{"obligation_id": "c8287efa50ce49e3aec3396064b7b28d", "state": "open",
 "refs": {"main": 3, "relabel": 3}, "requested_by": "user:dex~alice",
 "requested_at": "2026-12-27T10:10:58.778573Z",
 "deadline": "2027-01-26T10:10:58.778573Z", …}
```

**Asking deletes no row.** It writes down that somebody owes this, for main and for every branch, and it stays open until the catalog has checked it.

<!--
A predicate is the condition that finds the person's rows. The catalog tries it on the table first: one that names a
column that is not there was answered 400, "No field named speker. Did you mean 'speaker'?", and nothing was written down.

Two things do happen at once. Lance's own cleanup is switched off on every branch, since the job's commits would be
refused with it. And deleted branches that could still be restored are destroyed.

Sources: `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# We do not store what we were asked to forget

<p class="filename">the row in the catalog's database, sjobod.erasure_obligations</p>

```json
{"table_name": "research$bronze$recordings", "state": "open",
 "predicate_digest": "33f0c13fb29e226657c977fe07e38411579b7510a13554ec3e84da8112ffd440", …}
```

<p class="filename">the same row once the obligation is released</p>

```json
{"table_name": "research$bronze$recordings", "state": "released",
 "predicate_digest": null, …}
```

**The catalog never writes the name down, only a fingerprint of the condition.** You send the condition again at each check, so keep it yourself until the end.

<!--
The fingerprint (a SHA-256 digest) is there so that nobody can pass the check with an easier question. Sent with
speaker-1001 the check was refused, 400: "the predicate is not the one erasure obligation … was recorded with". Without
that, a condition that matches nobody would always come out clean.

It is wiped at the end because a short name can be guessed: anybody could try names until the fingerprint fits.

The one who sends it should also keep the name out of the table's history: a plain `delete` with the name in its
condition writes that condition into the table's own log. The job deletes by row number.

Sources: `services/catalog/src/catalog/services/erasure_obligations.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# The clock

![w:1040](assets/09-clock.svg)

**A missed deadline is shown, and nothing acts on it.** No row is deleted on day 30, and the obligation does not go away.

<!--
30 days is the shipped value of `catalog.erasure.deadlineDays`. It is a number your platform sets, and which number is
right is not for this deck to say.

Nobody can move the deadline of one obligation. The list of obligations puts the earliest first and marks one that is late
with "overdue": true.

Why does the catalog not do it itself when time runs out? It has no compute for that, and a half-done rewrite of somebody's
table would be worse than a late one.

Sources: `chart/values.yaml`, `services/catalog/src/catalog/services/erasure_obligations.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# Your job rewrites, the catalog verifies

![w:1000](assets/09-verifies.svg)

**The one who does the work is not the one who says it is done.** The catalog reads the store for itself and believes no report.

<!--
The job runs on your compute and needs two rights: to write, and to maintain. The steps for each branch: find the rows'
numbers, delete by number, drop the indexes, compact with every deleted row taken out
(`materialize_deletions_threshold: 0.0`). It builds its indexes again after the release, so searches are slower
in between.

The door is the same for a person: in the capture Bob ran the job and asked for the checks. Alice had asked for the
erasure.

Sources: `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# Verified on bytes

![w:1040](assets/09-bytes.svg)

**Released means: clean, except for old versions that a tag still holds.** The check uses no index, and counts the rows that a delete has only hidden.

<!--
"Clean" is the newest version of main and of every branch, with every table made from this one promised too. If an old
version is left under a tag, the answer says "complete": false and names the tag, and the obligation is released all the
same. In rare cases a branch holds an old version in this way. The tag's own slide comes a little later.

Why no index: one that was rebuilt after the delete does not show the hidden rows, and the check would believe it.

Why an index built since the request proves nothing: whoever builds it also writes what it says about itself, and an old
one can be copied and passed off as new. So the rule is simple: drop them all, rebuild after the release.

"On bytes" means that Lance is made to read the stored rows, hidden ones too. The catalog does not search the raw files for a
text; that search was ours, to prove the example.

Sources: `services/catalog/src/catalog/services/erasure.py`, `docs/adr/0100-an-erasure-is-verified-on-bytes-index-segments-held.md`
-->

---

# What "not yet" looks like

<p class="filename">after the rows were deleted on main only; three of the ten open places</p>

```json
{"surface": "compact:main", "outcome": "failed",
 "detail": "main@5 holds the subject's rows behind a deletion vector, their bytes still in
            its data files: the job compacts the fragments holding them …"}

{"surface": "branch:relabel", "outcome": "failed",
 "detail": "relabel@3 still answers the predicate: the job deletes the subject's rows …"}

{"surface": "tag:reviewed", "outcome": "skipped",
 "detail": "kept: not every head is clean, so dropping it could destroy a reproducibility
            pointer while the subject stays"}
```

**The answer is a list of what to do next.** The status is 200 all the same, so read whether it is settled, not whether it succeeded.

<!--
Captured, with the ends of two sentences left out. A surface is a place where the person can be: a branch, its files, its
index, a tag, the history, a table made from this one. The field to read is report.settled: true releases the
obligation. report.complete is stricter: it is false while a tag still holds something. Only complete means that no
version the catalog keeps has the person in it.

"Deletion vector" is Lance's word for the small file that says which rows to skip. "Head" is the newest version of main or of a branch.

Once everything was clean, the tag was removed with the old versions, because the version it named showed the person's rows.
So a tag does not protect a version from an erasure.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`
-->

---

# The tables made from it

![w:1040](assets/09-made-from.svg)

**A person does not stay in one table.** The catalog knows what was made from recordings, and each of those tables holds the obligation open.

<!--
It knows because every commit can name the tables it read, and the catalog keeps that. Deck 7 is about it. The chain is
followed to its end.

The catalog cannot do the rest by itself: the next table may keep the person under another column, or not at all. Somebody
who knows that table has to say so.

Somebody who may not see one of these tables gets only a number of them, no names.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

# Each of them gets its own obligation

![w:1000](assets/09-follows.svg)

**The first waits until the others are promised, not until they are done.** From then on each one has its own deadline and its own check.

<!--
This is easy to get wrong when explaining it: in the capture recordings was released while segments still held the name.
Read the whole list of obligations before telling anybody that all is done.

"Follows" matters: an obligation on segments that somebody recorded for another person does not count. The new
one has a condition of its own, since its columns are its own.

If a table made from recordings comes to light after the release, the obligation shows it and an alert is raised
(`ErasureDerivedAfterRelease`).

Sources: `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`, `services/catalog/src/catalog/services/erasure_derived.py`, `deploy/alerting/rules.yml`
-->

---

# When a tag is in the way

![w:1000](assets/09-tag.svg)

**Released in step 3, and the bytes are there until step 5.** Someone may still need what the tag names, so they are told first. Nobody can stop or move the date.

<!--
A second capture. Here somebody had deleted the rows long before, in the ordinary way, and had then tagged that version.
No reader sees the person in it, and the bytes are in its files. The answer said:
"pinned_by": [{"ref": "tag:reviewed", "holds": "main@2"}], "settled": true, "complete": false.

A tag whose version does show the rows is removed at once, with no notice.

A branch can hold a version in the same way. Then the branch is deleted and made again from the newest version of main, and
its own commits are lost. Seven days is `catalog.erasure.releaseGraceDays`.

In the capture the timer did nothing on day 6 and deleted the tag on day 7. The bytes were still there right after, and
step 5 is easy to miss. A pass of maintenance would remove the version too, but only once 20 old versions can go
(deck 8), and on a quiet table that may never be. Tried: with 19 old versions that could go, a pass removed none; with 20 it
removed them all, and the name with them. Under a policy that keeps everything, no pass ever does. No alert and no field
of the obligation says that the bytes are still there. So Alice asked at `POST /management/v1/table/{id}/maintenance/run`, to keep one
version: one old version went, and no file held the name after it. Steps 1 to 4 and step 5 were captured on two runs of the same story.
Recording the erasure once more and having it checked removes the version too.

Sources: `docs/adr/0138-an-erasure-rebases-a-pinning-branch-after-a-seven-day-notice.md`, `services/maintenance/src/maintenance/services/table_pass.py`, `services/catalog/src/catalog/api/erasure_release.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# The trash, clones and hidden branches

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-git-branch.svg" alt=""></td><td>A deleted branch that could come back</td><td>Is destroyed when the obligation is recorded, before its deadline.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>A dropped table that was made from this one</td><td>Holds the obligation open until its bytes are gone, or until it is brought back and gets an obligation.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td>A registered shallow clone of this table</td><td>Holds it open until the clone is dropped, whichever version it reads.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>The person's files in another place</td><td>Holds it open. The catalog finds them, and deletes nothing outside the table's folder.</td></tr>
</table>

**Out of sight is not gone.** Each of these is ended or keeps the obligation open. Only an old version under a tag does neither, as on the slide before.

<!--
The second row meets a setting from deck 8: the bytes of dropped tables stay until the platform turns on the purge
(`maintenance.trashPurge`, off as shipped). With it off, bring the table back before its deadline, and then record an
obligation on it or drop it with its bytes. After the deadline nobody can bring it back, and only the purge ends the wait.

A clone holds the obligation open even when the version it reads never had the person in it: the catalog does not look, and
it does not break somebody's clone.

Recording an erasure on a table with hidden branches ends work that somebody could still have restored. It is in the audit
trail, one line for each branch.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/services/erasure_derived.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `chart/values.yaml`
-->

---

# Who may ask, who may check

<table class="plain">
<tr><td></td><td><strong>needs</strong></td><td><strong>such as</strong></td></tr>
<tr><td>record an obligation</td><td>the right to drop the table</td><td>Alice, its owner</td></tr>
<tr><td>do the work</td><td>the rights to write and to maintain</td><td>Bob, or a job's own account</td></tr>
<tr><td>ask for the check, see the list</td><td>the right to maintain</td><td>Bob, and Alice</td></tr>
</table>

<p class="filename">Bob tries to record one</p>

```json
{"title": "PermissionDeniedError", "status": 403, "code": 15,
 "detail": "can_drop required on table:research$bronze$recordings"}
```

**Asking for an erasure is as serious as dropping the table.** It ends history, tags and branches that others may rely on.

<!--
The list, GET /management/v1/erasures, holds only the obligations of tables the caller may maintain. It does not say who the
person was; nobody can look that up in it.

An obligation whose table has since gone is not in the list, but its row is still in the database.

Sources: `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# What is kept as proof

![w:1040](assets/09-proof.svg)

**You can show what was checked and when, and not for whom.** The number of the obligation is what ties it to the request in your own files.

<!--
The proof says that at a given moment the catalog read every version it kept and found nothing, or named what was still
held. It is a statement by this system about this table.

The proof says "released", which is not yet "no bytes left": if a tag was in the way, the obligation still names it. The
answer to the check is the only place that says "complete", so keep that answer.

The obligation's row in the database is never deleted, also when the table goes. The audit trail and the events live as long as your
platform keeps them.

Sources: `packages/lakehouse/src/lakehouse/governed/audit_records.py`, `services/catalog/src/catalog/services/erasure_obligations.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Where the state lives

<table class="plain">
<tr><td></td><td></td><td><strong>where</strong></td><td><strong>for how long</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scroll-text.svg" alt=""></td><td>the obligation</td><td>a row in the catalog's database</td><td>for good</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-fingerprint.svg" alt=""></td><td>the fingerprint of the condition</td><td>in that row</td><td>until the release</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td>a tag waiting for its seven days</td><td>a second row under the first</td><td>until the tag is deleted</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td>the bytes that tag kept</td><td>in the store, and in no row</td><td>until old versions are removed</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-user.svg" alt=""></td><td>the condition itself, with the name</td><td>with you</td><td>your choice</td></tr>
</table>

**A lost pod loses nothing: the next one reads the same rows.** But once the tag is deleted, no row keeps track of the bytes it held.

<!--
The second row is why a release that fails halfway is finished later: it says which tags and branches are still to go, and
the timer looks every five minutes (`catalog.erasure.releasePeriodSeconds`). One that keeps failing raises an alert,
`ErasureReleaseFailing`.

Sources: `services/catalog/src/catalog/services/erasure_release.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `deploy/alerting/rules.yml`
-->

---

# Follow one erasure

![w:1040](assets/09-followed.svg)

**Each square is a file with the person's name in it.** The squares go when the files are rewritten and the old versions are removed, never before.

<!--
All real, from one run. Alice asked; Bob's job did the work and asked for each check.

No old version was left under a tag here, so released and "no bytes left" came together.

The checks up to step 3 removed ten old versions of recordings and its branch, 17 128 bytes in all, and the tag. After step 4 recordings is
released, with segments still to do. After step 5 no file of either table had the text.

What was left of recordings: the three rows of the other speakers, as before.

Sources: `services/catalog/src/catalog/services/erasure.py`, `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`
-->

---

# What a release does not promise

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-tag.svg" alt=""></td><td>Bytes that a tag kept</td><td>They can outlive the release, with no end date, until somebody has old versions removed.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>Older copies in the store</td><td>If your bucket keeps deleted objects for a while, it keeps these too.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-database.svg" alt=""></td><td>Backups</td><td>They are your platform's, and nobody asks them.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-users.svg" alt=""></td><td>What a reader took home</td><td>An export, a notebook, a model that was trained on it.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td>A table whose job named no input</td><td>Nobody knows that it was made from this one.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-help.svg" alt=""></td><td>Rows your condition does not find</td><td>A name spelled another way, or a voice in a sound with no name beside it.</td></tr>
</table>

**It speaks for the tables, and for the condition you gave.** The rest is for people to settle, and this is the list to start from.

<!--
The first row: the catalog deletes the tag on its date, and maintenance removes the version only when 20 can go together.

A smaller one: files under seven days old that no version names are not looked at by the check, since a commit may still
be running.

Requiring every write to name its inputs (a rule on a namespace, deck 7) closes the row about the job with no input, for the tables it covers.

This is again a list of what the system does. Whether it is enough in a given case is a question for whoever is
responsible for that.

Sources: `services/catalog/src/catalog/services/erasure.py`, `docs/DURABILITY.md`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

<!-- _class: lead -->

# Any questions?
