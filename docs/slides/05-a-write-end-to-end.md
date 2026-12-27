---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 5 of 13" -->

# A write, end to end

## Judged before it counts, announced after it

<!--
Assumes decks 3 and 4: a Lance version is a manifest file, and the catalog is the one that creates it.

Requests, answers, rows and call traces were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real
OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker). The milliseconds show the
order and the overlap of calls on one machine. They are not production latencies.

Code on the slides is the repository's, shortened where … stands.
-->

---

# Four guarantees, and the line that holds each

<table class="plain">
<tr><td><strong>guarantee</strong></td><td><strong>held by</strong></td><td><strong>if that fails</strong></td></tr>
<tr><td>No version lands unjudged</td><td><code>write_judge.judge</code> before a byte is written; <code>managed_versions.judge</code> on a manifest a client staged</td><td>4xx, and the catalog deletes what it wrote itself</td></tr>
<tr><td>One commit per version number</td><td><code>If-None-Match: *</code> on the manifest, in the object store</td><td>the loser plans again on the new version</td></tr>
<tr><td>One commit per <code>Idempotency-Key</code></td><td>the key is a transaction property of the version itself, looked for before every attempt</td><td>409 when it cannot be told</td></tr>
<tr><td>A landed version gets its event</td><td>a <code>commit_pending</code> row before, a reconciler after</td><td>counted as unauthored, and an alert</td></tr>
</table>

**None of them is a distributed transaction.** The object store decides what is committed. Postgres remembers what is still to be done about it, and every step after the commit can be repeated.

<!--
The fourth has one real exception, which the slide "Where a process can die" shows.

"Unjudged" is about the catalog's doors. A credential that can write a final manifest straight into the bucket passes no door. Vended
credentials cannot; an operator's own can. The hourly walk finds such a version.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `services/catalog/src/catalog/services/managed_versions.py`, `services/catalog/src/catalog/services/commit_reconcile.py`
-->

---

# One append, call by call

![w:1150](assets/05-one-append.svg)

<p class="src">traced: 19 SQL statements in 12 transactions, 21 S3 requests, 2 checks, 1 publish</p>

<!--
Only the calls that matter are drawn. The full trace also has 12 reads of __manifest (the table that maps names to locations; a name is
resolved again when it matters, here four times), the row reads of the warehouse and the table, and two listings of _versions.

Both checks are sent with HIGHER_CONSISTENCY, so a right that was revoked a moment ago is not answered from OpenFGA's cache.

The shaded line is the commit. Before it, a crash leaves files nobody refers to. After it, version 3 is real whatever happens to the
catalog. The client's 200 comes last here because the bus answered; a bus that is away does not fail the request.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# The judge

<div class="cols wide-left">
<div>

<pre><code>async def judge(op, *, caller, check, inputs, properties, admits):
    if check is not None:
        for rung in (op.rung, op.also):<i>1</i>
            if rung is not None:
                await check(rung)
    await admits()<i>2</i>
    required = (await _requires_run_for(properties, op.table)
                if _adds_data(op) else False)<i>3</i>
    try:
        await _judge_under_the_run_rule(op, required=required, …)<i>4</i>
    except InvalidInputError, UnsupportedOperationError:
        audit(WRITE_JUDGE, DENY, subject=caller, …)
        raise
    audit(WRITE_JUDGE, ALLOW, subject=caller, …)
    return Judgement(requires_run=required)</code></pre>

</div>
<div>

<ol class="marks">
<li>The door's grant, such as <code>can_write_data</code>. A rename also asks on the namespace it lands in, a register on the warehouse.</li>
<li>Does the warehouse take writes at all? Asked after the grant, because the answer tells its status.</li>
<li>The namespace's rule is read only for a write that adds data.</li>
<li>The run, and <code>can_read_data</code> on every input it names.</li>
</ol>

</div>
</div>

**The order is a security property.** Bob, without the grant, gets `403 can_write_data required on table:…` and learns nothing about the run rule or the run they named.

<p class="src">services/catalog/src/catalog/core/write_judge.py · judge</p>

<!--
Every door that writes for its caller goes through this one function. `version/create`, where a client brings its own commit, asks the same
questions in parts of its own, since what it is about to do is only known once the manifest has been read.

An OpenFGA that does not answer is no yes: 503.

The denial of a missing grant is audited where the check is made, which is why `except` names only the two errors of the run rule.

An input that does not exist and one that Bob may not read give the same sentence, "names no table the committer may read
(can_read_data)". A run can name 64 inputs at most (MAX_INPUTS), since each is one more check on the commit path.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `services/catalog/src/catalog/api/authz/write_doors.py`
-->

---

# The run rule, resolved up the tree

<div class="cols">
<div>

```python
async def requires_run(properties, namespace):
    # The first segment is the warehouse,
    # which no door lets declare the rule.
    for depth in range(2, len(namespace) + 1):
        if await declared_on(
            properties, namespace[:depth]
        ):
            return True
    return False
```

A namespace declares `"sjobod.requires_run": "true"` **when it is created**, and it binds everything beneath. No other value is accepted, so nobody can believe that `"yes"` turned it on.

</div>
<div>

<table class="plain tight">
<tr><td><strong>door, under the rule</strong></td><td><strong>needs</strong></td><td><strong>else</strong></td></tr>
<tr><td>create, insert, merge_insert</td><td>run id and inputs</td><td>400</td></tr>
<tr><td>update, add_columns, register</td><td>cannot carry a run</td><td>406</td></tr>
<tr><td>rename into it from outside</td><td>a source under the rule too</td><td>400</td></tr>
<tr><td>delete, drop_columns</td><td>nothing: no data is added</td><td></td></tr>
</table>

<p class="filename">captured</p>

```text
400 InvalidInputError
commit refused: a write under a namespace that
requires a run names its run (sjobod.run_id) and
its inputs (sjobod.inputs) in the request's
Context headers x-sjobod-run-id and
x-sjobod-inputs
```

</div>
</div>

**A door that cannot carry a run is closed under the rule.** Letting it through with a warning would make the promise "every table here says what it was made from" false.

<p class="src">write_judge.py · STAMPING_DOORS, UNSTAMPABLE_DATA_DOORS, requires_run</p>

<!--
To change values under the rule, use merge_insert, which carries the run.

The rule asks that a run is named, not that it is true. The catalog cannot know what a job really read.

ADR 0211 says 406 for the rename; the code answers 400.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`
-->

---

# What a refusal has cost

<table class="plain">
<tr><td><strong>the same append, sent four ways</strong></td><td><strong>answer</strong></td><td><strong>SQL</strong></td><td><strong>S3 reads</strong></td><td><strong>S3 writes</strong></td><td><strong>OpenFGA</strong></td></tr>
<tr><td>by Bob, who has no grant</td><td>403</td><td>5</td><td>6</td><td>0</td><td>5</td></tr>
<tr><td>by Alice, naming no run</td><td>400</td><td>2</td><td>6</td><td>0</td><td>1</td></tr>
<tr><td>by Alice, with a run</td><td>200</td><td>19</td><td>18</td><td>3</td><td>2</td></tr>
<tr><td>the same with an <code>Idempotency-Key</code></td><td>200</td><td>24</td><td>27</td><td>11</td><td>2</td></tr>
</table>

**A refused append leaves nothing in the store to clean up.** The key costs eight more writes, and buys two things: a retry that cannot append twice, and an author recorded before the commit.

<p class="src">counted in the traces of one table, one row per append; SQL without COMMIT</p>

<!--
A write here is any S3 request that creates, copies or deletes. The keyed append's eleven are the data file, the transaction file, the detached manifest, three
requests for its renumbered copy (a multipart upload), three for the conditional copy, and two deletes. The next slides explain them.

Bob's extra calls to OpenFGA are not the decision. The first check says no; the others find out whether Bob may at least know that the table exists,
which decides between 403 and 404.

All six reads of a refused append are one thing done twice: finding the table's name in __manifest.

These are counts from one run of the test stack and will move with the code.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/api/idempotency.py`
-->

---

# What the version itself carries

<div class="cols wide-left">
<div>

<p class="filename">read_transaction(2).transaction_properties, with plain pylance</p>

<pre><code>sjobod.run_id           31b0935a-a872-42e9-91af-…<i>1</i>
sjobod.job_namespace    audio-pipeline<i>1</i>
sjobod.job              split-recordings<i>1</i>
sjobod.inputs           [{"table": ["research","bronze",
                          "recordings"], "version": 2}]<i>1</i>
sjobod.author           dex~alice<i>2</i>
sjobod.operation        insert<i>3</i>
sjobod.traceparent      00-ee45b0e72359c2c77f60…<i>3</i></code></pre>

<p class="filename">a stock client's commit that says Bob made it</p>

```text
400 commit refused: sjobod.author names 'dex~bob', but the
commit is 'dex~alice''s; it names the verified caller
```

</div>
<div>

<ol class="marks">
<li>The client's words, from the <code>x-sjobod-*</code> headers, or put in by a stock client that commits itself.</li>
<li>From the verified token. A client may state it, and is refused if it states somebody else.</li>
<li>Only the catalog writes these. A client's commit that names one is refused.</li>
</ol>

A keyed write also carries `sjobod.idempotency_key` and `sjobod.idempotency_answer`, so that a retry finds the version **and** what to answer.

</div>
</div>

**The run lands in the same atomic step as the rows**, and a copy of the table's files takes it along. Postgres holds a second copy, because "what was made from this?" cannot be answered by opening every version of every table.

<p class="src">services/catalog/src/catalog/core/run_context.py · PROPERTIES, DOOR_PROPERTIES</p>

<!--
transaction_properties is Lance's own: a map of strings in the transaction that a manifest names. The platform adds no column to anybody's table.

The refused stock client sees "Commit result for version 4 is unknown" from its library. Lance knows a lost race and has no form for a refusal
with a reason. The reason is in the catalog's answer and its log.

Sources: `services/catalog/src/catalog/core/run_context.py`, `docs/adr/0156-the-audit-grilling-amends-0155.md`
-->

---

# Two ways to commit

<table class="plain">
<tr><td></td><td><strong>Lance's own insert</strong> · <code>_append</code></td><td><strong>stamped commit</strong> · <code>commit_stamped</code></td></tr>
<tr><td>used by</td><td>an append with no <code>Idempotency-Key</code>, on a table with no primary key</td><td>everything else the catalog's doors commit to a table's rows and columns</td></tr>
<tr><td>who writes the manifest</td><td>Lance, in one call</td><td>Lance writes it detached; the catalog finalizes it</td></tr>
<tr><td>after a lost race</td><td>Lance rebases: an append fits after any append</td><td>the plan is made again on the new version, 10 tries in all</td></tr>
<tr><td>the author is recorded</td><td>after the commit</td><td>before it, with a digest of the manifest</td></tr>
<tr><td>killed right after the commit</td><td>nobody recorded who: never announced</td><td>announced by the reconciler</td></tr>
</table>

**Rebasing is right for rows that depend on nothing.** It is wrong for a merge that has already decided which keys are new: two writers could both insert the same key. It is also wrong for a retry, which would append its rows a second time.

<p class="src">services/catalog/src/catalog/services/tables/writes.py · insert_into_table; commits.py · commit_stamped</p>

<!--
The rebase is Lance's conflict resolution: an Append is compatible with a concurrent Append, so the transaction is moved onto the newer version.
A merge planned in Python and committed that way no longer checks its keys (pylance 13.0.0).

An overwrite also takes the second way, or it could undo a schema change made in between.

A table whose primary key lies inside a struct takes the first way too, because Lance cannot merge on such a key.

Create is neither; it is the table's first version.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/services/tables/commits.py`, `lance_docs/lance/format/table/transaction.md`
-->

---

# The stamped commit: write first, number last

![w:1130](assets/05-two-steps.svg)

**The third file is a whole version that has no number yet.** The catalog opens it, compares its schema with the contract and its keys with the table, and lists its files. Only then does a conditional copy give it a name that readers look for.

<p class="src">commits.py · _commit_detached, _judge_attempt, _write_the_finalize_manifest, _finalize_attempt</p>

<!--
The names are from the trace of the keyed append, shortened. A manifest's name is 2^64 − 1 − version, so that the newest sorts first in a
listing: 18446744073709551615 − 4 = 18446744073709551611. A detached manifest's name starts with d, and Lance never lists it as the latest.

Why a copy in between? The number stands inside the manifest too, and a detached version has a random one there. The catalog rewrites that
field and stores the result under a second detached name, and takes its SHA-256 before it is finalized.

The conditional copy is a multipart copy, and the condition stands on the request that completes it.

Both detached files are deleted afterwards. An attempt that lost or was refused deletes its data file and transaction file as well.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`
-->

---

# The loop around it

<div class="cols wide-left">
<div>

<pre><code>with ExitStack() as held:
    for attempt in range(_STAMPED_COMMIT_ATTEMPTS):   # 10
        dataset = table.open(commit.so, branch=ref)<i>1</i>
        if fenced is not None:
            fenced.refuse_landed(dataset)<i>2</i>
        next_turn = partial(_turn_for_the_next_attempt, …)
        outcome = _attempt_once(commit, dataset, plan, …)<i>3</i>
        turn = outcome.turn
        if outcome.landed is not None:
            commit_attempts.record(…, Ending.LANDED)
            return outcome.landed
        commit_attempts.record(…, Ending.LOST)
    commit_attempts.record(…, Ending.GAVE_UP)
    raise ConcurrentModificationError(
        "the commit lost the race for the next version "
        "10 times; retry it")<i>4</i></code></pre>

</div>
<div>

<ol class="marks">
<li>The latest version, opened anew for each try.</li>
<li>With a key: write down that version <em>n+1</em> is about to be planned, then read the key out of every version planned under it so far. If one has it, that is the answer.</li>
<li><code>plan(dataset)</code> runs again, so a merge matches its keys against what is there <em>now</em>.</li>
<li>409. What each lost attempt wrote was deleted before the next.</li>
</ol>

</div>
</div>

**The order in step 2 is the whole trick.** A request that loses version *n* to its own earlier copy has already written *n* down, so it finds itself there on the next turn of the loop.

<p class="src">commits.py · _land, _Fenced.refuse_landed · shortened: the first try uses a dataset the caller already opened</p>

<!--
If a version planned under the key cannot be read, the answer is 409 and not a guess: "whether an earlier attempt under the key committed cannot
be told: read the table, then send a new key".

The planned versions are the column planned_versions of sjobod.idempotency_keys. In the trace it read [4], and the request landed version 4.

If a finalize is refused and the store then does not answer whose version stands there, the attempt's files stay and the client gets a 503. The advice
"describe the table before retrying" is only in the catalog's log, since a 5xx tells its caller no more than its status.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# Two writers, one version

![w:1150](assets/05-race.svg)

**Both planned version 5; the store let one have it.** B found it taken, deleted what it had written, took the **turn** of the branch, planned again on version 5 and landed version 6. Both clients got 200, and neither saw a conflict.

<p class="src">trace of two keyed appends sent at once; the filled blocks are the finalize</p>

<!--
This is a real run, with its real times on the test stack.

In this run B did not even send the conditional request: it listed the versions first and found version 5. Where both get past that look, the store
answers the second one's If-None-Match with 412.

"Detach, judge, record" is the left panel of the slide "write first, number last", plus the rows commit_pending, committed_files and commit_authors.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `services/catalog/src/catalog/services/commit_turns.py`
-->

---

# The turn: optimistic until it hurts

<div class="cols wide-left">
<div>

```sql
INSERT INTO sjobod.commit_turns
  (table_uuid, ref, token, handed_to, taken_at, expires_at)
SELECT …, clock.at, clock.at + '30 seconds'
FROM (SELECT clock_timestamp() AS at) clock
ON CONFLICT (table_uuid, ref) DO UPDATE
  SET token = excluded.token, …
  WHERE commit_turns.expires_at <= clock_timestamp()
RETURNING token
```

One statement, so one of two takers wins. The table has one row per branch at most, and a holder that dies is out after 30 seconds without anybody's help.

</div>
<div>

<table class="plain tight">
<tr><td><strong>who</strong></td><td><strong>does</strong></td></tr>
<tr><td>the first try</td><td>takes no turn. It waits if somebody else has one</td></tr>
<tr><td>a commit that lost</td><td>takes the turn for the tries it has left</td></tr>
<tr><td>a stock client that lost</td><td>is <em>handed</em> it with its 409: its Lance retries and knows nothing about it</td></tr>
<tr><td>everybody else</td><td>waits 30 s at most, then races as before</td></tr>
</table>

</div>
</div>

**Without it, a slow writer may never land.** Measured before it was built: against `/insert` in a tight loop, a schema change lost all 10 of its attempts, because Lance cannot rebase it over an append.

<p class="src">services/catalog/src/catalog/services/commit_turns.py · _take · ADR 0186</p>

<!--
Why 30 seconds? It is how long Lance in a client goes on retrying (DEFAULT_COMMIT_RETRY_TIMEOUT).

A stock client's schema change (a `Merge`) is handed no turn, because pylance does not try one again.

Only four threads of a pod may wait for a turn. One more that finds it taken is refused with 409 at once, or waiting writers would use up the threads that
reads need. `/insert` and `version/create` wait without a thread.

A turn handed to a stock client holds only the catalog's own doors back, not other stock clients: waiting for each other's turns, they landed
fewer commits than by racing.

It is no lock. A commit that ignores the turn still cannot corrupt anything, since the store's condition decides. The turn only decides who is
likely to win.

All waiters for one branch in one process share one reader of the row, polling every 20 ms at first and 250 ms at the most. With a reader each,
about fifty waiters used the whole CPU limit.

What it does not do: raise the ceiling of one version at a time per branch.

Sources: `services/catalog/src/catalog/services/commit_turns.py`, `docs/adr/0186-a-commit-that-lost-its-race-takes-its-refs-turn.md`
-->

---

# A client that brings its own manifest

<table class="plain tight">
<tr><td><strong>claim in the staged manifest</strong></td><td><strong>how it is checked</strong></td><td><strong>what a false one would do</strong></td></tr>
<tr><td>the file version is the table's</td><td>against every added data file</td><td>set reader flag 256, which nothing removes</td></tr>
<tr><td>these files are new</td><td>no new fragment may name a file the table already holds</td><td>bring deleted rows back</td></tr>
<tr><td>I changed nothing else</td><td>each kept fragment is compared field by field: row count, row ids, files</td><td>swap rows or break an index</td></tr>
<tr><td>this is a <code>Rewrite</code>, it only compacts</td><td>the rows written are compared with the rows replaced</td><td>change data as "maintenance"</td></tr>
<tr><td>this many rows were deleted</td><td>the deletion files are read</td><td>make every count wrong</td></tr>
<tr><td>the schema's metadata is as before</td><td>reserved keys, and the labels on fields, by field id</td><td>take a classification off a column</td></tr>
<tr><td>the config is as before</td><td>no <code>auto_cleanup</code>, no compaction settings, no feature flags</td><td>delete old versions inside a commit</td></tr>
</table>

**A stock Lance client writes its own manifest, so nothing in it is trusted.** `managed_versions.judge` holds the difference to the version before against some twenty rules, the contract and the primary key among them.

<p class="src">services/catalog/src/catalog/services/managed_versions.py · judge</p>

<!--
This is the door POST /v1/table/{id}/version/create, which deck 4 introduced: the ordinary Lance library calls it by itself on a governed table.

Only what the version adds or changes is checked. An old table that breaks a rule somebody added later can still be written to.

A write larger than the catalog could read through in one request is bounded elsewhere: the rules read manifests, footers and row metadata. They read
values only for the primary key and for the operations that claim to change none.

The bytes that are finalized are a copy made before the rules ran, so the client cannot exchange them in between.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# The contract is a schema diff

<div class="cols wide-left">
<div>

<pre><code>def require_kept(contract, before, after, *, door):
    if contract is None:
        return
    already = set(violations(contract, before))<i>1</i>
    if broken := [v for v in violations(contract, after)
                  if v not in already]:<i>2</i>
        raise InvalidTableStateError(…)</code></pre>

<p class="filename">drop_columns ["start_s"], captured</p>

```text
409 InvalidTableStateError
drop_columns: the commit breaks the table's data contract
'segments' version 1.0.0: column 'start_s' is gone (dropped
or renamed). A breaking change is made by setting a contract
that allows it, under a higher major version, and committing
after
```

</div>
<div>

<ol class="marks">
<li>What was broken already. A branch cut before the contract existed is not blocked by it.</li>
<li>What this commit would break. That alone is refused.</li>
</ol>

<p class="filename">one column of the ODCS v3 document</p>

```json
{"name": "start_s",
 "physicalType": "double"}
```

`slaProperties`, `quality`: refused with 406 when the contract is **set**. The catalog does not run such checks, and keeping the text would let a reader believe that it does.

</div>
</div>

**It compares types and never opens a row**, so it costs the same on a table of any size. It runs on the detached version, before the version has a number.

<p class="src">services/catalog/src/catalog/services/contracts.py · require_kept, violations</p>

<!--
A plain append reads no contract at all: the trace has none of its rows. Lance's insert cannot change the table's schema, and the rows are fitted to
it before.

`required` means that the column is not nullable, and then Lance itself refuses rows with nulls. That is how a statement about values is kept
without looking at values.

physicalType is the Arrow type as pyarrow writes it.

To say that the data is good, a pipeline checks it and puts a Lance tag of its own on the version that passed.

Sources: `services/catalog/src/catalog/services/contracts.py`, `docs/DATA-CONTRACT.md`, `docs/adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md`
-->

---

# Where a process can die

<table class="plain tight">
<tr><td><strong>killed after</strong></td><td><strong>what stands</strong></td><td><strong>who finishes it</strong></td><td><strong>when</strong></td></tr>
<tr><td>judging</td><td>nothing</td><td>nobody has to</td><td></td></tr>
<tr><td>writing the data files</td><td>files no version names</td><td>maintenance's orphan check</td><td>deck 8</td></tr>
<tr><td>the finalize of a stamped commit</td><td>the version, its author, a <code>commit_pending</code> row</td><td>reconciler: writes provenance and event, publishes</td><td>10 to 20 min</td></tr>
<tr><td><strong>the commit of a plain append</strong></td><td>the version, and no author in the catalog's rows</td><td><strong>nobody.</strong> It is counted, and <code>CatalogCommitsUnauthored</code> fires</td><td>10 to 20 min</td></tr>
<tr><td>the transaction with provenance and event</td><td>an <code>events_owed</code> row, <code>owed</code></td><td>the relay publishes it</td><td>5 to 15 s</td></tr>
<tr><td>the publish, before <code>sent</code> is written</td><td>the event is on the bus; the row says <code>owed</code></td><td>the relay publishes again, under the same id</td><td>5 to 15 s</td></tr>
</table>

**Commit first, tell afterwards.** A version nobody was told about can be found, because it is there. An event about a version that never came cannot be taken back, because somebody may have acted on it.

<p class="src">periods: catalog.commitReconcile.graceSeconds 600, .periodSeconds 600 · eventsRelay.periodSeconds 10, grace 5 s</p>

<!--
The fourth row is the honest hole. Lance's insert writes and commits in one call, and mints the transaction's uuid inside it, so the catalog can record
the author only afterwards. Send an Idempotency-Key, and the write goes the stamped way and has no such moment.

"When" is counted from the commit in the rows on the reconciler and from the transaction in the last two, with the chart's defaults and a catalog that is up.
A version is looked for once it is 10 minutes old, and the look comes every 10 minutes; the relay's figures are 5 and 10 seconds.

The version of the fourth row does carry `sjobod.author`. Why the reconciler does not take that for an answer has a slide of its own.

The drill for this kills the catalog outright while four stock clients commit through `version/create`. Every commit that had been answered was there once, and no run was there twice.

The bus drops a repeat within its two minute window by itself. After that, a reader recognises the id.

Sources: `services/catalog/src/catalog/services/commit_authors.py`, `services/catalog/src/catalog/api/commit_reconcile.py`, `services/catalog/src/catalog/api/events_relay.py`, `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# One transaction, and an id nobody can guess

<div class="cols">
<div>

<p class="filename">owed_publisher.py</p>

```python
async with self._database.writing() as session:
    held = await events_owed.owe(session, [owed])
    if commit is not None:
        await provenance.record(session, commit)
# … then publish, and mark the row sent
```

<p class="filename">what it left, captured</p>

```text
provenance   version 6 · insert · dex~alice
             run e47c5b2c-…  job split-recordings
             inputs [{uuid: a68115e1-…, version: 1}]
             event_id  b7c6ef01-352f-8ada-…@COMPLETE
             recorded_at 10:55:43.735317
events_owed  event_id  b7c6ef01-352f-8ada-…@COMPLETE
             state sent
             owed_at     10:55:43.735317
             settled_at  10:55:43.743293
```

</div>
<div>

<p class="filename">core/commit_ids.py</p>

```python
def commit_run_id(key, *, table_uuid, branch,
        branch_identifier, version,
        transaction_uuid):
    fields = (table_uuid, branch or "",
              branch_identifier or "",
              str(version), transaction_uuid)
    mac = hmac.new(key,
        "\x1f".join(fields).encode(), sha256)
    value = int.from_bytes(mac.digest()[:16])
    return str(UUID(int=value, version=8))
```

Everything in the id is a property of the commit. The request, the reconciler and a second replica arrive at **the same id** without asking each other, and `events_owed` has it as primary key.

</div>
</div>

**Lineage without its event, or the event without its lineage, cannot be stored.** The key in the HMAC matters because the other fields can be read from the table: without it, a reader could work out the id and announce the commit first.

<p class="src">services/owed_publisher.py · core/commit_ids.py, commit_run_id (two functions written as one)</p>

<!--
Both rows have the same timestamp to the microsecond because now() in Postgres is the start of the transaction.

Why the transaction's uuid beside the version? After a restore of the store, a version number can be used a second time by another commit.
branch_identifier does the same for a branch that was deleted and created again.

The key is never rotated. A commit announced under two keys would be two runs to every reader.

A catalog without sign-in has no author to sign for. It records the provenance and publishes the event once, with no row behind it.

If this transaction fails, the event is published once anyway, best effort, and the reconciler finds the version without a provenance row later.

Sources: `services/catalog/src/catalog/services/owed_publisher.py`, `services/catalog/src/catalog/core/commit_ids.py`, `services/catalog/src/catalog/services/provenance.py`
-->

---

# The reconciler reads the version log

![w:1130](assets/05-reconciler.svg)

**The table is its own outbox.** Every version already holds its run, inputs, operation and time, so a lost event can be made again from it. A version in the window with no provenance row is announced for the author the catalog recorded, and the mark stays below it until that has happened.

<p class="src">services/catalog/src/catalog/services/commit_reconcile.py · scan_ref</p>

<!--
Every 10 minutes it reads the tables that a commit_pending row names, so an idle table costs nothing. Once an hour the walk reads every table, for
versions that no request filed.

Age is the LastModified the store put on the manifest, against the store's own clock at the listing. The time inside a manifest is the writer's clock,
and may be a day wrong.

A pending row is removed after the table was read, and at the earliest 25 minutes after it was written: the 15 minutes a request may last, and the
10 of the grace.

The horizon is 24 hours because it has to be shorter than what the bus keeps. Announcing something older would give a follower an event whose first copy it
can no longer compare with.

If the mark is above the newest version, the store was restored without its database. Then the branch is read again from the start.

Sources: `services/catalog/src/catalog/services/commit_reconcile.py`, `services/catalog/src/catalog/api/commit_reconcile.py`, `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# Why it does not believe the version's own author

<div class="cols">
<div>

<p class="filename">the attack</p>

Mallory can write files under one table. They stage a manifest with `sjobod.author = dex~alice`, or copy the transaction uuid of a commit Alice made, and get it into the version log past the catalog.

A reconciler that read the author out of the version would now **sign** an event saying that Alice did it.

<p class="filename">sjobod.commit_authors, captured</p>

```text
table_uuid        ec96a3d9-1b0a-…
transaction_uuid  c10b6aea-65cb-…
version           6
ref               ""          main
author            dex~alice   from the token
manifest          8741768905a4182b170ead279f8f…
```

</div>
<div>

<p class="filename">commit_reconcile.py</p>

<pre><code>def _signed_for(record, ref_location, so, *, version):
    if record is None:<i>1</i>
        return None
    if (record.manifest is not None
        and record.manifest !=
            committed_manifest_digest(
                ref_location, so, version)):<i>2</i>
        return None
    return record</code></pre>

<ol class="marks">
<li>The catalog wrote down nobody: the version is counted as <strong>unauthored</strong> and announced for no one.</li>
<li>It wrote down somebody, for another manifest than the one that stands there: the same.</li>
</ol>

</div>
</div>

**The name comes from a row that only the catalog can write, and the digest ties the row to the exact bytes.** The row goes away once the version has been announced and the reconciler has read past it.

<p class="src">services/commit_reconcile.py · _signed_for · services/commit_rows.py · CommitAuthorRow · ADR 0187</p>

<!--
The key of the row has the version beside the transaction uuid. Anybody who can read the table sees the uuid, and could put a manifest with it at another
version.

For a plain append the digest is empty, since the row is written after the commit; the version and the uuid are what it is matched by.

The digest is SHA-256 of the manifest as it will be committed, which is why the catalog makes the renumbered copy before it writes the row.

Sources: `services/catalog/src/catalog/services/commit_reconcile.py`, `services/catalog/src/catalog/services/commit_rows.py`, `docs/adr/0187-a-re-announcement-is-signed-only-for-the-author-the-catalog-recorded.md`
-->

---

# When the change leaves no version

![w:1100](assets/05-states.svg)

**A grant, a drop or a rename has no version log to read back.** So the event is stored *before* the change, with **evidence**: a question whose answer shows whether the change happened. For a grant that is "does OpenFGA hold this tuple?".

<p class="src">sjobod.events_owed.state · services/events_owed.py · services/announcement_intents.py</p>

<!--
A commit's event starts at owed: by the time it is written, the version stands.

The 15 minutes are the lease of the request. While it may still be working, nobody else judges its rows. Every step is one UPDATE or DELETE … WHERE state = 'intended', so of the
request and the relay only one makes the step.

Other evidence: that a name resolves to the uuid (create, rename), that a table's row is gone or retired (deregister), that a project's row stands.

The weakness: evidence shows that a change stands and not who made it. If Alice's request dies and Bob makes the same grant within 15 minutes, Bob's
request takes over Alice's row, and the one event that goes out names Bob.

A refused event is kept until the estate's admin sends it again or ends it.

Sources: `services/catalog/src/catalog/services/events_owed.py`, `services/catalog/src/catalog/services/announcement_intents.py`, `docs/adr/0205-a-changes-announcements-are-filed-before-it-and-a-failed-doors-are-finished.md`
-->

---

# What it does not do

<table class="plain">
<tr><td><strong>limit</strong></td><td><strong>why</strong></td><td><strong>what to do</strong></td></tr>
<tr><td>One version at a time per branch</td><td>each manifest names its whole table, so commits are a chain</td><td>batch rows, or write to a branch</td></tr>
<tr><td>A plain append can land unannounced</td><td>Lance commits inside one call</td><td>send an <code>Idempotency-Key</code></td></tr>
<tr><td>A named run may be a lie</td><td>only the job knows what it read</td><td>review the job; the rule makes it answer</td></tr>
<tr><td>A contract sees no values</td><td>reading rows would make a commit as slow as its table is big</td><td>check in the pipeline, tag what passed</td></tr>
<tr><td>Events can come twice, or late</td><td>two systems, no common transaction</td><td>keep the id; do not count on the order</td></tr>
</table>

**What an answer means.** 200: the version stands. 400, 403 or 406: nothing was committed. 503 with <code>Retry-After</code>: wait and send it again. 500, or no answer at all: you do not know. With a key, send it again; without one, read the table first.

<!--
A 500 can also come after the commit has landed, when the request passed its deadline. Its title is `CommitOutcomeUnknownError`.

One 503 with `Retry-After` is no such promise: the store refused a finalize and then did not say whose version stands. A key covers that case too.

The order of events is the order in which they reached the bus. A re-announced version 5 can come after version 6; the version number in the event is the truth.

Sources: `docs/RESILIENCE.md`, `docs/COMMIT-EVENTS.md`, `docs/WRITE-GOVERNANCE.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
