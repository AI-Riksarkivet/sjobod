---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 9 of 13" -->

# Erasing a person

## The catalog reads the stored rows itself, and names whatever still holds them

<!--
BEFORE THIS IS SHOWN: have the legal wording checked. This deck says what the system does. It makes no claim about what any law asks for.

Assumes deck 3 (versions, tags, branches), deck 7 (how one table is known to be made from another) and deck 8 (cleanup). For data owners and lawyers, say
"a version is the table as it was after one change" before you start.

The numbers and answers were captured on 2026-12-29 from the catalog running on a real Postgres and a real OpenFGA. The object store and the bus were the
test suite's stand-ins. Days were passed by moving the clock that the timers read. The person is made up.
-->

---

# The person is in the answer, and in a file

![](assets/09-delete-1.svg)

<!--
A table of recordings. Row 2 is the person's. It lies in one data file, together with rows of other people. The magenta bar is that row, and it
keeps this colour through the whole deck. On every picture, ask one question: where is it still?

The rows are made up, and so is speaker-4071.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# The delete empties the answer and leaves the file

![](assets/09-delete-2.svg)

<!--
A query no longer returns the row. The file is as it was, byte for byte. The delete only wrote a small second file, a deletion file, that says
which rows to skip.

Lance never changes a file once it is written. That is what lets people read while others write. It is also why a deleted row stays.

In our run, 4 of the table's 15 files held the name before the delete. After it, the same 4 did.

Sources: `services/catalog/src/catalog/services/erasure.py`, `lance_docs/lance/format/table/transaction.md`
-->

---

# A rewrite makes a clean file beside the old one

![](assets/09-delete-3.svg)

<!--
This is a compaction. It copies the rows that stay into a new file. From now on the newest version names only the clean file.

The old one is still there, since the versions before this one name it.

A job must ask for this rewrite. By default Lance leaves a fragment alone when a tenth of its rows or fewer are deleted, so the job sets that
threshold to 0.

Sources: `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# The old file goes when no version needs it

![](assets/09-delete-4.svg)

<!--
Only a cleanup of old versions deletes the file. So the question of this deck is not whether the row was deleted. It is what still needs the file.
The next four pictures go through that.

The bucket may keep copies of deleted files itself, if the platform turned on object versions. Then the bucket's own rule decides when they go.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# Older versions still return the person

![](assets/09-holds-1.svg)

<!--
Each sheet is a version of the table that can be opened today. The job has done its work, and version 7 is clean. Versions 1, 2 and 3 are from before the
delete, and a query of any of them returns the person. Versions 4 to 6 were the steps of the job.

As drawn here, nothing but age keeps these three. A cleanup may take them. Now see what stops it.

The numbers of the versions are from our run. The clone, three pictures on, was not part of it.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# A tag keeps version 2

![](assets/09-holds-2.svg)

<!--
Somebody tagged version 2 to be able to find that exact data again. Cleanup leaves a tagged version alone.

The catalog looks at what a query of the tagged version returns. If it returns the person, the check deletes the tag, once the newest version of main and
of every branch is clean. If the rows are only hidden there, the tag gets seven days. If the version never held the person, the tag stays.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# A branch keeps the version it was cut from

![](assets/09-holds-3.svg)

<!--
The branch relabel was cut from version 3. As long as a version of the branch uses one of version 3's files, Lance keeps version 3.

A branch also has the person's rows of its own, so the job works on every branch and not only on main.

A deleted branch that could still be restored would be one more place. Those are deleted for good as soon as the erasure is asked for.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`
-->

---

# A clone reads version 1 through the same files

![](assets/09-holds-4.svg)

<!--
A shallow clone is a table of its own that has no copy of the data. It reads this table's files. When a clone is registered, the catalog puts a tag of its
own on the version that the clone reads.

The catalog never deletes that tag for an erasure, as the clone would break. The check answers held, and the erasure stays open until the clone is
dropped or deregistered.

Sources: `packages/lakehouse/src/lakehouse/records/clone_sources.py`, `services/catalog/src/catalog/services/erasure.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# An index keeps its own copy of the name

![](assets/09-index.svg)

<!--
An index is like the one at the back of a book: a sorted list of the names, with where to find them. A rewrite of the table does not rewrite that list
for sure. In our run the table was clean after the rewrite and the index file still had the name.

So the job drops every index that users made, and builds them again after the release. The catalog does not try to read index files. It accepts an index
only if a commit from before the erasure was asked for built it over the same fragments that it covers now, and their data is clean.

Sources: `services/catalog/src/catalog/services/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# A dropped column stays in its file

![](assets/09-column.svg)

<!--
Somebody drops the column speaker. No query can return it any more, and the values lie in the file as before. The same happens when a column gets another type:
the new values go to a new file and the old ones stay.

The catalog looks there too. It goes through the columns that the files have and the newest version does not, and asks the question of those that were, or may
have been, a column of the request. The verdict is called replaced. The job then updates every row of the fragments that the answer names, which writes them anew,
and compacts.

There are limits. A column that nothing ties to the request is not searched, and the report names it in unasked_columns. Read that list: it
does not keep the case open by itself.

Sources: `services/catalog/src/catalog/services/erasure_columns.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# Your job erases, and the catalog checks

![](assets/09-parties.svg)

<!--
Alice asks for the erasure. She needs the right to drop the table, can_drop, because in the end history, tags and some work on branches are deleted. Bob may write to the
table, and got 403 when he asked.

The rewrite is as big as the table, so it runs on your own compute, as all heavy work does. The catalog runs none of it. The job writes the new files itself, and
each of its commits goes through the catalog, which the picture leaves out.

Then the job asks the catalog to verify, for which it needs can_maintain. The catalog reads the stored files itself, and deletes the old versions that nothing keeps.
It does not take the job's word for anything.

Sources: `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# The catalog stores a fingerprint of the request

![](assets/09-digest.svg)

<!--
What is recorded is called an obligation: something is owed, by a date. The request names the person, so the text itself is not stored. The catalog keeps
its SHA-256, a fingerprint of the exact text.

Each check must bring the same text, letter for letter, or gets 400. The price is that the catalog cannot check on its own, on a timer.

A fingerprint of a short name can be guessed by trying names. It is therefore deleted when the obligation is released. The row stays, as the record that
somebody asked and when.

The 30 days are a setting, deadlineDays. When they pass, the list shows the obligation as overdue, and nothing else happens.

Sources: `services/catalog/src/catalog/services/erasure_obligations.py`, `services/catalog/src/catalog/core/rows.py`, `chart/values.yaml`
-->

---

# Deleting by name writes the name down again

![](assets/09-byname.svg)

<!--
Lance stores the condition of a delete in the history: once in the transaction file, once in the manifest of the new version. Delete by name, and there are
two more files with the name in them. In our run they were there.

So the job first looks up the row ids and deletes by those. Row ids count from 0, so the person's row is 1.

It is not fatal, since both files go when that version is cleaned up. But it is one more version that has to go.

Sources: `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`, `lance_docs/lance/format/table/transaction.md`
-->

---

# Ask the table, and nobody is there

![](assets/09-asked-1.svg)

<!--
After the delete the job could say that it is done, and any query would agree: 0 rows. Whoever checks an erasure with a query gets this answer.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# Ask the file, and the row is there

![](assets/09-asked-2.svg)

<!--
The catalog asks the same question with include_deleted_rows. Lance then ignores the deletion file and looks at every row in the data file. The row is found, so the verdict for this
version is hidden, and the obligation stays open.

It also tells Lance not to use an index. An index built after the delete would find nothing and say so.

This is asked of every version that is left, on main and on every branch. The cost is a full read of the columns in the request, in the catalog.

What cannot be read counts as still holding the person.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# The answer names each place that is left

![](assets/09-report.svg)

<!--
This is a check after the delete and before the rewrite. The status is 200: a check that finds something is no error.

Each line is a surface, a place that can hold the rows. Three outcomes keep the erasure open: failed, skipped and held. So a job can be a loop: verify, do
what is named, verify again.

The table is shortened. The right column is in our words, the catalog's own are longer. The open lines are also stored with the obligation, so that
whoever looks at the list of erasures sees them without knowing the request.

Somebody who may not see the derived table is told that there is one, without its name.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`
-->

---

# Four files hold the name until the last check

![](assets/09-rounds.svg)

<!--
The whole job, round by round, from one run. Each column is the files that contain the name: two data files and two index files.

Nothing seems to happen for five rounds, because an older version still names those files. The check at the end deletes the tag, then the old versions of the branch
and of main, and with them all four files.

An earlier check, before the branch was done, had deleted four old versions, but the tag and the branch still kept the files.

Counted on 2026-12-29 by searching every object under the table for the name, on pylance 15.0.0 and the test suite's S3 stand-in.

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# A table made from this one keeps the case open

![](assets/09-derived-1.svg)

<!--
A run read recordings and wrote segments, and the person's rows went along. recordings is clean now, and segments is not.

The catalog knows of segments from provenance, deck 7: the write named its input. It follows that chain through any number of tables.

It does not search segments with the same request. That table may keep the person under another column. So somebody who may drop
segments records an erasure there, with a request that fits it.

A table that was dropped, with files that are not yet deleted, also keeps the case open.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

# It closes when an erasure there follows it

![](assets/09-derived-2.svg)

<!--
The new obligation names the first one in its field follows. Now the source can be released.

Look at segments: the bar is still there. The source does not wait until segments is clean, only until somebody has taken it on, with a deadline of its own.
So whether a person is gone everywhere is answered by all the obligations that follow, and not by the first one.

The link is needed because any other erasure on segments could be about somebody else.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `services/catalog/src/catalog/services/erasure_obligations.py`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

# Open: something still holds the rows, or may

![](assets/09-states-1.svg)

<!--
An obligation has two states, open and released. For each, look at what is true of the files.

Open, here: version 1 returns the person to anybody who asks. Version 3, the newest, has the row deleted, and the dashed bar says that it is
still in the file. The obligation is also open when a file cannot be read, when a derived
table has no erasure, or when a clone reads an old version.

If nothing at all is left when the check comes back, the obligation is released with complete: true, and the next two pictures do not apply.

Sources: `services/catalog/src/catalog/services/erasure_obligations.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# Released can mean that a tag still holds them

![](assets/09-states-2.svg)

<!--
The job has rewritten the table, version 5 is clean, and the only thing in the way is a tag or a branch. Then the obligation is released, and the answer says settled: true,
complete: false. Those two words matter: complete is the one to read before you tell a person that their data is erased.

Why release at all? What is left is the catalog's own work, on a timer, and it no longer needs the request with the name in it.

The deletion of the tag is written in the same transaction as the release, so it cannot be forgotten. The tagged version has the row hidden:
a query of it returns nobody. Had it returned the person, the check would have deleted the tag at once. Under a branch, the kept version can still return the person.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/services/erasure_obligations.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`
-->

---

# Seven days later the tag is gone, the file is not

![](assets/09-states-3.svg)

<!--
The timer deletes the tag. Now nothing keeps version 3 any more. But the timer deletes no versions, so the file is still in the store.

It goes with the ordinary cleanup of deck 8. How long that can take is one of the two gaps at the end of this deck.

A released obligation cannot be checked again: 409. Whoever needs a last answer of complete: true records a new erasure of the same rows and verifies that one, which
deletes old versions without waiting.
Tables derived from this one then need one that follows the new one.

Sources: `services/catalog/src/catalog/services/erasure_release.py`, `services/catalog/src/catalog/api/erasure_release.py`, `services/catalog/src/catalog/services/erasure_obligations.py`
-->

---

# The owners are told, and nobody can stop it

![](assets/09-told.svg)

<!--
One event goes to each person: the one who asked, and every owner of the table. It names the tags and branches, and the date. The catalog itself sends no mail.
A notifier that reads the events does that. If the catalog cannot read who the owners are, only the one who asked is told, and the answer says so under notice.

The seven days are a setting, releaseGraceDays. They are there for copying out what is needed. No request cancels them or makes them longer.

When the time is up, a timer that runs every 5 minutes does the work. It writes its plan down before the first delete, so if it dies halfway, the next
run knows which branch to make again. If it fails for 30 minutes, an alert fires: ErasureReleaseFailing.

Sources: `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `services/catalog/src/catalog/services/erasure_release.py`, `docs/COMMIT-EVENTS.md`, `deploy/alerting/rules.yml`
-->

---

# The branch comes back without its own rows

![](assets/09-branch.svg)

<!--
A branch that keeps an old version cannot stay as it is. It is deleted and made again from the newest version of main, under the same name.

Rows 7, 8 and 9 had been written on the branch only. After the timer they were gone, in our run as in the picture. This is the real cost, and the reason
for the seven days.

It can be avoided. If the job also rewrites the branch so that its newest version uses none of the old files, the branch does not keep the old
version, and is left alone.

Sources: `services/catalog/src/catalog/services/erasure_release.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# Named before the release, found after it: an alert

![](assets/09-late-1.svg)

<!--
A write names its inputs before it commits. If that is still under way when the check reads provenance, the check cannot see it.

So every 10 minutes the catalog looks again at released erasures. A table that was named before the release and turns up after it is listed in late_derived, and a critical alert fires:
ErasureDerivedAfterRelease. The obligation stays released, and somebody records one on that table.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `services/catalog/src/catalog/api/commit_reconcile.py`, `deploy/alerting/rules.yml`
-->

---

# Copied after the release: nobody is told

![](assets/09-late-2.svg)

<!--
This is a gap in the system. Say it plainly.

After a release, a branch can still keep an old version that returns the person. We read version 2 then, wrote the row into a new table and named the input
correctly. Provenance had the link. late_derived stayed empty and the alert's count stayed at 0, also after the seven days.

The reason: the catalog takes it that a table first written after the release has read clean data. With a kept version that is not so.

A tag does not open this gap to a normal query, as the check deletes a tag whose version still returns the person.

Until it is fixed: look at residual_versions in the answer, and keep people from reading those. Tried on 2026-12-29.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `services/catalog/src/catalog/services/provenance.py`
-->

---

# The last old version waits for 19 more

![](assets/09-twenty.svg)

<!--
The second gap. The dashed bar is the row that no query returns. The tag is gone, and nothing keeps the old version. The ordinary cleanup runs for a table when at least 20 old versions can go, which is the setting
minVersionsToExpire. On a table that is seldom written, the person's rows stay with no end date, and there is no alert.

Measured on 2026-12-29, one commit and one pass at a time: with 1 to 19 old versions each pass deleted none, with 20 it deleted all, and no file held the name.
The policy kept one version, and main was counted alone, as each branch is.

What to do today: somebody with can_drop calls POST /management/v1/table/{id}/maintenance/run with retain_versions 1. That has no minimum. In our run it deleted
the one version, and the name was gone. A branch has to be named with ?branch=.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `services/maintenance/src/maintenance/core/config.py`, `chart/values.yaml`
-->

---

# What it does not tell you, and cannot know

![](assets/09-limits.svg)

<!--
Upper row: the catalog has what it would need to know, and raises no alert. The first two are the gaps from before. For the third, the list of erasures shows
overdue, and somebody has to look.

Lower row: outside its sight. An exported file or a backup of the bucket. A table written by somebody who did not name the input: a namespace that requires a run,
deck 5, closes most of that, but cannot check that the names are true. And the request itself: speaker = 'speaker-4071' does not find the
same person under another spelling, in free text, or in the sound of the recording.

Somebody who writes the person into the table again after the release is not noticed either.

What a complete answer does say: at that moment, no version of this table that the catalog can list held a row that matches the request, in the columns it could ask. Whether that is enough for
a given law is a question for whoever is responsible for the data, with legal advice.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `services/maintenance/src/maintenance/services/expiry.py`, `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/services/erasure_obligations.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
