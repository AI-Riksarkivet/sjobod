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

The numbers were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA. The object store and the bus
were the test suite's stand-ins (moto S3, and a bus with no broker).
-->

---

# An append is judged, committed and announced

![](assets/05-overview.svg)

<!--
The whole deck in one picture. First what happens before the commit, then the commit itself, then what follows it.

None of it is a distributed transaction. The object store decides what is committed. Postgres remembers what is still to be done about it,
and every step after the commit can be repeated.

Four guarantees: no version lands through the catalog unjudged; one commit per version number (the object store's If-None-Match); one commit per
Idempotency-Key; a landed version gets its event. The last has one exception, which comes near the end.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/services/tables/commits.py`
-->

---

# Four questions come before the first byte

![](assets/05-gates-1.svg)

<!--
Every door that writes for its caller goes through one function, write_judge.judge, and it asks in this order:

1. The door's grant, such as can_write_data on the table. A rename also asks on the namespace it lands in.
2. Does the warehouse take writes at all?
3. Does the namespace require a run, and is one named? Asked only of a write that adds data.
4. can_read_data on every input the run names, 64 at most.

Both checks are sent to OpenFGA with HIGHER_CONSISTENCY, so a right that was revoked a moment ago is not answered from a cache. An OpenFGA
that does not answer is no yes: 503.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `services/catalog/src/catalog/api/authz/write_doors.py`
-->

---

# Bob stops at the first, and learns nothing of the rest

![](assets/05-gates-2.svg)

<!--
The order is a security property. Had the run rule been asked first, somebody without a grant could find out which namespaces have the
rule, and which tables exist, by naming them as inputs.

An input that does not exist and one that Bob may not read give the same sentence: "names no table the committer may read (can_read_data)".

The denial is written to the audit trail with Bob as its subject.

Sources: `services/catalog/src/catalog/core/write_judge.py`
-->

---

# Refused at the door, an append writes nothing

![](assets/05-writes.svg)

Objects written to the store for one append, sent in four ways.

<!--
Writes to S3 for the same append sent four ways: any request that creates, copies or deletes an object. Counted in one run of the test stack.

A refusal costs only reads: 5 SQL statements and 6 S3 reads for Bob.

The key costs eight more writes. They buy two things that come later in this deck: a retry that cannot append twice, and an author that is
recorded before the commit.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/api/idempotency.py`
-->

---

# One line on a namespace binds everything beneath it

![](assets/05-rule.svg)

<!--
The property is "sjobod.requires_run": "true", and it is declared when the namespace is created. No other value is accepted, so nobody can
believe that "yes" turned it on.

Under the rule, create, insert and merge_insert must name a run and its inputs, or get 400. Update, add_columns and register cannot carry a
run, so they are closed: 406. To change values there, use merge_insert. Delete and drop_columns add no data and need nothing.

The rule asks that a run is named, not that it is true. The catalog cannot know what a job really read.

Sources: `services/catalog/src/catalog/core/write_judge.py`, `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`
-->

---

# The version itself says where it came from

![](assets/05-stamp.svg)

<!--
These are Lance's own transaction properties, a map of strings in the transaction that the manifest names: sjobod.run_id, sjobod.job,
sjobod.inputs, sjobod.author, and a few more. The platform adds no column to anybody's table.

So the run lands in the same atomic step as the rows, and a copy of the table's files takes it along.

The author comes from the verified token. A client may state it, and is refused if it states somebody else:
400 "sjobod.author names 'dex~bob', but the commit is 'dex~alice''s".

Sources: `services/catalog/src/catalog/core/run_context.py`
-->

---

# Alice and Bob both plan version 5

![](assets/05-race-1.svg)

<!--
Now the commit. A version is one file, the manifest, and its name is the version number. Both have read version 4 and both are about to
write the file for version 5.

Sources: `services/catalog/src/catalog/services/tables/commits.py`
-->

---

# The store gives the name to one of them

![](assets/05-race-2.svg)

<!--
The write says If-None-Match: *, create this only if it is not there. S3 keeps that promise for two requests at the same instant: one gets 200,
the other 412. This one request is the commit. No lock and no database takes part in it.

In the run this was drawn from, Bob did not even send the request: the catalog looked first and found 5 taken.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`
-->

---

# The loser reads version 5 and plans again

![](assets/05-race-3.svg)

<!--
Planning again matters for everything but a plain append. A merge has decided which keys are new; if Alice's commit added one of them, the old
plan would insert it a second time. So the plan runs again against version 5.

What the lost attempt wrote is deleted first. There are 10 tries in all, and then the client gets 409.

A plain append depends on nothing, so there Lance itself moves it onto the newer version.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `lance_docs/lance/format/table/transaction.md`
-->

---

# Both landed, and neither saw a conflict

![](assets/05-race-4.svg)

<!--
Both clients got 200. That one was first and one second is visible only in the version numbers.

Sources: `services/catalog/src/catalog/services/tables/commits.py`
-->

---

# A whole version is written before it has a number

![](assets/05-stamped-1.svg)

<!--
This is how the catalog can judge a commit that Lance would otherwise make in one go. Lance has a detached commit: the complete version, under a
name that starts with d, which Lance never lists as the latest. No reader sees it.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`
-->

---

# The catalog judges it while nobody can read it

![](assets/05-stamped-2.svg)

<!--
What is checked: the data contract, that no primary key repeats, that no label or classification fell off a column, and the encodings.

If a check fails, the catalog deletes the detached version and its data files, and answers 4xx. Nobody has seen a bad version, because there was
never one with a number.

The author is also written down here, with a SHA-256 of the manifest as it will be committed.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `services/catalog/src/catalog/services/contracts.py`
-->

---

# Then one conditional copy makes it version 4

![](assets/05-stamped-3.svg)

<!--
The number also stands inside the manifest, so the catalog first writes a renumbered copy, and then copies that to its final name on the
condition that the name is free. That copy is the commit.

Both detached files are deleted afterwards.

Sources: `services/catalog/src/catalog/services/tables/commits.py`
-->

---

# A writer that lost goes first next time

![](assets/05-turn.svg)

<!--
Measured before this was built: a schema change lost all ten of its attempts against /insert in a tight loop. Lance cannot rebase a schema change
over an append, so each loss meant starting over.

Now a commit that lost takes the branch's turn: a row in sjobod.commit_turns. The catalog's other writers wait for it, 30 seconds at
most, and then race as before. A holder that dies is out when the 30 seconds are.

A stock Lance client that lost is handed the turn together with its 409, since its library retries by itself and knows nothing about turns.

It is no lock. Correctness comes from the store's condition; the turn only decides who is likely to win.

Sources: `services/catalog/src/catalog/services/commit_turns.py`, `docs/adr/0186-a-commit-that-lost-its-race-takes-its-refs-turn.md`
-->

---

# The version lands, and the answer is lost

![](assets/05-key-1.svg)

<!--
Every client meets this sooner or later. Did the append happen? Sending it again might append the rows twice.

With an Idempotency-Key the catalog writes the key into the version itself, as a transaction property. So key and rows land together or not
at all.

Sources: `services/catalog/src/catalog/api/idempotency.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# The retry finds its own key in the version

![](assets/05-key-2.svg)

<!--
Before each attempt the catalog writes down which version it is about to plan, then looks for the key in every version planned under it so far. If
one has it, that version is the answer, and nothing is written.

The order is the trick: a request that loses version 4 to its own earlier copy has already written 4 down, so it finds itself there.

If a planned version cannot be read, the answer is 409 and not a guess.

Sources: `services/catalog/src/catalog/services/tables/commits.py`, `services/catalog/src/catalog/services/idempotency_records.py`
-->

---

# A client's own version is compared with the last one

![](assets/05-difference.svg)

<!--
A stock Lance client writes its own manifest and asks the catalog to commit it. Nothing in it is believed: managed_versions.judge holds it against
the version before, by some twenty rules.

A few things a false manifest could do: bring deleted rows back by naming an old file, swap rows in a fragment it says it kept, change data and
call it compaction, or take a classification off a column.

Only what changed is checked, so an old table that breaks a newer rule can still be written to. The bytes that are committed are a copy
made before the rules ran, so the client cannot exchange them in between.

Sources: `services/catalog/src/catalog/services/managed_versions.py`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

# A contract refuses the commit that breaks a promise

![](assets/05-contract.svg)

<!--
The table's owner sets the contract, an ODCS v3 document. Every commit is held against it: is each promised column there, with its type?

Only what this commit breaks is refused. A branch that was cut before the contract existed is not blocked by it.

It compares types and never opens a row, so it costs the same on a table of any size. A contract with quality rules is refused with 406 when it is
set: the catalog does not run such checks, and keeping the text would let a reader believe that it does.

To break a promise on purpose, set a contract with a higher major version first.

Sources: `services/catalog/src/catalog/services/contracts.py`, `docs/DATA-CONTRACT.md`
-->

---

# The commit splits a crash into two kinds

![](assets/05-death-1.svg)

<!--
Commit first, tell afterwards. A version nobody was told about can be found, because it is there. An event about a version that never came
cannot be taken back, because somebody may have acted on it.

Sources: `docs/RESILIENCE.md`, `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# Somebody finishes what a dead process left

![](assets/05-death-2.svg)

<!--
The files belong to no version. Maintenance deletes them once they are 7 days old, and deck 8 has it.

The reconciler looks every 10 minutes for versions that are at least 10 minutes old and have no provenance row.

The relay looks every 10 seconds for events that are owed to the bus for more than 5. It publishes under the same id, so a repeat can be
recognised.

These are the chart's defaults, with a catalog that is up. The drill for it kills the catalog while four clients commit: every commit that had been
answered was there once.

Sources: `services/catalog/src/catalog/api/commit_reconcile.py`, `services/catalog/src/catalog/api/events_relay.py`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

# One gap stays open: an append without a key

![](assets/05-death-3.svg)

<!--
A plain append is committed by Lance itself, which may move it onto a newer version. The catalog learns the version only afterwards, and records the
author then. Killed in between, the version stands and the catalog has no record of who made it.

It is not announced. It is counted, and an alert fires.

Send an Idempotency-Key and the write takes the other way, where the author is recorded before the commit.

Sources: `services/catalog/src/catalog/services/tables/writes.py`, `services/catalog/src/catalog/services/commit_authors.py`, `deploy/alerting/rules.yml`
-->

---

# Version 5 landed, and nobody was told

![](assets/05-outbox-1.svg)

<!--
The usual answer is an outbox table, written in the same transaction as the change. Here the change is a file in an object store, so there is no
common transaction.

Sources: `docs/adr/0177-the-commit-is-the-outbox.md`
-->

---

# The event is made again from the version

![](assets/05-outbox-2.svg)

<!--
Every version already holds its run, inputs, operation and time. So the table is its own outbox.

A mark says how far each branch has been read, and it stays below version 5 until that has been announced. A version's age is the store's
timestamp on the manifest, since the time inside it is the writer's clock.

It looks back 24 hours, which is shorter than what the bus keeps.

Sources: `services/catalog/src/catalog/services/commit_reconcile.py`
-->

---

# A name inside a version proves nothing

![](assets/05-name.svg)

<!--
Mallory holds a key of the bucket's own, as an operator does. A key that the catalog lends cannot do this: it may not create a version's file. They put a
manifest into the version log past the catalog, with Alice's name in it. A reconciler that believed it would sign an event saying that Alice did it.

So it asks the catalog's own row, sjobod.commit_authors, which only the catalog can write. The row holds the version, the transaction's uuid and,
for a stamped commit, the SHA-256 of the manifest. No row, or another manifest than the one that stands there: the version is counted
as unauthored and announced for nobody.

Sources: `services/catalog/src/catalog/services/commit_reconcile.py`, `docs/adr/0187-a-re-announcement-is-signed-only-for-the-author-the-catalog-recorded.md`
-->

---

# Whoever announces a commit computes the same id

![](assets/05-same-id.svg)

<!--
The id is an HMAC of the commit's own properties: the table's uuid, the branch, the version number and the transaction's uuid. The three do not have to
ask each other. In sjobod.events_owed the id is the primary key, and the event and its provenance row are written in one transaction, so
one cannot be stored without the other.

The HMAC has a key because the other fields can be read from the table. Without it, a reader could compute the id and announce the commit first.

Sources: `services/catalog/src/catalog/core/commit_ids.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# A grant leaves no version, so its event is written first

![](assets/05-grant.svg)

<!--
A grant, a drop or a rename has no version log to read back. So the event is stored before the change, together with a question whose answer shows
whether the change happened. For a grant: does OpenFGA hold this tuple?

Normally nobody has to ask: the request made the grant, and marks the event owed itself. If the grant was refused, it deletes the event.

If the request dies, the relay asks that question 15 minutes later, when the request can no longer be working.

The weakness: the answer shows that the grant stands, not who made it. If Alice's request dies and Bob makes the same grant within those 15
minutes, the one event names Bob.

Sources: `services/catalog/src/catalog/services/events_owed.py`, `services/catalog/src/catalog/services/announcement_intents.py`
-->

---

# After a 5xx or silence, look before you send again

![](assets/05-answers.svg)

<!--
With a key, send it again. Without one, read the table first.

Most 503s come before the commit, and there nothing landed. Two do not say so. In one, the store reported a conflict at the last step and then did
not answer whose version stands. In the other, the request ran past its 300 seconds. The first carries Retry-After like any other 503, so the header
is no proof. A key covers both.

A 4xx speaks for its own request only. A 409 to a second try under the same key says nothing about the first: that one may still be running.

Sources: `docs/RESILIENCE.md`, `services/catalog/src/catalog/services/tables/commits.py`, `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `services/catalog/src/catalog/api/idempotency.py`
-->

---

# What a write does not get you

![](assets/05-limits.svg)

<!--
One version at a time per branch: each manifest names its whole table, so commits are a chain. Batch the rows, or write to a branch.

A named run may be a lie: only the job knows what it read.

A contract sees no values: reading rows would make a commit as slow as its table is big. Check in the pipeline, and put a tag on the version that
passed.

An event can come twice, or late: two systems share no transaction. Keep the id, and do not count on the order.

Sources: `docs/RESILIENCE.md`, `docs/COMMIT-EVENTS.md`, `docs/WRITE-GOVERNANCE.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
