---
marp: true
theme: sjobod
paginate: true
lang: en
title: "Erasing a person"
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 9 of 13" -->

# Erasing a person

## The catalog reads the stored rows itself, and names whatever still holds them

<!--
BEFORE THIS IS SHOWN: have the legal wording checked. This deck says what the system does. It makes no claim about what any law asks for, and
does not say that using it is enough. The 30 days are only a setting.

The listener knows deck 3 (versions, tags, branches, deletion files), deck 7 (how one table is known to be made from another) and deck 8 (cleanup).

Requests, answers, rows and file listings were captured on 2026-12-27 from the catalog and maintenance's own code, with a real Postgres 19 and a
real OpenFGA. The object store and the bus are the test suite's stand-ins, so milliseconds show order only. Days were passed by moving the
clock that the timer reads. The person is made up: speaker-4071.

Sources: `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

# After `DELETE`, the name is still there

<div class="cols wide-left">
<div>

<p class="filename">research$bronze$recordings after the delete: files whose bytes hold speaker-4071</p>

<pre><code>_deletions/0-3-17345226122130809100.arrow      no<i>1</i>
_deletions/1-3-6832349677472601611.arrow       no
data/110000001100000000111000a5b0b04e….lance   YES<i>2</i>
data/110111101000101100111001764d3f47….lance   YES
_indices/86db063e-…/page_data.lance            YES<i>3</i>
_indices/86db063e-…/page_lookup.lance          YES
_refs/tags/reviewed.json                       no<i>4</i>
_refs/branches/relabel.json                    no<i>4</i>
_versions/v1 … v4.manifest                     no<i>5</i></code></pre>

<p class="filename">rows of the person, per version</p>

```text
version      a query returns   the files still hold
main@4              0                   2
main@3              2                   2
relabel@3           2                   2
```

</div>
<div>
<ol class="marks">
<li>The delete wrote two small files that say which rows to skip.</li>
<li>The rows themselves, unchanged. A file in Lance is never edited.</li>
<li>The index copied the column it indexes.</li>
<li>A tag and a branch hold no rows, but they keep versions that do.</li>
<li>Three older versions still answer with the person's rows.</li>
</ol>
</div>
</div>

**4 of 19 files hold the name, exactly as many as before.** Lance never changes a written file. That keeps readers safe while others write, and it keeps a deleted row in its file until the file itself is deleted.

<p class="src">captured: every object under the table's prefix, searched for the name · names shortened, manifests shown by version</p>

<!--
The table has five rows in two fragments, two of them the person's, a BTREE index on the speaker column, a tag "reviewed" on version 2 and a branch "relabel" cut from version 3.
The other seven files are transactions, the branch's own manifest and transaction, and a marker object. None of them holds the name here.
They can. When a row is deleted with "speaker = 'speaker-4071'" as the condition, that text is stored in the transaction file and in the manifest. A later slide returns to it.

Sources: `lance_docs/lance/format/table/transaction.md`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# Nine places to look

![w:1090](assets/09-holders.svg)

**What cannot be read counts as not erased.** Six places are the table's own, and there the catalog reads the bytes and cleans up. In the other three it may not delete anything, so it says that they are there and keeps the case open until somebody has dealt with them.

<p class="src">services/catalog/src/catalog/services/erasure.py · verify, _record_held; erasure_derived.py</p>

<!--
A clone is a table of its own whose manifest names this table's files. It keeps a tag on the version it reads, and that tag goes only with the clone.
An external file is a blob column's object outside the table's directory. The catalog lists where they are; only versions that still exist when the check starts are looked at.
What is outside the catalog altogether, such as a backup, is on the limits slide.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/services/erasure_derived.py`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# Three parties

![w:1010](assets/09-flow.svg)

**The one who does the work is not the one who says it is done.** The rewrite is as large as the table, so it runs on your compute, as every heavy job does. The catalog only believes what it reads back from the store.

<p class="src">services/catalog/src/catalog/api/v1/endpoints/erasure.py · ADR 0163</p>

<!--
Bob asked for an erasure too and got "403 can_drop required on table:research$bronze$recordings". Recording one needs the right to drop the table,
because at the end it deletes history, tags and what was written on some branches.
Turned down: letting the catalog rewrite the table. That is table-sized work on the pods that serve every request.
A verify that finds something is no error. It answers 200 with a report.

Sources: `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# The request and what is remembered of it

<div class="cols">
<div>

```http
POST /management/v1/table/research$bronze$recordings
     /erasure
{"predicate": "speaker = 'speaker-4071'"}
```

<p class="filename">202, and the row in sjobod.erasure_obligations</p>

<pre><code>id                ffd28dd9-f86e-4785-a8df-…
table_uuid        0905c2fc-d83b-40af-a3b1-…
predicate_digest  33f0c13fb29e226657c977fe…<i>1</i>
refs              {"main": 3, "relabel": 3}<i>2</i>
requested_by      user:dex~alice
requested_at      2026-12-27 11:07:56
deadline          2027-01-26 11:07:56<i>3</i>
follows           null
state             open
open_surfaces     []
release           null</code></pre>

</div>
<div>
<ol class="marks">
<li>SHA-256 of the text, not the text. The predicate names the person, and the catalog's own records should not.</li>
<li>The newest version of each branch now. An index committed later is never taken as proof.</li>
<li>30 days, from a setting. Past it the list says <code>overdue</code>. Nothing else happens.</li>
</ol>

<p class="filename">verify with another predicate</p>

```text
400 the predicate is not the one erasure obligation
ffd28dd9f86e4785a8df38e07c198e09 was recorded with
```

</div>
</div>

**The price: the catalog cannot check on its own.** Each verify must bring the predicate, letter for letter. Storing it, so that a timer could verify, was turned down: the name would then sit in a second place.

<p class="src">services/catalog/src/catalog/core/rows.py · ErasureObligationRow; erasure_obligations.py · digest</p>

<!--
A digest of a guessable text can be guessed: whoever can read the row can try names. That is why it is deleted when the obligation is released.
The row outlives the table, and nothing deletes it: it is the record that the request was made.
The list is GET /management/v1/erasures and shows the tables on which you hold can_maintain.

Sources: `services/catalog/src/catalog/core/rows.py`, `services/catalog/src/catalog/services/erasure_obligations.py`, `chart/values.yaml`
-->

---

# Asking the files, not the table

<div class="cols">
<div>
<p class="filename">what the files hold</p>

<pre><code>def _held(source, predicate):
    scanner = source.scanner(
        filter=predicate.sql,
        include_deleted_rows=True,<i>1</i>
        with_row_id=True,
        use_scalar_index=False,<i>2</i>
        batch_size=…)
    return scanner.count_rows()</code></pre>

<p class="filename">what a query returns</p>

```python
def _visible(source, predicate):
    return source.scanner(
        filter=predicate.sql,
        use_scalar_index=False,
        batch_size=…).count_rows()
```

</div>
<div>
<ol class="marks">
<li>Lance skips the deletion file and tests every row in the data file.</li>
<li>An index built after the delete has no key for a hidden row. A scan that used it would find nothing and say so.</li>
</ol>
<table class="plain tight">
<tr><td><strong>held</strong></td><td><strong>visible</strong></td><td><strong>verdict of <code>_probe</code></strong></td></tr>
<tr><td>yes</td><td>yes</td><td><code>answers</code></td></tr>
<tr><td>yes</td><td>no</td><td><code>hidden</code></td></tr>
<tr><td>no</td><td>no</td><td><code>indexed</code>, if an index is not proved free</td></tr>
<tr><td>no</td><td>no</td><td><code>clean</code></td></tr>
<tr><td>the files are gone</td><td></td><td><code>dangling</code></td></tr>
<tr><td>an error</td><td></td><td><code>unreadable</code></td></tr>
</table>
</div>
</div>

**The cost is a full scan of the columns in the predicate, for every version that is left.** It runs in the catalog, in batches sized so that the memory stays bounded.

<p class="src">services/catalog/src/catalog/services/erasure.py · _held, _visible, _probe</p>

<!--
The excerpt drops the type annotations and writes the constant _USE_SCALAR_INDEX as its value, False.
clean and dangling are the two verdicts that are not the job's to fix. A version whose files are partly gone is judged fragment by fragment.
Why not read the index files? That needs a reader for each kind of index, and a type without a documented layout would still need dropping (ADR 0163).
So an index counts as free only if a commit from before the obligation built it over exactly the fragments it covers now, and their data is clean. Dropping it is simpler.

Sources: `services/catalog/src/catalog/services/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# Bob's job

<div class="cols wide-left">
<div>

<pre><code>head = lance.dataset(namespace_client=stock,
                     table_id=table_id)
ids = head.to_table(columns=[], filter=PREDICATE,
        with_row_id=True).column("_rowid").to_pylist()
head.delete(f"_rowid IN ({', '.join(…)})")<i>1</i>

lance.dataset(…).drop_index("pii_idx")<i>2</i>

head = lance.dataset(…)
plan = Compaction.plan(head,
        {"materialize_deletions_threshold": 0.0})<i>3</i>
Compaction.commit(head,
        [task.execute(head) for task in plan.tasks])</code></pre>

<p class="filename">another table, where the rows were deleted by name: files holding speaker-4071</p>

```text
_transactions/1-76fedf15-….txn    201 bytes   YES
_versions/v2.manifest             680 bytes   YES
data/001111011011100010001000….lance          YES
```

</div>
<div>
<ol class="marks">
<li>By row id, never by the predicate. Lance stores a delete's condition in the transaction file and the manifest.</li>
<li>Every index of the user, not only the one on this column.</li>
<li>0 means: rewrite a fragment even if one row in it is deleted. Lance's default leaves a fragment with a tenth or less deleted.</li>
</ol>

The same three steps run on `main` and on every branch. The index is built again afterwards.

</div>
</div>

**Deleting a person by name writes the name down twice more.** Both files go when that version is cleaned up, so it is not fatal. But it makes one more version that must go.

<p class="src">tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py · joined from two places in the test</p>

<!--
The code is the live test's, shortened. The capture on the next slide ran the same calls in another order: delete, compact, drop the index. Either order works.
The listing is from a second table of the capture, whose rows had been deleted by speaker name before anybody asked for an erasure.
Compaction keeps the row ids of the rows that stay, since the tables are created with stable row ids.

Sources: `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`, `services/catalog/src/catalog/services/erasure.py`
-->

---

# Round by round

![w:1090](assets/09-rounds.svg)

**The files that hold the name go last, and all at once.** The count stays at 4 until the last round, because an older version still names them. The verify after the index was dropped deleted `main@1`, `4`, `5` and `6`. It had to leave `main@2`, which the tag holds, and `main@3`, where the branch was cut. The last one deleted the tag and everything else that was old.

<p class="src">captured: each version opened and counted with the calls of _held and _visible; each object searched for the name</p>

<!--
Row by row this is what the catalog sees. main@4 is the delete: a query finds nothing, the files hold everything. main@5 and 6 are the compaction, main@7 the dropped index.
The first of the two cleaning verifies removed 4 versions, 8,178 bytes. main@3 had to stay because the branch still used its files.
The last one deleted the tag, then four versions of the branch (5,712 bytes) and two of main (5,707 bytes).

Sources: `services/catalog/src/catalog/services/erasure.py`
-->

---

# What verify does, in this order

<div class="cols wide-left">
<div>

<pre><code>_plan(dataset, judged)
…
_record_held(report, dataset, …)<i>1</i>
clean, proved = _judge_heads(report, dataset, …,
                             trusted=trusted)<i>2</i>
_drop_subject_tags(report, dataset,
    every_head_clean=… clean == {*branches, None}, …)<i>3</i>
cutoffs = _reclaim(report, dataset, deepest_first,
                   clean=clean, history=history, …)<i>4</i>
cold = reopen()<i>5</i>
pins_alone = _verify(report, _History(cold, …), …)
report.surfaces.extend(derived())<i>6</i>
report.complete = not [… open surfaces]
report.settled = pins_alone and not [
    … open surfaces other than "verify"]</code></pre>

</div>
<div>
<ol class="marks">
<li>External files first: old versions may be the last to name them.</li>
<li>The head of <code>main</code> and of every branch.</li>
<li>Only when <strong>every</strong> head is clean. Before that, dropping a tag would lose it for nothing.</li>
<li>Old versions, deepest branch first, under the history hold of deck 8.</li>
<li>A new Lance session. The old one keeps answering for files that are gone.</li>
<li>Tables made from this one.</li>
</ol>
</div>
</div>

**Everything after a delete is read again from the store.** If a step fails, its place in the report says so and the other steps still run, so one call shows the whole table.

<p class="src">services/catalog/src/catalog/services/erasure.py · verify · shortened: error handling left out</p>

<!--
Each entry of the report is a "surface": main, compact:main, index:main, branch:relabel, tag:reviewed, history:main, verify, derived:<uuid>.
Its outcome is clean, reclaimed, untagged, retained, followed or gone, or one of the three that keep the obligation open: failed, skipped, held.
The old session answering for deleted files was seen on pylance 15.0.0. It would have made an erasure look unfinished, or a check pass from a cache.
This cleanup does not wait for 20 versions and does not wait for lent credentials to run out: it removed versions that were seconds old.
A reader that is on one of them gets an error.

Sources: `services/catalog/src/catalog/services/erasure.py`, `packages/lakehouse/src/lakehouse/records/history_holds.py`
-->

---

# A verify that says no

<p class="filename">POST …/erasure/ffd28dd9f86e4785a8df38e07c198e09/verify, after the delete and before the compaction: 200, state open</p>

<table class="plain tight">
<tr><td><strong>surface</strong></td><td><strong>outcome</strong></td><td><strong>detail, in the catalog's words</strong></td></tr>
<tr><td><code>branch:relabel</code></td><td>failed</td><td>relabel@3 still answers the predicate: the job deletes the subject's rows on this ref, by row id</td></tr>
<tr><td><code>main</code></td><td>clean</td><td></td></tr>
<tr><td><code>compact:main</code></td><td>failed</td><td>main@4 holds the subject's rows behind a deletion vector, their bytes still in its data files: the job compacts the fragments …</td></tr>
<tr><td><code>index:main</code></td><td>skipped</td><td>not judged: an earlier step on this ref is still owed</td></tr>
<tr><td><code>tag:reviewed</code></td><td>skipped</td><td>kept: not every head is clean, so dropping it could destroy a reproducibility pointer while the subject stays</td></tr>
<tr><td><code>history:main</code></td><td>skipped</td><td>not reclaimed: this ref's head still holds the subject …</td></tr>
<tr><td><code>derived:33d5e599-…</code></td><td>failed</td><td>research$silver$segments, derived from this table: no erasure obligation follows this one on it …</td></tr>
</table>

**The report is the job's list of work.** Each `failed` line says what to do next and where, so a job can be a loop: verify, do what is named, verify again. The open lines are stored in `open_surfaces`, and whoever looks at the list of erasures sees them without the predicate.

<p class="src">captured · services/catalog/src/catalog/services/erasure.py · _OWED, SurfaceResult</p>

<!--
Left out of the slide: compact:relabel, index:relabel, history:relabel, all skipped, and verify, which lists the versions.
The three lines per branch come in the order of the work: delete, compact, index. A later one is not judged before the earlier is done.
A person who may not see the derived table gets the line without its name.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/services/erasure_derived.py`
-->

---

# The states of an obligation

![w:1060](assets/09-states.svg)

<div class="cols wide-left">
<div>

```python
row = await _locked(session, obligation_id)  # FOR UPDATE
if row.state == "released":
    return Settled(…, released_here=False)
row.verified_at = now
if report.settled:
    row.state, row.predicate_digest, row.released_at, \
        row.open_surfaces = "released", None, now, []
```

</div>
<div>

**Released is not the same as gone.** With pins left the answer says `settled: true, complete: false`. The release's row is written in the same transaction, so a pin cannot be forgotten.

</div>
</div>

<p class="src">services/catalog/src/catalog/services/erasure_obligations.py · settle · the assignment is one line in the code</p>

<!--
Two verifies at once: the row lock lets one release it, and the other finds "released" and changes nothing.
Nothing takes an obligation back from released to open. If a write that was declared before the release is found after it, its table goes into late_derived and an alert fires.
Why release at all while a tag still holds the bytes? Because what is left is the catalog's own work, on a timer, and the predicate is no longer needed for it.

Sources: `services/catalog/src/catalog/services/erasure_obligations.py`, `services/catalog/src/catalog/services/erasure_release.py`
-->

---

# A tag or a branch gets seven days

<div class="cols">
<div>
<p class="filename">verify, on a table whose tag holds hidden rows</p>

```json
{"settled": true, "complete": false,
 "residual_versions": ["main@3"],
 "pinned_by": [
   {"ref": "tag:reviewed",   "holds": "main@3"},
   {"ref": "branch:relabel", "holds": "main@3"}],
 "release": {
   "due_at": "2027-01-03T11:09:33.313416Z",
   "refs": ["tag:reviewed", "branch:relabel"],
   "notified": ["user:dex~alice"], …}}
```

</div>
<div>
<table class="plain tight">
<tr><td><strong>what keeps the version</strong></td><td><strong>what happens</strong></td></tr>
<tr><td>a tag, and a query on it returns the person</td><td>deleted by verify, once every head is clean</td></tr>
<tr><td>a tag, and the rows are only hidden</td><td>deleted after 7 days</td></tr>
<tr><td>a branch that still uses its files</td><td>after 7 days deleted, and created again from <code>main</code></td></tr>
<tr><td>a tag of a clone</td><td>stays until the clone ends; the obligation stays open</td></tr>
</table>
</div>
</div>

![w:850](assets/09-grace.svg)

<p class="src">captured · services/catalog/src/catalog/services/erasure.py · _drop_subject_tags, _account</p>

<!--
What the branch loses is real. In the capture relabel had three rows of its own, ids 7, 8 and 9. After the timer it had main's five rows and those three were gone.
That is why its owners are told: the requester and the table's owners get an event, sjobod.catalog.control.erasure_release_scheduled.v1, with the refs and the date.
The drawing joins two captures: the timer's step is from the table with the branch, and the run by hand from one with only a tag.
There is no door that cancels or extends the seven days. Whoever needs the branch's rows copies them.
Until the branch goes, a query on the version it keeps may still return the person. Slide 15 has what follows from that.
Why must the branch go, when its own head is clean? It shares a file with main@3, and Lance keeps the version a branch was cut from for as long as the branch uses one of its files.
ADR 0163 reads as if every tag is dropped at once; the code waits seven days where the rows are only hidden.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/api/v1/endpoints/erasure.py`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# The timer that does it

![w:960](assets/09-tick.svg)

**The plan is written before the first delete.** If the pod dies between deleting the branch and creating it again, the row still has the branch and the version it comes back at. Without it the branch would be gone, and nothing in the store would say that it had existed.

<p class="src">trace of one tick, 202 ms · api/erasure_release.py · _release; services/erasure_release.py · prepare, perform</p>

<!--
The timer runs every 5 minutes and takes up to 100 releases, those tried longest ago first, so one that keeps failing does not hold up the rest.
Each step can be repeated: a tag or branch already gone is skipped, and so is a branch already back.
A claim is a lease. A tick whose claim was taken over writes nothing more to the row.
If maintenance is cleaning the table at that moment, the outcome is "waiting" and the next tick tries again. The metric is catalog.erasure_releases.attempts, by outcome.

Sources: `services/catalog/src/catalog/api/erasure_release.py`, `services/catalog/src/catalog/services/erasure_release.py`
-->

---

# Tables made from this one

![w:1060](assets/09-derived.svg)

<div class="cols">
<div>

```sql
WITH RECURSIVE following AS (
  SELECT id, table_uuid
    FROM sjobod.erasure_obligations
   WHERE follows = :source
  UNION
  SELECT o.id, o.table_uuid
    FROM sjobod.erasure_obligations o
    JOIN following f ON o.follows = f.id)
SELECT DISTINCT table_uuid FROM following
```

</div>
<div>

**Every table found must have an obligation that follows this one**, straight or through others. The tables come from the provenance rows of deck 7. `UNION`, not `UNION ALL`, so a circle ends.

Judging `segments` with the source's predicate was turned down: it may keep the person under another column.

</div>
</div>

<p class="src">services/erasure_obligations.py · followed_tables · the SQL is written out from its SQLAlchemy form</p>

<!--
The upper row is data, the lower row is obligations. The first two are captured; the third shows that the rule goes on.
Each derived table gets a predicate of its own, from somebody with can_drop on that table. The owner of the source may not even know its name:
then the report says only that there is one.
Counting any obligation on the derived table was turned down: one for another person would have released this one.
A declared input counts even if its commit then failed. One table too many is safe.

Sources: `services/catalog/src/catalog/services/erasure_obligations.py`, `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md`
-->

---

# What counts as settled for a derived table

<div class="cols wide-right">
<div>
<p class="filename">on research$silver$segments</p>

```http
POST …/research$silver$segments/erasure
{"predicate": "speaker = 'speaker-4071'",
 "follows": "ffd28dd9f86e4785a8df38e07c…"}
```

<p class="filename">then verify the source again</p>

```text
derived:33d5e599-…  followed
state               released
```

```text
files holding the name
            before   after
recordings  4 of 15  0 of 8
segments    1 of 4   0 of 4
```

</div>
<div>
<table class="plain tight">
<tr><td><strong>the derived table</strong></td><td><strong>outcome</strong></td><td><strong>releases?</strong></td></tr>
<tr><td>has an obligation that follows</td><td><code>followed</code></td><td>yes</td></tr>
<tr><td>exists, live or in the trash, without one</td><td><code>failed</code></td><td>no</td></tr>
<tr><td>dropped for good, its files not yet deleted</td><td><code>held</code></td><td>no</td></tr>
<tr><td>deregistered, its files left where they were</td><td><code>held</code></td><td>no</td></tr>
<tr><td>dropped, and its files are gone</td><td><code>gone</code></td><td>yes</td></tr>
<tr><td>declared before the release, found after it</td><td><code>late_derived</code></td><td>already did: critical alert</td></tr>
<tr><td>first written after the release</td><td>none</td><td>already did: <strong>no alert</strong></td></tr>
</table>
</div>
</div>

**The source does not wait for `segments` to be clean, only for somebody to have taken it on.** "Is this person gone everywhere?" means reading every obligation that follows.

**The last row is a gap.** While a branch keeps an old version, it can still be read. We copied the person from one into a new table, with its input declared: the catalog listed nothing.

<p class="src">services/catalog/src/catalog/services/erasure_derived.py · _judged, watch_released</p>

<!--
The alert is ErasureDerivedAfterRelease. It covers a write that had been declared but was still open when the verify read the provenance.
In the capture the source was released while one file of segments still held the name. The second obligation has its own deadline and its own list.
The last row was tried on 2026-12-27. A branch kept main@2 after the release, and a query on main@2 returned speaker-4071. Alice wrote that row into a new table and
named main@2 as its input. The lineage door showed the link. The obligation's late_derived stayed empty and the alert's counter stayed at 0, through the commit
reconciler's tick and its walk, and again after the seven days. The released obligation could not be verified again: 409.
The reason: _late lists only tables first declared before the release, and takes it that a later one read a clean source.
main@2 still answered after the timer had made the branch anew. The next slides show how long an old version can stay.
A tag does not open this gap for an ordinary query: verify deletes a tag whose version still returns the person.
The after column is the end of the capture, with both tables done: segments took one delete, one compaction and one verify, which removed 3 versions and 4,962 bytes.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `deploy/alerting/rules.yml`
-->

---

# When something goes wrong

<table class="plain tight">
<tr><td><strong>what happens</strong></td><td><strong>what the system does</strong></td><td><strong>what you see</strong></td></tr>
<tr><td>the job dies half way</td><td>nothing is lost; the next verify names what is left</td><td><code>open_surfaces</code></td></tr>
<tr><td>the job says it is done and is not</td><td>the catalog reads the files and does not release</td><td><code>failed</code></td></tr>
<tr><td>a writer adds the person again before the release</td><td>the head answers again, so it stays open</td><td><code>failed</code></td></tr>
<tr><td>a writer adds the person again after it</td><td>nothing: the case is closed</td><td><strong>nothing</strong></td></tr>
<tr><td>a tag is written while versions are deleted</td><td>the tag gets 409 until the hold ends</td><td>code 14</td></tr>
<tr><td>a file cannot be read</td><td>counts as holding the person</td><td>stays open</td></tr>
<tr><td>the deadline passes</td><td>nothing is deleted by force</td><td><code>overdue: true</code></td></tr>
<tr><td>the timer cannot release a tag</td><td>it tries again every 5 minutes</td><td><code>ErasureReleaseFailing</code></td></tr>
</table>

**Until the release, every doubt keeps the case open.** The opposite mistake, saying that a person is gone while a file still has them, would be found by nobody. This one is found by whoever reads the list.

<p class="src">services/catalog/src/catalog/services/erasure.py; api/erasure_release.py; deploy/alerting/rules.yml</p>

<!--
There is no alert for an overdue obligation. The list has the flag, and somebody has to look.
The rows here are from the code, except the open surfaces, captured here, and the tag's 409, captured in deck 8 against a maintenance pass.
If maintenance holds the history when verify wants it, verify deletes nothing, marks each history line failed, and is sent again.

Sources: `services/catalog/src/catalog/services/erasure.py`, `services/catalog/src/catalog/api/erasure_release.py`, `deploy/alerting/rules.yml`
-->

---

# A gap: the last old version may stay

![w:1080](assets/09-threshold.svg)

<div class="cols">
<div>

**After the seven days the tag is gone and the version it kept is not.** The ordinary cleanup takes it, and that one deletes only when 20 versions can go. On a table that is seldom written, the person's rows stay in storage with no end date and **no alert**.

</div>
<div>
<p class="filename">what to do today, by somebody with can_drop</p>

```http
POST /management/v1/table/{id}/maintenance/run
{"retain_versions": 1}
```

```json
{"ok": true, "old_versions_removed": 1,
 "bytes_removed": 2722}
```

After it: 9 files, and none held the name.

</div>
</div>

<p class="src">captured on both paths · expiry.py · _versions_due; chart/values.yaml, minVersionsToExpire</p>

<!--
This is a known gap in the system and not a setting to be proud of. Say it plainly.
It only concerns erasures that were released with pins left. Where verify answered complete: true, it had already deleted the versions itself.
The answer's "bound" text lists four conditions for the bytes to go, and does not mention this one.
How it was measured: one commit and one pass at a time, with a policy of retain_versions 1. With 1 to 19 old versions each pass removed none; with 20 it removed all, 43,851 bytes, and no file held the name.
Until that cleanup, restoring the old version brings the rows back.
The 20 are counted for main and for each branch by itself. A run by hand cleans one of them too: main, or the one named with ?branch=.
It needs at least one bound, retention_days or retain_versions, and has no minimum. Three other ways out, from the code: a lower minVersionsToExpire for the whole estate,
the verify of another erasure on the same table, which has no minimum either, and dropping the table and purging it.

Sources: `services/maintenance/src/maintenance/services/expiry.py`, `services/catalog/src/catalog/services/erasure_release.py`, `chart/values.yaml`
-->

---

# What it cannot reach

<div class="cols">
<div>
<table class="plain tight">
<tr><td><strong>outside</strong></td><td><strong>why</strong></td></tr>
<tr><td>copies somebody exported</td><td>they left through a read, and nothing tracks them</td></tr>
<tr><td>a table written without naming its inputs</td><td>no provenance row leads to it</td></tr>
<tr><td>a table deregistered and registered again</td><td>it has a new uuid</td></tr>
<tr><td>older object versions in the bucket</td><td>if the bucket keeps them, a deleted file is still there until the bucket's own rule ends it</td></tr>
<tr><td>backups of the bucket</td><td>the platform's</td></tr>
<tr><td>a file an old version named that is already gone</td><td>no version left points at it</td></tr>
</table>
</div>
<div>

**What `released` says, exactly:** when it was released, no version of this table that the catalog can list held a row that matches this predicate, except the versions in `residual_versions`. Every table known to be made from it had an obligation or was gone.

**What it does not say:** that the predicate was the right one. `speaker = 'speaker-4071'` does not find the same person under another spelling, in a free-text column, or in the sound itself.

</div>
</div>

A namespace that requires a run (deck 5) closes the second row: there, a write that adds data has to name its inputs. It cannot check that they are true.

<p class="src">services/catalog/src/catalog/services/erasure_derived.py, module docstring; erasure.py, module docstring</p>

<!--
Bucket versioning is recommended elsewhere, since it is what restores an overwritten file. It works against an erasure, so its expiry rule matters here.
Some small files may stay unreported for a while: Lance's cleanup leaves transaction and deletion files newer than the oldest version it keeps.
A transaction file of a delete by name would be such a file. The orphan check of deck 8 deletes them after its own seven days.
Again: this slide is about what the system does, and not about what any law asks for.

Sources: `services/catalog/src/catalog/services/erasure_derived.py`, `services/catalog/src/catalog/services/erasure.py`, `services/maintenance/src/maintenance/services/orphan_check.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
Likely ones.
Can we erase many people at once? One predicate may match many; it is one obligation, with one digest.
Can the catalog do the whole thing by itself? No. It would need the rewrite in its own pods, and the predicate in its own records.
Is this enough for a given law? That is for whoever is responsible for the data, with legal advice. The deck does not answer it.
How do I see what is overdue? GET /management/v1/erasures; the flag is overdue.

Sources: `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->
