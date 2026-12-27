---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 10 of 13" -->

# The catalog's records

## 37 tables in Postgres, and what each lock, constraint and timer is for

<!--
Assumes deck 4 (what the catalog is) and deck 5 (what happens around a commit).

Rows, answers, races, plans and error messages were captured on 2026-12-27 from the catalog's own code on a real Postgres 19 and a
real OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker). Milliseconds show
the order and the overlap of steps on one machine. They are not production latencies.

Code on the slides is the repository's, shortened where … stands.
-->

---

# Where each fact is decided

<table class="plain">
<tr><td><strong>the fact</strong></td><td><strong>decided in</strong></td><td><strong>by one atomic act</strong></td></tr>
<tr><td>which versions a table has</td><td>the object store</td><td><code>PUT ….manifest</code> with <code>If-None-Match: *</code></td></tr>
<tr><td>which name stands for which table</td><td>the object store: <code>__manifest</code>, itself a Lance table</td><td>a commit of that table</td></tr>
<tr><td>protection, trash, place, contract, labels, holds</td><td>Postgres, schema <code>sjobod</code></td><td>one transaction</td></tr>
<tr><td>who may do what</td><td>OpenFGA</td><td>one write of tuples</td></tr>
</table>

**An object store changes one object at a time.** That is enough to commit a version. A rule about two records ("no two tables share a place") takes a transaction.

Before ADR 0230 these records were objects in the store. A fifth of the production code was the claims, leases and sweeps that held them together. Two alternatives were turned down: Lance tables for the records (every writer would contend on one manifest) and moving the names into Postgres as well (nothing here needs it, and Lance has a format for names).

<p class="src">docs/adr/0230 · Context, Decision, Not chosen</p>

<!--
The row in Postgres also carries the table's name, as a copy for search and listing. Where the two disagree, which happens in the
middle of a change, __manifest is what the catalog goes by.

The cost is a dependency: with Postgres away the catalog's table doors answer 503 (deck 12).

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `lance_docs/lance/format/table/transaction.md`
-->

---

# The schema, and what a delete takes with it

![w:1130](assets/10-schema.svg)

**Everything decided about a table hangs from its row, by uuid.** Deleting the row deletes 13 kinds of child in one statement. A rename changes no key, so contract, labels and commit records stay where they are.

<p class="src">read from pg_constraint at revision 0049: 37 tables, alembic_version included</p>

<!--
PK is a primary key, FK a foreign key, UQ a unique constraint. An arrow goes from the child to the row it refers to.

projects to warehouses and to roles has no cascade: deleting a project that still has either is refused by the database, whatever
the code believes. Its label definitions go with it, and with them the labels.

A table's row has no foreign key to its warehouse. The warehouse is the first segment of the name.

What outlives a table does so on purpose. Provenance still has to answer "what was made from it", and an erasure obligation is the
record of a request. Two small cascades are left out: base_entries under base_records, erasure_releases under erasure_obligations.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/catalog/src/catalog/core/rows.py`
-->

---

# One row, and what it cannot say

<div class="cols">
<div>

<pre><code>object_uuid  uuid PRIMARY KEY
kind         text CHECK (kind IN ('table','namespace'))
claimed_path text COLLATE "C"
UNIQUE INDEX (claimed_path)<i>1</i>
CHECK ((kind = 'table')
       = (claimed_path IS NOT NULL))<i>2</i>

CHECK (protected = (protected_by IS NOT NULL))
CHECK ((dropped_at IS NULL) = (deadline IS NULL)
   AND (dropped_at IS NULL) = (dropped_as IS NULL))

CHECK ((owed_step IS NULL) = (owed_by IS NULL)
   AND (owed_step IS NULL) = (owed_since IS NULL))<i>3</i>
CHECK (owed_step IS NULL OR
  (owed_step IN ('drop','undrop','release'))
   = (dropped_at IS NOT NULL))<i>4</i>
CHECK (revision &gt;= 1)</code></pre>

</div>
<div>

<ol class="marks">
<li>A second table in one place, sent past the catalog:<br><code>23505 … "governed_objects_claimed_path" Key (claimed_path)=(research-081e9a56/d015886a-…) already exists</code></li>
<li>A table always has a place, a namespace never.</li>
<li>A step that nobody began:<br><code>23514 … violates check constraint "governed_objects_owed_by"</code></li>
<li>A drop, undrop or release is owed only by something in the trash; a create or rename only by something that is not.</li>
</ol>

</div>
</div>

**The catalog's code checks first and gives the better answer. The constraint is there for the day the code is wrong.** Two tables in one place would delete each other's files.

<p class="src">sjobod.governed_objects at revision 0049: 28 columns, 14 CHECKs, of which 7 are shown</p>

<!--
The DDL is put together from pg_constraint and pg_indexes, with IN written for = ANY (ARRAY[…]). The errors are Postgres's own, for
statements we sent straight to it.

There is no exclusion constraint. "No table beneath another table's place" is not something these constraints can say, and the next
slide shows what holds it.

A warehouse's bucket is unique in the same way: 23505 "warehouses_bucket".

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/catalog/src/catalog/migrations/versions/r0001_principals.py`
-->

---

# No table inside another: locks on every prefix

<div class="cols wide-left">
<div>

<pre><code>async with waiting_at_most(session, …):          # 10 s
    await _hold_prefixes(session, held_paths)<i>1</i>
    await _require_none_overlaps(session, held_paths, …)<i>2</i>
    row = (await session.exec(insert(Row).values(
        object_uuid=key, claimed_path=path,
        owed_step=step, owed_by=by, …)))<i>3</i></code></pre>

```sql
SELECT CASE WHEN exclusive
            THEN pg_advisory_xact_lock(key)
            ELSE pg_advisory_xact_lock_shared(key) END
  FROM unnest(:keys, :exclusive) AS held(key, exclusive)
 ORDER BY key
```

</div>
<div>

<ol class="marks">
<li>For <code>research/imports/audio</code>: shared locks on <code>research</code> and <code>research/imports</code>, an exclusive one on the path itself.</li>
<li>Then, in a statement of its own, a search for the same path, one above it, or one beneath it.</li>
<li>The row, in the same transaction. The locks go with the COMMIT.</li>
</ol>

"Beneath <code>p</code>" is a range in the index: <code>path &gt;= 'p/' AND path &lt; 'p0'</code>, because <code>0</code> is the byte after <code>/</code>. A <code>LIKE</code> would read a <code>%</code> in a path as a pattern.

</div>
</div>

**Two claims that overlap meet on the shorter path's key, and one of them waits.** `ORDER BY key` gives every claim the same order, so two of them do not deadlock. The search is a second statement so that it sees what it waited for.

<p class="src">services/catalog/src/catalog/services/table_rows.py · claim, _TAKE_LOCKS</p>

<!--
An advisory lock is a lock on a number that the program chooses; Postgres attaches no meaning to it. The number here is a hash of the
prefix. Two prefixes with one hash would only make somebody wait.

READ COMMITTED takes a new snapshot for each statement. A search in the same statement as the locks would see the table as it was
before the wait.

This rule, unlike the unique index, depends on the catalog's code: every writer of a place must come through here.

The casts in the SQL are left out.

The search looks at the locations of tables and at the data directories registered for them, and a data directory is claimed the same way.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `packages/lakehouse/src/lakehouse/records/table_rows.py`
-->

---

# Three claims at once

![w:1150](assets/10-claims.svg)

<div class="cols">
<div>

<p class="filename">pg_locks while the second waits (key, mode, granted)</p>

```text
37662468    ShareLock      A yes   B yes
3364386675  ShareLock      A yes   B yes
1571937832  ExclusiveLock  A yes
1571937832  ShareLock              B no
520483218   ExclusiveLock          B yes
```

</div>
<div>

<p class="filename">what the second is told, 0.5 ms after the first commits</p>

```text
LocationHeldError:
location 'research/imports/audio/part-1'
overlaps the location of table
'research$bronze$recordings'
```

</div>
</div>

**Only the overlapping claim waits.** `research/imports/text` shares its two ancestors with the first claim, takes both locks as shared, and is done in 10 ms.

<p class="src">captured: table_rows.claim in three sessions; the first held its transaction open for 300 ms</p>

<!--
The key 1571937832 is research/imports/audio: exclusive for the one who claims it, shared for the one who claims something beneath it.
37662468 and 3364386675 are the two ancestors.

A claim that waits longer than 10 seconds gives up with 409, code 14, and the client may try again.

Sources: `services/catalog/src/catalog/services/table_rows.py`, `services/catalog/src/catalog/services/row_locks.py`
-->

---

# The question and the change are one statement

<div class="cols wide-left">
<div>

<pre><code>UPDATE sjobod.governed_objects AS o
   SET dropped_at = now(), deadline = now() + :grace,
       drop_id = :drop_id, dropped_by = …,
       owed_step = 'drop', owed_by = :drop_id,
       owed_since = now(), revision = o.revision + 1<i>1</i>
  FROM jsonb_to_recordset(:asked) AS asked(…)<i>2</i>
 WHERE o.object_uuid = asked.object_uuid AND …
   AND o.name = asked.dropped_as<i>3</i>
   AND o.owed_step IS NULL<i>4</i>
   AND o.dropped_at IS NULL
   AND o.protected IS false
   AND (asked.revision IS NULL
        OR o.revision = asked.revision)<i>5</i>
RETURNING o.object_uuid</code></pre>

</div>
<div>

<ol class="marks">
<li>From here the table is dropped. The clock is the database's.</li>
<li>One table, or the tables of a namespace, up to 1,000 in a statement.</li>
<li>Still under the name the caller used.</li>
<li>Nobody is in the middle of something.</li>
<li>As it was when the caller was judged, where a revision was read.</li>
</ol>

<p class="filename">captured, for a protected table</p>

```text
409 ProtectedTableError, code 19
table 'research$silver$segments' is
protected against deletion. …
```

</div>
</div>

**Fewer rows back than asked for means refused, and nothing is changed.** Reading first and updating after would leave a gap in which a colleague protects the table. The reason is looked up only once the answer is no.

<p class="src">services/catalog/src/catalog/services/trashing.py · mark_dropped</p>

<!--
The statement is the one the catalog sent, with twelve more columns, the test of the kind and the casts left out and the parameters
renamed.

A cascade sends its tables in batches, and marks its namespaces with a statement of their own, all in one transaction. It counts the
rows that came back. When one is missing, the transaction is rolled back, so a namespace is marked whole or not at all.

force=true drops a protected table for a caller who may drop it anyway. It overrides the protection and no other condition. A cascade
that is to take protected objects along needs one more right, can_override_descendant_protection.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# Protect it, or drop it: two sessions

![w:1150](assets/10-protect-or-drop.svg)

<div class="cols">
<div>

<p class="filename">session A, psycopg</p>

```sql
BEGIN;
UPDATE sjobod.governed_objects
   SET protected = true, protected_by = …
 WHERE object_uuid = …;   -- UPDATE 1
COMMIT;                   -- 263 ms later
```

</div>
<div>

<p class="filename">session B, 14 ms after A began</p>

```sql
UPDATE sjobod.governed_objects
   SET dropped_at = now(), …
 WHERE object_uuid = … AND protected IS false
   AND dropped_at IS NULL AND owed_step IS NULL
RETURNING object_uuid;    -- UPDATE 0
```

</div>
</div>

**B's `WHERE` was true when it started and false when it could act.** Postgres makes the second UPDATE wait for the row, then tests the condition again on what A left. No lock had to be asked for.

<p class="src">captured: two connections, READ COMMITTED; pg_stat_activity showed B's wait_event as transactionid</p>

<!--
Had A rolled back, B's condition would still have been true and B would have dropped the table.

The re-test applies to the locked row and to nothing else in the statement. A condition on other rows, such as "no table overlaps",
gets no such second look, which is why places need the advisory locks.

Sources: `services/catalog/src/catalog/services/trashing.py`
-->

---

# Which row lock lets what through

<div class="cols">
<div>

<table class="plain tight">
<tr><td><strong>one session holds ↓, another asks →</strong></td><td><strong>key share</strong></td><td><strong>update a column</strong></td><td><strong>delete</strong></td></tr>
<tr><td><code>FOR KEY SHARE</code></td><td>goes on</td><td>goes on</td><td>waits</td></tr>
<tr><td><code>FOR NO KEY UPDATE</code>, or an <code>UPDATE</code></td><td>goes on</td><td>waits</td><td>waits</td></tr>
<tr><td><code>FOR UPDATE</code>, or a <code>DELETE</code></td><td>waits</td><td>waits</td><td>waits</td></tr>
</table>

```python
async def hold_standing(session, object_uuid):
    held = (select(Row.object_uuid)
        .where(Row.object_uuid == object_uuid)
        # FOR KEY SHARE
        .with_for_update(read=True, key_share=True))
    return (await session.exec(held)).first() \
        is not None
```

</div>
<div>

<p class="filename">two sessions, captured</p>

```text
 30 ms  A: DELETE governed_objects …
        DELETE 1, not committed
 42 ms  B: INSERT INTO data_directories …
        waits
231 ms  A: COMMIT
232 ms  B: 23503 violates foreign key
        constraint "data_directories_
        object_uuid_fkey"

… and where A does ROLLBACK instead

229 ms  A: ROLLBACK
229 ms  B: INSERT 1
```

</div>
</div>

**A contract can be written while the table is being protected, and not while it is being deleted.** `FOR KEY SHARE` asks for exactly that: the row's key must stay. `FOR UPDATE` here would make two people who write to one table's records wait for each other.

<p class="src">packages/lakehouse/…/records/governed_objects.py · hold_standing; the matrix was measured with lock_timeout = 60 ms</p>

<!--
Postgres takes FOR KEY SHARE by itself on the parent when a child row is inserted, which is what made B wait. hold_standing takes it
earlier, when a transaction first has to know that the object exists and then writes several rows about it.

"Update a column" means a column outside every unique index that a foreign key could refer to. An UPDATE that changes the uuid or
claimed_path takes the stronger lock, FOR UPDATE. The uuid never changes.

The excerpt's column helper is left out, and the call is broken over more lines.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`
-->

---

# A change that also touches the store: the owed step

![w:1130](assets/10-owed-step.svg)

**A transaction ends where Postgres ends, and a drop also takes a name out of `__manifest`.** So the row first says what is owed. While it does, other changes to that table get 409, "retry". The mark is the drop, and a table's drop that stopped after it is finished, never undone.

<p class="src">services/trashing.py · mark_dropped, claim_undrop, claim_release; api/owed_steps.py · tick</p>

<!--
Eight steps exist: create, register, rename and deregister for a live table's name; drop, undrop and release for the trash; and judge,
which the drift repair uses. One step may be taken over at once: the first write to a table that was only declared takes over its create.

A namespace is the exception to "never undone". When its drop stopped and it still holds something, such as a table created meanwhile,
the timer withdraws the drop and the namespace stands again. The tables already taken out stay in the trash.

Why forward and not back? The event of the drop became owed in the transaction that marked the row, so others may already have been
told. One direction is also easier to get right than two.

The other two arrows into "in the trash" and "standing" have the same dotted twin: an undrop that stopped is finished if the name is
back, and withdrawn otherwise; a release that stopped is withdrawn, and the next one goes on.

What happens after a release, when the bytes go, is deck 8.

Sources: `services/catalog/src/catalog/services/trashing.py`, `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/services/tables/retirement.py`
-->

---

# A drop that died after the mark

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

<p class="filename">after the mark, request stopped</p>

```text
name        …$segments
dropped_at  27 Dec 10:16:53
deadline     3 Jan 10:16:53
owed_step   drop
owed_by     3f4845d7…
revision    2
```

</div>
<div>

<p class="filename">after the timer</p>

```text
name        …$segments
dropped_at  27 Dec 10:16:53
deadline     3 Jan 10:16:53
owed_step
owed_by
revision    2
```

</div>
</div>

<table class="plain tight">
<tr><td><strong>meanwhile</strong></td><td><strong>answer</strong></td></tr>
<tr><td>describe</td><td><code>409 TableChangedError</code></td></tr>
<tr><td>drop it again</td><td><code>409</code>, code 14: "… it changed while this request was being served; describe it and retry"</td></tr>
<tr><td>undrop it</td><td><code>409</code>, code 14: "a drop of this table is still settling; retry shortly"; <code>200</code> once the timer has run</td></tr>
</table>

**How long that lasts depends on how it stopped.** A process that dies leaves the step for its lease, 15 minutes, because a slow request looks the same from outside. A request that fails with an ordinary error hands the step over: `owed_since = 1970-01-01`, and the next tick, at most 30 s later, takes it.

<p class="src">rows of sjobod.governed_objects; api/owed_steps.py · PERIOD_SECONDS = 30; services/request_lease.py · LEASE</p>

<!--
Real rows, other columns left out. No process was killed: the test raised an error that nothing handles, right after the mark. The
caller got 500. The timer was run by hand. Its first tick settled 0, since nothing was old enough. Then owed_since was moved back in
the row, and the next tick settled 1.

The 1970 row is from a second capture, where deregister_table raised an OSError. The next tick settled that one at once; nobody had to make
the row older by hand.

A deadline is judged on the database's clock too. An undrop after it: 409, "its grace period ended at …, so the drop is final and the
trash purge reclaims its bytes".

Sources: `services/catalog/src/catalog/api/owed_steps.py`, `services/catalog/src/catalog/services/request_lease.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# A rename that died has no name at all

<div class="cols wide-left">
<div>

<pre><code>marked = table_claims.mark(database, source, step="rename",
                           detail=detail.model_dump(), …)<i>1</i>
put_back = _move_inheritance_to_the_destination(move, …)
try:
    ns.deregister_table(DeregisterTableRequest(id=segments))<i>2</i>
except Exception:
    _withdraw(move, put_back)
    raise
_register_destination(move, put_back)<i>3</i>
_arrive(move, put_back, …)
settled = table_claims.settle(database, marked, name=dest_id)<i>4</i></code></pre>

<p class="filename">the row, stopped between 2 and 3</p>

```text
name = research$silver$segments   owed_step = rename   revision = 2
owed_detail = {"destination": ["research","silver","phrases"],
               "location": "c48d773b-…", "undoing": false, …}
```

</div>
<div>

<ol class="marks">
<li>The new name and the place go on the row.</li>
<li>Lance's directory namespace has no rename: the old name goes…</li>
<li>…and the new one comes, in a second commit of <code>__manifest</code>.</li>
<li>The row's own copy of the name.</li>
</ol>

<table class="plain tight">
<tr><td><strong>the timer finds</strong></td><td><strong>and</strong></td></tr>
<tr><td>the new name</td><td>completes</td></tr>
<tr><td>the old name</td><td>withdraws</td></tr>
<tr><td>neither</td><td>registers the new one</td></tr>
</table>

</div>
</div>

**Killed between 2 and 3, both names answered `404`, until the timer came.** The rows and files are untouched and the row still claims the place. After the lease the tick registered `phrases`, and it answered `200` at revision 3.

<p class="src">services/catalog/src/catalog/services/tables/rename.py · rename_table; api/name_steps.py · tick</p>

<!--
A client that sees 404 cannot tell this from a table that never was. A drop that stopped answers 409 "retry" instead, because its name
is still in __manifest. This is a gap of up to 15 minutes and 30 seconds, and it needs a process that dies in the short time between
two commits.

Captured by raising an error that nothing handles inside _register_destination. An ordinary error there is undone by the request itself.
The first tick settled nothing, since the lease was not over. Then owed_since was moved back in the row, and the next tick settled it.

"Neither" has an exception: where the new name has been taken or its namespace is gone, the timer registers the old name again.

"undoing" is set when the new name was registered and then refused, so that the timer takes it back although it finds it.

Sources: `services/catalog/src/catalog/services/tables/rename.py`, `services/catalog/src/catalog/api/name_steps.py`
-->

---

# One replica runs a timer

<div class="cols">
<div>

<pre><code>window = await self._window(session)<i>1</i>
if window.claimed:
    return self._served_elsewhere(…)
async with self._database.holding(
        f"sjobod.timer:{self.name}") as lock:<i>2</i>
    if not lock.taken:
        return self._served_elsewhere(…)
    claimed = await self._claim(
        session, window.began)<i>3</i>
    if not claimed:
        return self._served_elsewhere(…)
    outcome = await self._run_work(lock)<i>4</i></code></pre>

</div>
<div>

```sql
INSERT INTO sjobod.timer_windows
       (timer, window_start, claimed_by, claimed_at)
VALUES (…, clock_timestamp())
ON CONFLICT (timer) DO UPDATE SET …
 WHERE timer_windows.window_start
       < excluded.window_start
    OR timer_windows.window_start
       > clock_timestamp() + :period
RETURNING timer
```

</div>
</div>

<ol class="marks">
<li>The database's clock, rounded down to the timer's period. Pods never compare clocks.</li>
<li><code>pg_try_advisory_lock</code> on a login of its own: it says nobody is at it now, and a dead pod's lock ends with its connection.</li>
<li>The row says nobody has done this window already. The second <code>OR</code> rescues a timer whose row was written by a clock gone wrong.</li>
<li>The lock is checked every 5 s at most, and the work is cancelled if it is gone.</li>
</ol>

**No leader is elected, and each of the nine timers is decided on its own.** The price is one extra login per running timer, and work that must be safe to repeat: a tick cut short runs again in the next window.

<p class="src">services/catalog/src/catalog/services/timer_windows.py · Timer._taken, Timer._claim</p>

<!--
A Kubernetes lease would do the same job with a second system to ask and a clock on each side. The database is already there, and it is
what most of the timers work on.

A session lock needs a session. A pooler in front of Postgres must therefore give one client one connection ("session mode").

The nine: events-relay, owed-steps, idempotency-expiry, erasure-release, commit-reconcile, commit-walk, branch-trash,
manifest-reclaim, declaration-converge. In a read-only window they are held, and count as held.

The sessions around the two reads, and the error handling, are left out of the excerpt.

Sources: `services/catalog/src/catalog/services/timer_windows.py`, `services/catalog/src/catalog/api/timers.py`
-->

---

# Three pods, one timer, four windows

![w:1150](assets/10-timers.svg)

<p class="filename">SELECT * FROM sjobod.timer_windows, one window later</p>

```text
timer                window_start            claimed_by   claimed_at
catalog-owed-steps   2026-12-27 11:04:30+00  pod-1        2026-12-27 11:04:30.035425+00
```

**Every window ran once, on whichever pod got the lock first.** In windows 2 to 4 all three asked within a millisecond of each other. The two that lost waited for the next window without trying again. `timer_turns_total` counts each turn as `ran`, `failed`, `elsewhere`, `held` or `unread`, and an alert fires when no window has been claimed for three periods.

<p class="src">captured: three Timer objects on one database, period 2 s instead of 30, work that sleeps 0.5 s</p>

<!--
The alert is LakehouseTimerStopped. Deck 12 shows its expression.

A tick that fails still used up its window. It is counted as failed, and the next window tries again.

Sources: `services/catalog/src/catalog/services/timer_windows.py`, `deploy/alerting/rules.yml`
-->

---

# The life of an Idempotency-Key

<table class="plain tight">
<tr><td><strong>moment</strong></td><td><strong>state</strong></td><td><strong>planned_versions</strong></td><td><strong>held_until</strong></td><td><strong>answer kept</strong></td></tr>
<tr><td>claimed, before anything is done</td><td>in_progress</td><td>{}</td><td>now + 60 s</td><td></td></tr>
<tr><td>before the commit</td><td>in_progress</td><td>{2}</td><td>renewed every 20 s</td><td></td></tr>
<tr><td>answered</td><td>done</td><td>{2}</td><td></td><td>200, {"version": 2, "num_inserted_rows": 1}</td></tr>
<tr><td>attempt lost, taken over</td><td>done</td><td>{2, 3}</td><td></td><td>200, {"version": 2, "num_inserted_rows": 1}</td></tr>
</table>

<div class="cols">
<div>

```sql
INSERT INTO sjobod.idempotency_keys (scope, key, …)
VALUES (…)
ON CONFLICT (scope, key) DO NOTHING
RETURNING key;
-- no row back: somebody has it, so
SELECT …, clock_timestamp()
  FROM sjobod.idempotency_keys
 WHERE scope = … AND key = … FOR UPDATE;
```

</div>
<div>

<table class="plain tight">
<tr><td><strong>the same key again</strong></td><td><strong>answer</strong></td></tr>
<tr><td>same request, done</td><td>the first answer, 200</td></tr>
<tr><td>another body or table</td><td>400, code 13: "send a new key"</td></tr>
<tr><td>the first is still running</td><td>409, code 14</td></tr>
<tr><td>the first has lost its lease</td><td>looks for the commit first</td></tr>
</table>

</div>
</div>

**The version a request plans is written down before it commits.** The one that takes over looks at version 2, finds this key in it, and answers 200 without appending: the table had 4 rows, 3 and the new one.

<p class="src">services/catalog/src/catalog/services/idempotency_records.py · _claim, plan, record_outcome</p>

<!--
Real rows of one key, 9d1d3886-…, on research$silver$segments. The scope is a hash of the caller, so two people may use the same key.
For the last line the lease was set to the past by hand.

Deck 5 shows the other half: the key is a transaction property of the version itself.

A row lives 24 hours by default, and catalog-idempotency-expiry deletes 1,000 at a time with SKIP LOCKED.

Sources: `services/catalog/src/catalog/services/idempotency_records.py`, `services/catalog/src/catalog/core/rows.py`
-->

---

# A schema change is one transaction

<div class="cols wide-left">
<div>

<pre><code>async def _apply(connection, roles):
    async with connection.begin():
        await connection.execute(select(
            func.pg_advisory_xact_lock(_MIGRATION_LOCK)))<i>1</i>
        await connection.execute(select(func.set_config(
            "lock_timeout", "10s", true())))<i>2</i>
        newest = head()
        verdict = _judge(await _held(connection), newest)<i>3</i>
        if isinstance(verdict, SchemaAheadError):
            raise verdict
        if isinstance(verdict, str) and verdict != newest:
            return verdict
        await connection.run_sync(upgrade, roles)<i>4</i>
    return newest</code></pre>

</div>
<div>

<ol class="marks">
<li>A second Job waits here as long as the first takes.</li>
<li>Only after that: no more than 10 s for a table in use.</li>
<li>Reads the revision and the floor.</li>
<li>Every pending Alembic revision, together with its GRANTs. All or none.</li>
</ol>

<table class="plain tight">
<tr><td><strong>the schema is</strong></td><td><strong>an image</strong></td></tr>
<tr><td>at its own revision</td><td>starts</td></tr>
<tr><td>behind it</td><td>waits 10 min, then exits</td></tr>
<tr><td>ahead, floor known</td><td>starts: a rollback works</td></tr>
<tr><td>ahead, floor unknown</td><td>refuses to start</td></tr>
</table>

</div>
</div>

**The floor is the oldest image a schema still serves, and it is a row in the database.** During a rolling update old and new pods share the tables, so a release adds first and takes away one release later. There are no down migrations: going back would have to throw away what was written since.

<p class="src">services/catalog/src/catalog/core/schema.py · _apply, _judge; head 0049, floor 0032</p>

<!--
A release's hook Job runs `python -m catalog.schema migrate` as sjobod_migrator before the new pods roll. A pod never changes the
schema; its own role may not.

The message of a pod that is too new: "the catalog's database schema is at revision 0048 and this image needs 0049: the migration Job
has not applied it". The sentence is from the code, with the numbers filled in.

Whether a floor is right is the author's judgement, checked by tests in part. Revision 0040 needs a read-only window: ADR 0230 says
why.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/schema.py`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# Two migrations and a table in use

![w:1150](assets/10-migrations.svg)

<p class="filename">the two Jobs' last lines</p>

```text
the catalog's database refused: canceling statement due to lock timeout: LockNotAvailable (SQLSTATE 55P03)  exit 1
the catalog's database schema is at revision 0049                                                           exit 0
```

**The first Job failed and left nothing behind.** Revision 0048 had been applied inside its transaction and went back with it. Giving up after 10 s matters: while an `ALTER TABLE` waits for a table, everybody who comes later, readers too, waits behind it.

<p class="src">captured: 0047 to 0049, with ROW EXCLUSIVE held on sjobod.provenance by another session</p>

<!--
pg_locks at 5.5 seconds: the first Job holds the advisory lock and waits for a ShareLock on provenance, which building an index needs.
The second waits for the advisory lock. This index build holds up later writers only; an ALTER TABLE would hold up readers too, and the
limit is the same for both. The other session also held ROW EXCLUSIVE on events_owed and governed_objects.

On 200,000 rows of provenance the index build of 0049 held up writers for 0.09 s.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/migrations/versions/r0001_principals.py`
-->

---

# Three roles that cannot log in

<div class="cols">
<div>

<table class="plain tight">
<tr><td><strong>table</strong></td><td><strong>sjobod_catalog</strong></td><td><strong>sjobod_maintenance</strong></td></tr>
<tr><td>governed_objects</td><td>all four</td><td>select</td></tr>
<tr><td>contracts, labels, roles</td><td>all four, roles no update</td><td>nothing</td></tr>
<tr><td>provenance</td><td>insert, select</td><td>nothing</td></tr>
<tr><td>erasure_obligations</td><td>no delete</td><td>nothing</td></tr>
<tr><td>committed_files</td><td>no update</td><td>select, delete</td></tr>
<tr><td>maintenance_due</td><td>select</td><td>its own</td></tr>
<tr><td>events_owed</td><td>all four</td><td>insert, 4 columns</td></tr>
<tr><td>schema_floor</td><td>select</td><td>select</td></tr>
</table>

</div>
<div>

<p class="filename">each tried, as that role</p>

```text
sjobod_maintenance> UPDATE sjobod.governed_objects …
42501 permission denied for table governed_objects

sjobod_maintenance> SELECT … FROM sjobod.contracts
42501 permission denied for table contracts

sjobod_catalog> ALTER TABLE sjobod.governed_objects …
42501 must be owner of table governed_objects

$ psql -U sjobod_catalog
FATAL: role "sjobod_catalog" is not permitted
       to log in
```

</div>
</div>

**Maintenance deletes files, so it may do least here.** It cannot lift a protection or move a deadline, whatever its code believes. The catalog cannot change or delete a row of `provenance`, or alter a table. Doors of the catalog for everything maintenance reads were considered: far more to build, and the check would be ours instead of the database's.

<p class="src">information_schema.role_table_grants at revision 0049; each GRANT stands in the migration that makes the table</p>

<!--
The third role, sjobod_migrator, owns the tables. A migration runs as it and nothing else does.

"All four" is select, insert, update and delete. Maintenance's insert on events_owed covers event_id, topic, body and state, and it
cannot read back what it wrote.

The insert-and-select rule holds for provenance and provenance_declared. provenance_links and provenance_tables can be updated.

Sources: `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `docs/OPERATORS.md`, `deploy/fixtures/postgres/chart/files/provision.sql`
-->

---

# A login that lasts an hour

<div class="cols">
<div>

```sql
CREATE ROLE "{{name}}" LOGIN PASSWORD '{{password}}'
  VALID UNTIL '{{expiration}}' IN ROLE {{base}};
```

</div>
<div>

```sql
session_user  v-test-sjobod_catalog-e5c7ef096cca
current_user  sjobod_catalog
```

</div>
</div>

![w:1130](assets/10-login.svg)

**The render refuses times that do not add up:** `recycle 900 + refresh 900 + 120 + request deadline 300 < ttl 3600`. So a connection is replaced long before the login it was opened with ends. No pod restarts for it: the pool reads the mounted file each time it opens a connection. Revoking the login by hand ended its session, and the next query ran as the next login without an error.

<p class="src">chart/files/database-credential.json; chart/templates/_helpers.tpl; the times are the chart's defaults, drawn to scale</p>

<!--
The secret store's database engine runs the CREATE ROLE as sjobod_issuer, which may grant the three roles and cannot act as one
(ADMIN TRUE, INHERIT FALSE, SET FALSE: Postgres 16 and later). ESO asks for a new login every 15 minutes and writes it to a Secret; the
kubelet delivers it to the pod within about two minutes, which is the 120 in the sum. The names have a suffix that only ever occurs once.

The picture is worked out from the settings. The two lines at the top right, and the revocation, are captured: connection 20219 ran as
the first login, and after the revocation 20237 as v-test-sjobod_catalog-71898bd45cb1. The old login then got "password authentication
failed", and so did one past its VALID UNTIL. VALID UNTIL is checked at login only, which is why connections have an age limit.

Sources: `chart/files/database-credential.json`, `chart/templates/_helpers.tpl`, `chart/templates/external-secrets.yaml`, `packages/lakehouse/src/lakehouse/database.py`, `docs/OPERATORS.md`
-->

---

# What an index is worth here

![w:1150](assets/10-reads.svg)

<p class="filename">the query the owed-steps timer sends every 30 s: EXPLAIN (ANALYZE, BUFFERS), shortened</p>

```text
Index Scan using governed_objects_owed on governed_objects  (actual time=0.004..0.006 rows=3.00 loops=1)
  Index Cond: (owed_since < (statement_timestamp() - '00:15:00'::interval))
  Buffers: shared hit=3
```

**A partial index holds only the rows its question is about.** `… (owed_since) WHERE owed_step IS NOT NULL` is 16 kB beside a table of 21 MB, and a row enters it only while it owes something. The timer can therefore ask twice a minute at no cost that shows.

<p class="src">measured: 200,000 rows of governed_objects in cache, third run; the bars are pages of 8 kB read</p>

<!--
The query is the condition of trashing.left_owed with fewer columns. "Does a path overlap?" is measured on governed_objects alone; the
catalog's own check looks at data_directories too.

The condition of the query must imply the condition of the index, or Postgres cannot use it.

The namespace listing is the dearest one here. Postgres reads all 999 rows of the namespace and
sorts them to keep 100, although the index has them in that order: it expected 40 rows, and for so few that plan is the cheaper one. The index for it, governed_objects_standing_tables_by_name, is as large as the table itself.

Sources: `packages/lakehouse/src/lakehouse/records/governed_objects.py`, `services/catalog/src/catalog/services/trashing.py`
-->

---

# Restored from two backups that disagree

![w:1130](assets/10-restored.svg)

<table class="plain tight">
<tr><td><strong>is not in this database</strong></td><td><strong>so when this database is lost</strong></td></tr>
<tr><td>rows, versions, names, transaction properties</td><td>they are still in the buckets, and any Lance program reads them</td></tr>
<tr><td>grants: OpenFGA, with a database of its own</td><td>they need their own dump, taken in the same window</td></tr>
<tr><td>passwords and signing keys: the secret store</td><td>logins are issued again</td></tr>
</table>

**Nothing repairs a disagreement by itself, so both are copied while nothing can change.** The read-only window comes first, then 900 s for vended credentials to run out, then both databases and the buckets. A row from Friday and files from Monday describe a table that never existed.

<p class="src">docs/runbooks/RUNBOOK-restore.md · The restore point, What a restore leaves</p>

<!--
With no backup at all, what is gone for good is what was decided: projects and warehouses, contracts, protection, labels, the trash and
open erasures. Who made a version is still written in the version's transaction properties, and no longer quick to ask for.

Deck 12 has the order of a restore and what its drill checks.

Sources: `docs/runbooks/RUNBOOK-restore.md`, `docs/DURABILITY.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
