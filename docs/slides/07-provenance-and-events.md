---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 7 of 13" -->

# Provenance and events

## One commit, three records, and how they are made to agree

<!--
Assumes deck 5: how a write is judged and committed, and how an event is owed to the bus.

First the three records and what happens when one is missing. Then the walk back through a table's sources. Then the event, its signature and the
feed.

The example: recordings was read to write segments, and segments was read to write words. Alice may see all three. Bob may see recordings and words.

Rows, events and answers were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA. The object store and the bus
were the test suite's stand-ins (moto S3, and a bus with no broker).
-->

---

# One commit leaves three records

![](assets/07-records-1.svg)

<!--
The example is version 7 of segments, written by the job split-recordings, which read version 2 of recordings.

The version lies in the object store. Its provenance is rows in Postgres. Its event is a message on NATS JetStream, the bus. The job sent its run id
with the write, and the same id stands in all three.

Look closely in the event: there your run id is the parent. The commit has a run id of its own, 30215af0, because the catalog did it. One run of
yours that writes three tables is the parent of three commits, and a lineage tool files them under it.

A commit that names no run has three records too, with nothing in that field.

Sources: `services/catalog/src/catalog/core/run_context.py`, `services/catalog/src/catalog/core/lineage_emit.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Each record answers a question of its own

![](assets/07-records-2.svg)

<!--
What are the rows? Only the version can say. The other two hold no row of anybody's table.

What was it made from? The version says so for itself. To ask it for a whole chain, and in both directions, you need an index, and that is what the
rows are.

What is new since I last looked? That needs an order over all tables, and the stream has one.

They are kept for different times. The version as long as the table's retention says. The provenance rows for good: the catalog's own database role
may not delete them. The event for seven days, nats.streamMaxAgeSeconds.

Sources: `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`, `services/catalog/src/catalog/migrations/versions/r0008_provenance.py`, `chart/values.yaml`
-->

---

# Provenance and the owed event share one transaction

![](assets/07-together.svg)

<!--
The version is the commit, and the truth. The other two follow from it.

Right after it, one transaction writes the provenance rows and the event, as a row that is owed to the bus. So those two cannot disagree with each
other. They can only be late, both at once. Then the event is published and its row is marked as sent.

In a traced insert the version landed 97 ms after the request came in, the transaction was done at 155, and the event was out at 156. One machine,
before the merge of December.

The exception: if Postgres does not answer after the commit, the event is published once without a row. The provenance is then missing until the
reconciler comes by.

Deck 5 has the states of an owed event, and what finds a version that has neither row.

Sources: `services/catalog/src/catalog/services/owed_publisher.py`, `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# The inputs are written down before the commit

![](assets/07-declared-1.svg)

<!--
Now a crash, with real rows. A job writes version 2 of words, and it read a new table, notes.

Before the commit can land, the catalog writes the pair down in provenance_declared. It says: words may be made from notes. If Postgres does not
take that row, there is no commit: 503.

A pair that already has a link is not declared again. It has nothing new to say.

There is no version 2 yet, and no link.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/services/table_claims.py`
-->

---

# The catalog dies, and lineage misses what an erasure finds

![](assets/07-declared-2.svg)

<!--
The version landed. The transaction that records it did not. The data has flowed, and /upstream does not say so.

On a lineage page that is a short gap. When somebody must be erased, "find everything made from this table" with a gap is a leak. So the erasure
walks declarations as well as links. Deck 9 has the erasure.

The price: a declaration whose commit failed stays for good, because the catalog cannot always tell a failed commit from one that landed with its
answer lost. An erasure may look at a table too many. It must never look at one too few.

For the capture the transaction was left out. The process itself was not killed.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/services/erasure_derived.py`
-->

---

# The reconciler adds the link, with the declared time

![](assets/07-declared-3.svg)

<!--
Between 10 and 20 minutes later the reconciler finds a version without provenance. It reads the run, the inputs and the time from the version, and
writes the link and the event that were lost.

Look at the time: it is that of the declaration, before the commit, and not when it was found. An erasure asks when a table first took data from
another, and must not get an answer that is too late.

An exception: the version holds the names of its inputs, and the reconciler looks up which table has that name
now. If an input was renamed in those minutes, the link is missing, or leads to the table that took the name. The declaration holds the uuid, so
the erasure still finds the right one.

And one version it cannot repair: a plain append sent without an Idempotency-Key. If the catalog dies right after Lance has committed it, nobody recorded
its author. The version is counted, an alert fires, and the link is never added. The declaration stays, so an erasure still finds the table. Deck 5
has that gap.

The reconciler looks back 24 hours.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/api/commit_reconcile.py`, `services/catalog/src/catalog/services/tables/writes.py`, `docs/COMMIT-EVENTS.md`, `chart/values.yaml`
-->

---

# Six commits read recordings, and one link says so

![](assets/07-one-link.svg)

<!--
A link joins two tables, and not two versions. A pipeline that has run ten thousand times has left ten thousand commits and one link. That is why a
walk stays small.

The link keeps the first time and the newest commit, here version 7. From there you get to the run. Which version of recordings each commit read is
not lost: it stands in the commit's own row, and /provenance answers it.

Version 6 is a restore. It names no inputs, though its rows came from commits that did.

The catalog has no statement that takes a link away. A table once filled from A and now only from B still shows A.

Both ends are uuids, so a rename changes nothing here.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/migrations/versions/r0008_provenance.py`, `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# One query finds every table one link away

![](assets/07-walk-1.svg)

<!--
What was words made from? This is GET /management/v1/table/research$gold$words/upstream.

It is one ordinary SQL statement on provenance_links. The primary key starts with out_table, so it is an index read. Downstream is the same
statement the other way round, with an index of its own.

Sources: `services/catalog/src/catalog/services/provenance.py`, `services/catalog/src/catalog/migrations/versions/r0008_provenance.py`
-->

---

# The next query starts from all that were found

![](assets/07-walk-2.svg)

<!--
Two tables went in, and one statement asked for both. So a walk costs one statement for each level, however many tables a level has.

Tables the walk has already met are left out in the same statement. Two tables that are written from each other therefore end the walk, and do not
send it round in circles.

Sources: `services/catalog/src/catalog/services/provenance.py`
-->

---

# The third finds nothing, and the walk is over

![](assets/07-walk-3.svg)

<!--
Two limits end it as well: 20 links, and 500 tables. The statement asks for one more than there is room for, so the catalog knows that more exist
without counting them. The answer then says complete: false.

An erasure's walk has neither limit.

Why 500? Every table in the answer is asked about in OpenFGA. Measured on one machine, before the merge of December, with 2,000 tables made from
one: 370 ms for the request, of which about 5 were SQL and about 210 were ten batches of 50 checks. The limit bounds the checks.

A graph database inside Postgres, Apache AGE, was considered. Its MERGE makes duplicate nodes when two write at once, and its path search lists
every path. A loop of plain statements was enough.

Sources: `services/catalog/src/catalog/services/provenance.py`, `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`
-->

---

# Alice may see all three, and gets the whole path

![](assets/07-readers-1.svg)

<!--
We go back to version 1 of words, before notes was read. Same question, two people. Alice gets both tables with their depth, and both links with the commit and the run behind each.

complete: true means that nothing was left out for lack of a right, and that nothing lies beyond the limits.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`
-->

---

# Bob learns the source, and that something was left out

![](assets/07-readers-2.svg)

<!--
Bob may read words and recordings, and has no right on segments. This is all they are told: recordings is a source, it is reached through something
hidden, and the answer is not complete. No name, no uuid, no links.

Why is depth null? "2" would say how many tables lie hidden between.

Why show recordings at all? They have a right to it, and may be the one who answers for it. The walk therefore runs over everything and leaves out
afterwards. The other way round, it would have stopped at segments.

Asked about segments itself, Bob gets the same 404 as for a table that does not exist.

One exception: a table that has ended has no grants left. An admin of its project or of the estate still sees its last name.

Sources: `services/catalog/src/catalog/api/v1/endpoints/table_lineage.py`, `docs/LINEAGE.md`
-->

---

# An event is an envelope with a run inside

![](assets/07-letter-1.svg)

<!--
Two standards, one in the other. CloudEvents is the envelope: which message is this, of what kind, about what. OpenLineage is the letter: which run,
what it read, what it wrote. A tool that knows OpenLineage takes the letter as it is.

The id is computed from the commit, so whoever announces it again uses the same one. That is what makes a repeat harmless. Deck 5 shows how.

The event holds no rows. It does hold the column names and the table's place in the bucket, so not everybody may read it.

Sjöbod's own parts are the facets that start with sjobod_: the author, the table's uuid, the version, the signature. A change without rows, such as
a rename, has a dataset inside instead of a run.

Sources: `packages/lakehouse/src/lakehouse/events/cloud_events.py`, `packages/lakehouse/src/lakehouse/events/openlineage.py`, `docs/COMMIT-EVENTS.md`
-->

---

# The signature covers the letter, not the envelope

![](assets/07-letter-2.svg)

<!--
The catalog signs with a key of its own, Ed25519. The signature lies inside the letter as one more facet and covers everything there but its own
value: also who signed, with which key, and for whom.

JSON may be written again on the way, with other spaces and in another order. So signer and reader both first bring it to one spelling, RFC 8785,
and sign and check those bytes.

The envelope is not signed. Its id, type, subject and time are read off the letter. Believe the letter.

The key's id is a fingerprint of the public key, so a reader knows which one to try.

Sources: `packages/lakehouse/src/lakehouse/events/signing.py`, `docs/COMMIT-EVENTS.md`
-->

---

# Mallory changes the author on the way

![](assets/07-letter-3.svg)

<!--
To do this Mallory would have to be able to publish on the bus, where of the lakehouse's own users only the catalog may write this topic. The
signature is for the day when somebody can.

They keep the old signature, since they cannot make a new one without the catalog's key. Signing with a key of their own does not help: the signer
must be on the list, and that is checked before any key is read.

Sources: `packages/lakehouse/src/lakehouse/events/signing.py`, `chart/values.yaml`
-->

---

# The bytes no longer fit, and the feed drops it

![](assets/07-refused.svg)

<!--
The catalog rebuilds the bytes from the letter as it arrived and holds the signature against them. They differ, so the event is not in the page.

Nothing in the answer tells the follower. Their cursor moves past it, and catalog.commit_feed.events counts it as refused. This was captured with an
event of words: a copy with dex~mallory as its author, put on the stream by hand, was read and not served.

Not even an account that reads the whole feed gets it.

This is with signing.doors at "enforce", the chart's default. "observe" lets it through and counts it, for a change of signers.

Whoever stores events can check them later as well. It takes a JCS library, an Ed25519 library and the public key, and no code of Sjöbod's.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `packages/lakehouse/src/lakehouse/events/door_verdict.py`, `docs/COMMIT-EVENTS.md`
-->

---

# What cannot be checked is not called false

![](assets/07-unreadable.svg)

<!--
Two failures that look alike. A signature that does not fit is an answer, and it is final: pass over it. A secret store that does not answer says
nothing about the event.

If the catalog passed over that one as well, an honest event would be lost to every follower that asked just then, and nobody would know. So the
page ends before it, and the cursor stays there. The next poll tries again.

A replica remembers what it has checked. A refusal it keeps, and an approval for as long as it trusts the key list it was made with, a minute.
So a store that is away for longer than that stops the feed, and loses nothing.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `packages/lakehouse/src/lakehouse/events/published_keys.py`, `services/catalog/src/catalog/api/commit_feed_verdicts.py`
-->

---

# A new key is listed before it signs

![](assets/07-rotation-1.svg)

<!--
Each signer has two secrets: the seed it signs with, which nobody else may read, and the list of public keys, which every reader of signatures
reads. Blue is the old key.

First the new public key goes on the list, beside the old one. Nothing is signed with it yet.

In the other order, the signer finds that its new key is not on its own list. It then holds no key and is not Ready: it stops, rather than send
events that everybody would refuse.

The distances on this axis are not to scale.

Sources: `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `docs/OPERATORS.md`
-->

---

# Within five minutes the signer changes over

![](assets/07-rotation-2.svg)

<!--
The signer reads its seed again every five minutes. Nothing is restarted.

A reader keeps the list for 60 seconds. If it meets a key it does not know before that, it reads the list again at once, though at most every 30
seconds so that forged key ids cannot make it hammer the store. An event it cannot settle yet waits, as on the slide before.

Sources: `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `packages/lakehouse/src/lakehouse/events/published_keys.py`
-->

---

# The old key stays while its events can still be read

![](assets/07-rotation-3.svg)

<!--
The stream keeps events for seven days. For as long, the old key must be on the list, or a follower who is a few days behind would miss honest
events.

The list holds one previous key. Hence the rule: change at most once in seven days. The old key really leaves at the next change.

A leaked key is another matter. It has to leave the list at once, and the events it signed in the last week stop verifying.

The development store does this by itself on a command. For the platform's own store there is a rule and no written procedure yet.

Sources: `docs/OPERATORS.md`, `chart/values.yaml`
-->

---

# Bob is served three of eleven, and the cursor says 11

![](assets/07-bobs-page.svg)

<!--
The commit feed is GET /management/v1/commit-events. The catalog reads the stream from the place you name, and asks for each event whether you may
see every table in it, also its inputs. Events 3, 4 and 6 to 11 name segments.

The cursor is the last message read, and not the last one served. Otherwise Bob would ask for 6 again and again.

The rights are asked again for every page, so a right taken away counts from the next one.

A page ends early when its events name more than 50 tables. That is one batch of checks.

What Bob can see is that something happened: the cursor moves by every commit on the estate.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# A follower saves one number: its cursor

![](assets/07-follow-1.svg)

<!--
It has read up to 11 and saved it. Next it asks since=11.

The catalog keeps nothing about its followers. No registration, nothing to clean up when one stops, and any replica can answer any page.

Deck 2 has the code of such a follower.

Sources: `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `packages/lakehouse/src/lakehouse/events/bus.py`
-->

---

# It handles two more, and dies before saving

![](assets/07-follow-2.svg)

<!--
The cursor is saved last, on purpose. Had it been saved first, 12 and 13 would be marked as read and nobody would have handled them.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# It comes back to 11, and misses nothing

![](assets/07-follow-3.svg)

<!--
It sees 12 and 13 once more. Nothing is lost, and two things come twice.

A repeat also happens without a crash. The stream recognises the same id for two minutes. If the reconciler sends an event again after ten, the
stream holds it twice.

So the follower keeps the ids it has handled, for longer than the stream keeps events, and lets the mark and the effect stand in one transaction.
Exactly once is something the follower makes. No part here promises it.

Sources: `docs/COMMIT-EVENTS.md`, `chart/templates/nats-stream-job.yaml`
-->

---

# A follower away too long is told so

![](assets/07-reset.svg)

<!--
After seven days events expire. This follower had read up to 2, and 3 and 4 went while it was away.

The catalog sees that the oldest event after the cursor is not the next one, and says reset: true. Then read the tables themselves again, and follow
from there. Without that flag, the follower would believe that nothing had happened.

It also says reset when the stream was made anew and ends before your cursor.

since=0 never says reset: whoever asks from the beginning claims to have read nothing.

In the capture the first four messages were dropped by hand. No week went by.

Sources: `packages/lakehouse/src/lakehouse/events/bus.py`, `docs/COMMIT-EVENTS.md`
-->

---

# A late event gets a late number: order by version

![](assets/07-late.svg)

<!--
Numbers made up for the drawing. Version 6 was committed, and its event got lost for some minutes. By the time it is on the stream, 7 and 8 are
there already.

seq says when a message reached the stream. sjobod_lance.version says where the commit stands in its table. So follow a table by version, and let a
lower version that comes late not overwrite what you know.

If the platform restores the estate to an earlier point, a version number can come twice, for two commits. They have two ids, and the later one
holds.

Sources: `docs/COMMIT-EVENTS.md`
-->

---

# The bus allows a topic, the feed asks about each table

![](assets/07-doors.svg)

<!--
Why not let clients read the bus? It would be quicker, and no code of ours.

A bus knows topics. Whoever may read this one reads every event of every project, with column names and places in the bucket. The feed asks for
every event whether this caller may see the tables in it.

The price is polling: a follower is as late as its interval.

It is still the same stream. The feed keeps no copy, and reads the bus by number. What the bus looks like inside may change with any release; the
feed is the contract.

One account can be allowed to read everything, with the role event_reader. It is meant for a lineage tool or for a program that tells people.

Sources: `docs/adr/0233-the-commit-feed-is-the-integration-contract-and-the-bus-stays-internal.md`, `services/catalog/src/catalog/api/v1/endpoints/commit_events.py`, `docs/COMMIT-EVENTS.md`
-->

---

# What these records do not tell you

![](assets/07-limits.svg)

<!--
Columns: the catalog sees which tables a run read, and not which column became which. An engine knows that, and can report it to a lineage tool of
yours.

Inputs: that they exist and that you may read them is checked. That the job read them, and nothing else, is not.

Links: they say what ever flowed, and not what flows today.

Telling people: Sjöbod sends no mail and has no inbox. An event of the feed names the run's author. A program of yours reads the feed, asks the
catalog whether each person may be told, and tells them. That somebody was given a grant is not in the feed: such changes go on another topic, which
only an estate admin's polls can read, at /management/v1/events. And nobody watches a follower: if yours stops
asking, no alarm rings here.

Sources: `docs/adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`, `docs/COMMIT-EVENTS.md`, `deploy/alerting/rules.yml`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
