---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 12 of 13" -->

# When things break

## What still passes, what is refused, and what is left to do

<!--
For people who run the platform. Assumes deck 5 (a write), deck 10 (the catalog's records) and deck 11 (what is installed).

Unless a note says otherwise, answers and times were captured on 2026-12-29 from the catalog under uvicorn, on a real Postgres 19 and a
real OpenFGA. The object store and the bus were the test suite's stand-ins (moto S3, and a bus with no broker), and so was the secret
store. A small TCP proxy took each dependency away. Each time is one run on one machine: read them as sizes, not as averages.

The drills on a whole installation ran in CI on 2026-12-26. Their results stand in docs/RESILIENCE.md.
-->

---

# Each of these six parts can go away

![](assets/12-map-whole.svg)

<!--
Keep this picture. For the next ten minutes it stays the same, and one part goes dark at a time. Before each slide, ask the room: what
happens to the read, what happens to the write?

The read is a describe of a table, the write an append to it. The way to guess is the two columns. OpenFGA, Postgres and the object store
are asked anew for each such request. What the other three give is held in the catalog's memory, or can wait.

This holds for the estate's own warehouse too. Where it lies is a setting and not a row, but each of its tables has a row in Postgres, and a describe
reads it.

Sources: `docs/RESILIENCE.md`, `docs/runbooks/RUNBOOK-oncall.md`, `services/catalog/src/catalog/main.py`
-->

---

# OpenFGA goes: the answer is 503, never 403

![](assets/12-map-openfga.svg)

<!--
Without OpenFGA the catalog cannot know who may do what. "Allowed" would open the data to everybody for as long as the outage lasts. "Denied"
would tell people that a grant of theirs is gone, and they would start to look for it. So it says 503, code 17: I could not ask.

Neither request reaches the table. Nothing of the append was written.

GET /management/v1/me still answers 200, and leaves out what it could not look up.

In a cluster callers soon see something else. OpenFGA is one of the two parts /readyz requires. The captured pod said unhealthy after 3 seconds
where the port was closed, and after 10 where OpenFGA was silent. Then the kubelet has to see it three times, 10 seconds apart, and the
Gateway stops sending to the pod and answers a 503 of its own. /livez stays 200: a restart would not help.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `packages/lakehouse/src/lakehouse/problems/ns_errors.py`, `packages/lakehouse/src/lakehouse/process/health.py`, `chart/templates/_helpers.tpl`
-->

---

# Postgres goes: again 503 for both

![](assets/12-map-postgres.svg)

<!--
Even a read needs Postgres: a tenant's warehouse and the table's own row are looked up there.

One difference shows in /readyz. It answers 200 with the status degraded, and names the database as unavailable. The pod stays in rotation, because
each door answers for itself and some need no database.

This is the catalog's own database. OpenFGA keeps its tuples in another database on the same server. When the whole server goes, both go, and
the previous slide applies as well.

An append that got this 503 has written nothing. If Postgres goes in the middle, after Lance has committed, the version stands. Its
event is then published once with no row behind it, and if the bus does not take it, the reconciler has to find it (deck 5).

Sources: `packages/lakehouse/src/lakehouse/database.py`, `docs/runbooks/RUNBOOK-oncall.md`, `docs/RESILIENCE.md`
-->

---

# The object store goes: 503 for both

![](assets/12-map-store.svg)

<!--
By now the room should have said it before you do.

A describe looks the table's name up in its warehouse's __manifest, which is a Lance table in the store. So it needs the store as well, even when it
reads nothing of the table itself. The store is the second of the two parts that /readyz requires.

In the CI drill the store is scaled to zero and an insert must be refused, or get no answer, within 60 seconds. That bound is worked out
from the catalog's own time-outs for the longest path: twice Lance's six listings, at 5 seconds each. The captured doors answered in 0.02 seconds where the
port was closed, and in 5 where the store was silent.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`, `services/catalog/src/catalog/core/config.py`
-->

---

# A reader with a credential in hand reads on

![](assets/12-past.svg)

<!--
Row data does not have to pass the catalog. A client that has opened its table holds a short-lived credential for the table's files, and reads them from the store
itself. An outage of OpenFGA, of Postgres or of the catalog does not reach it.

It ends with the credential: vending.ttlSeconds is 900, which is 15 minutes. And it covers what the client has open. Asking for the table's newest version,
or for a new credential, goes to the catalog and gets the 503.

With Postgres stopped, a test holds a stock client to this. With OpenFGA away nobody has measured it: it follows from how a credential is vended (deck 4).

Sources: `services/catalog/tests/test_an_outage_of_the_catalogs_database_is_answered_and_named.py`, `docs/runbooks/RUNBOOK-oncall.md`, `services/catalog/src/catalog/core/vending.py`, `chart/values.yaml`
-->

---

# NATS goes: both pass, and the event waits

![](assets/12-map-bus.svg)

<!--
Now the right-hand column. The announcement of a commit is a row in Postgres before it is a message on the bus. If the bus takes nothing, the row stays, and a relay sends
it when the bus is back. No pod restarts.

The CI drill takes all three nodes of the bus away for 70 seconds. Two commits and a grant are made meanwhile. All three land, and all three are
announced afterwards.

What people do notice: whoever follows the feed hears nothing, and the feed's door answers 503 until the bus is back. When the oldest waiting event has been over
5 minutes old for 5 minutes, CatalogEventsOwedAging fires. It is critical.

Sources: `docs/RESILIENCE.md`, `tests/e2e-py/test_the_estate_is_resilient.py`, `deploy/alerting/rules.yml`
-->

---

# The secret store goes: the held key still signs

![](assets/12-map-secrets-1.svg)

<!--
Each event is signed with a key the catalog has read from the secret store. It keeps that key in memory, so a short outage passes unseen. /readyz says degraded.

It may keep the key only while its login to the store may be used: 13.5 of the login's 15 minutes. The catalog logs in again at half time,
so 6 to 13.5 minutes are left when the store goes away.

A catalog that starts while the store is away cannot log in. It tries for about two minutes, and then the start fails.

Sources: `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `packages/lakehouse/src/lakehouse/governed/secrets.py`, `chart/values.yaml`
-->

---

# The key runs out: an append is stopped unwritten

![](assets/12-map-secrets-2.svg)

<!--
A follower refuses an unsigned event. So the catalog refuses the write before the commit, and not after it, when it would have a version it could
tell nobody about:

"The catalog cannot sign the announcement this write would make; retry once its signing key is back." It is 503 with Retry-After: 15, since a missing key is
looked for every 15 seconds.

Reads are not refused by the catalog, and the capture shows them passing. But a pod without a key is not ready. About half a minute later the
Gateway stops sending to it, and then reads get 503 as well. The words under the upper arrow mean that.

The key goes at the first re-read after the login has run out, up to 5 minutes later. The CI drill shortens the login to 2 minutes and walks through all of it.

Sources: `services/catalog/src/catalog/api/signing_gate.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `docs/RESILIENCE.md`
-->

---

# The issuer goes: held keys still check tokens

![](assets/12-map-issuer.svg)

<!--
A token is checked with the issuer's public keys, and the catalog holds those. It reads them again every 5 minutes, and a failed read leaves the old ones in
use. So whoever has a token goes on working until it expires. Nobody can get a new one, but that is between them and the issuer.

/readyz does not mention the issuer at all. A catalog that starts while the issuer is away reports ready, and answers 503 to each token until it
has fetched the keys. Its log says oidc_issuer_unusable.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `docs/RESILIENCE.md`
-->

---

# A key never seen gets 503, and then 401

![](assets/12-new-key.svg)

<!--
This is the one place where "I could not ask" ends up looking like "no".

The issuer has changed its signing key and then goes away. A token signed with the new key arrives. The catalog does not know the key, asks the issuer, gets no answer, and
says 503. That is right.

For the next 30 seconds it does not ask again. Otherwise anybody could make it hammer the issuer with invented key names. In that time it judges with the keys it has, and
by those the token is invalid: 401.

So during an outage of the issuer, a 401 is no proof that a token is bad. In the capture the second and third tries came at once, and got
401. The 503 at the right is what the code does after 30 seconds; the capture did not wait for it.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`
-->

---

# Three stop an append at once, three give you time

![](assets/12-how-long.svg)

<!--
The whole first part in one picture: how long it takes until an append is refused.

The lengths are not to scale. The secret store's are worked out from the defaults: a login lives 15 minutes (tokenTtl), is used for nine tenths of that, 13.5, and
is renewed at one half, 7.5. The key goes when it is next read after the login has run out, and it is read every 5 minutes.
- Shortest: the store goes just before a renewal, and the key is read just after the end. 13.5 - 7.5 = 6 minutes.
- Longest: the store goes just after a login, and the key was read just before the end. 13.5 + 5 = 18.5 minutes.

With the issuer, the caller's token sets the end, since nobody can get a new one: 2 hours in the development Dex. A pod that restarts meanwhile has no
keys, and answers 503 to every token.

The bottom bar has an end of its own. Events wait in Postgres, so they wait as long as Postgres has room.

Sources: `packages/lakehouse/src/lakehouse/governed/secrets.py`, `packages/lakehouse/src/lakehouse/governed/signing_key.py`, `packages/lakehouse/src/lakehouse/governed/oidc.py`, `docs/RESILIENCE.md`
-->

---

# A silent part costs more than a closed one

![](assets/12-silence.svg)

<!--
The seconds until an append got its 503. Grey: the port is closed, and the operating system says so at once. Lit: something accepts the connection
and never answers. A process that hangs looks like that.

OpenFGA takes 19 seconds because the catalog tries three times, 5 seconds each, with waits between them. With a closed port it was 2.3 seconds, all of it
the waits. They are partly random, and another run took 1.4.

The store and Postgres have 5 seconds for one try. For the store that is the limit for a whole request that describes or lists; one that moves rows has 120 seconds.

The time of Postgres is that of a request which had to open a connection. The next slide shows the other kind.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `services/catalog/src/catalog/core/config.py`, `packages/lakehouse/src/lakehouse/database.py`
-->

---

# A silent Postgres: only the request's deadline ends the wait

![](assets/12-pooled.svg)

<!--
Postgres hangs: it takes the bytes and never answers. A request takes a connection that the pool already holds.

Two limits look as if they would help. statement_timeout is 30 seconds, but the server is the one that counts it, and the server is what hangs. tcp_user_timeout is
60 seconds, but the server's kernel still acknowledges each packet, so for TCP all is well. The pool's own check before use is itself a question
to the silent server.

What is left is the request's own deadline, 300 seconds by default. Captured twice: at the default, no answer after 200 seconds, when our client gave up. With the
deadline set to 75 seconds, 503 after 75.0.

The work behind the 503 still waits, and holds its connection until the server is back. A pool has 6 of them, 5 in a rows pod. Once all are held, the next
request gets none, and has its 503 after 5 seconds.

If the whole machine disappears, the 60 seconds do count.

Sources: `packages/lakehouse/src/lakehouse/database.py`, `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `chart/values.yaml`
-->

---

# Five outages in a row open the circuit

![](assets/12-switch-1.svg)

<!--
Nobody wants each of a hundred requests to wait 19 seconds for a silent OpenFGA. So each process counts.

One failed try may be a dropped connection. That is why a call is tried three times, and only a call that failed all three counts as one outage. An answer that
says no, a 4xx, is an answer: it sets the count back to zero. A 429 is not.

Five outages in a row, from any requests of this process, open the circuit. Some calls have a deadline of their own and make only one try. In the capture, a describe, an append and a list made three outages,
and one GET /management/v1/me made the rest, because it asks OpenFGA several things at once.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`
-->

---

# For 15 seconds, the catalog answers 503 without asking

![](assets/12-switch-2.svg)

<!--
Now the answer comes at once: 0.04 seconds, still 503, still the same words. The catalog has not asked.

This protects both sides. Callers do not wait, and an OpenFGA that is trying to come up is not met by everybody's retries.

After 15 seconds calls go through again. All of them do, and not one chosen as a probe. The first to end decides: an answer closes the circuit, an outage
opens it for another 15 seconds. So does a call that was already under way and fails while the circuit is open.

Only requests are held back. The check behind /readyz goes on asking OpenFGA every 5 seconds, and it does not pass the circuit.

Each pod has its own circuit. To share one they would need something to share it through, and that can go away too.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`
-->

---

# OpenFGA was back before anybody was let in

![](assets/12-circuit-time.svg)

<!--
The price of the circuit, as captured. OpenFGA stopped at 0 and was back after 17.3 seconds. The circuit had opened at 4.9, so its 15 seconds ran until 19.9. A client
that asked again every 0.2 seconds got its first 200 at 20.1.

At worst the last failure comes just before OpenFGA returns, and everybody waits the full 15 seconds for nothing. On the other side stands 19 seconds for every single request, for as long as the outage lasts.

If you watch this in the log: openfga_check_unavailable for each call that failed, then openfga_circuit_open for each that was not sent.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`
-->

---

# The ninth append is turned away, and reads go on

![](assets/12-seats.svg)

<!--
The rows of an append lie in the pod's memory. So a rows pod takes 8 bulk writes at a time, or 512 MiB of rows, whichever is full first: two appends of the largest size, 256 MiB, fill it. The
next gets 429, code 21, with Retry-After: 1.

There is no queue, because a queue would hold the bodies it is meant to keep out.

Reads go on because the limit stays below the number of request threads, 24. The settings refuse to start a catalog where writers could take them all.

The way around the limit is to write the files with a vended credential and send only the commit (deck 4).

Sources: `services/catalog/src/catalog/api/load_shed.py`, `services/catalog/src/catalog/core/config.py`, `chart/values.yaml`, `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`
-->

---

# At 300 seconds the caller is answered, the work goes on

![](assets/12-deadline.svg)

<!--
The deadline is there for all that nobody thought of, such as the hanging Postgres.

The obvious thing would be to cancel the work. The catalog does not, because a thread in the middle of a commit cannot be cancelled, and a door cleans up after itself in code
that a cancellation would skip. So the caller gets an answer, and the work runs to its end and releases its locks.

One thing is taken from it. If it had not begun to commit its change to Postgres, it may not begin now. If it had begun, the answer is 500 and not 503: it may have applied.
Small bookkeeping around the change, such as giving back an idempotency key, may still commit.

The deadline is for the beginning of an answer. One that has begun to stream runs on without it.

The 503 says in words what to do: "the request did not finish within 300 s and runs on; its outcome is unknown, so read what it changes before retrying it".

Sources: `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `packages/lakehouse/src/lakehouse/process/request_commits.py`
-->

---

# Behind this 503, a version had landed

![](assets/12-hidden.svg)

<!--
The rule on the slide before is about Postgres. A Lance commit and a write to OpenFGA are not covered by it, and both can land before or after the answer.

Captured: another session held a lock on sjobod.provenance, and the deadline was set to 3 seconds. The append landed as version 2, then waited for the lock. The caller got 503. count_rows
said 3, so the row was there. The provenance was refused with LateCommitRefusedError, and so was the row that would have held the event.

In such a case the catalog still publishes the event once, with no row behind it. If the bus does not take it, the reconciler has to find the version (deck 5). The deadline's log line says commit_begun=False, which speaks of Postgres only.

For the client this is the same as no answer at all: look, or send the same Idempotency-Key again.

Sources: `packages/lakehouse/src/lakehouse/process/request_commits.py`, `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `services/catalog/src/catalog/services/owed_publisher.py`
-->

---

# Now kill the catalog with four appends under way

![](assets/12-killed.svg)

<!--
SIGKILL: no time to finish anything, no time to say anything. Four clients append to one table, one row each, as fast as they are answered. The catalog is killed while all four wait, started again, and
killed again, three times in all.

Each time, the four are left without an answer. Ask the room what is in the table now.

This run used the catalog's insert door and one process. The CI drill does the same on a whole installation: it kills uvicorn in every catalog pod at once, while four stock clients commit what they
have written themselves. It repeats the kill, three times at most, until one of them has lost an answer, and fails if none has: it would have tested the easy case only.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `docs/RESILIENCE.md`
-->

---

# Every answered append is there, and two of the others

![](assets/12-counted.svg)

<!--
The count: 47 rows. One was there from the start, 44 were answered with 200, and 2 more came from the 13 that got no answer. No row was there twice.

Two further runs had 46 answered and 12 unanswered, and 44 and 13. There, none of the unanswered had landed. So it happens, but not each time.

This is all that can be promised. An answered append is in the table. An unanswered one is there whole, or not at all. Which of the two, the client has to find out: by looking, or by sending the same Idempotency-Key again
(deck 5).

The CI drill compares more than the rows. Every version must be one that somebody was told about or whose answer was lost, no run may have committed twice, and the provenance must name each answered commit once. One without an answer may lack it. All six drills end
with that comparison.

Sources: `tests/e2e-py/test_the_estate_is_resilient.py`, `docs/RESILIENCE.md`
-->

---

# A pod told to stop finishes what it has

![](assets/12-drain.svg)

<!--
The gentle end, as at each release. The append was uploading when SIGTERM came. It got its 200 at 4.9 seconds, and the process ended at 5.2.

/readyz turned within 0.05 seconds, because the flag is set in the signal handler itself. uvicorn runs an app's own shutdown code only after the last request, and a flag set there would say ready
through the whole drain.

In a cluster there is a pause before this. The pod sleeps for 5 seconds first, so that the Gateway has stopped sending before the port closes. Then requests have the 300 seconds of their deadline, and
10 are kept for tidying up. That makes terminationGracePeriodSeconds 315, and the chart works it out from the deadline.

Sources: `packages/lakehouse/src/lakehouse/process/draining.py`, `chart/templates/_helpers.tpl`, `chart/values.yaml`
-->

---

# The alert comes while everything still works

![](assets/12-night.svg)

<!--
A worked example from the runbook, and not an incident that happened. The times are the chart's defaults.

The catalog logs in to Postgres with a login that lives for 60 minutes and is replaced every 15. One night the replacement fails: say the secret store's database engine
issues none, while the store itself answers. Nobody is refused, because the old login is still good.

Had the whole secret store gone, appends would have stopped after 6 to 18.5 minutes, before this alert (slide 12).

The rule fires when the login is older than two refreshes, for 5 minutes: 35 minutes. That leaves 25. At 60 minutes Postgres refuses new connections, the doors answer 503, and /readyz says degraded. With the next
good login they recover without a restart.

A rule that waited for the first 503 would be simpler, and would page someone when it is too late.

The rules are in one file, 73 of them, 17 critical. rules_test.yml feeds them made-up series, and says when each must fire.

Sources: `deploy/alerting/rules.yml`, `deploy/alerting/rules_test.yml`, `docs/runbooks/RUNBOOK-oncall.md`, `chart/values.yaml`
-->

---

# The runbook first asks why the renewal failed

![](assets/12-chain.svg)

<!--
From the cause to a person: the External Secrets Operator brings no new login, the old one ages, the rule sees its age, and somebody's phone rings. The alert's text links to its section of the runbook.

The first step is this command. It says whether the External Secrets Operator renewed the login, and if not, why: the store unreachable, its role or policy refused, or its database engine not issuing.

Then there are two ways. It did not renew: mend the cause, and do not wait for the timer. Annotate the ExternalSecret with force-sync=$(date +%s). It did renew, and the pod still reports the old login: the kubelet has stopped updating that pod's files, and
only then does a new pod help.

The evaluator here is vmalert, which the development fixture runs. In production it is the platform's own.

Sources: `docs/runbooks/RUNBOOK-oncall.md`, `deploy/alerting/rules.yml`, `deploy/fixtures/observability/chart/values.yaml`
-->

---

# From one point in time, each row has its file

![](assets/12-restore-1.svg)

<!--
Both stores are gone, and there are backups. What has to match? A commit is a file in the object store, and who made it is a row in Postgres.

A read-only window makes them match. Set readOnlyWindow: true in git. Writes answer 503, and timers and maintenance hold. When the last pod from before the window is gone, wait 900 seconds, until
the last credential it can have given out has expired. From
then on nothing changes, and copies made an hour apart are of the same moment.

A restore goes in this order, inside a window too: Postgres (OpenFGA's database, then the catalog's), every bucket, compared by key, size and SHA-256, a new login for each consumer, the store's event configuration, and then the window closes.

make backup-restore proves this in CI: it builds an estate, copies it, replaces both stores with empty ones, restores, and compares.

Sources: `docs/runbooks/RUNBOOK-restore.md`
-->

---

# An older store: rows name files that are gone

![](assets/12-restore-2.svg)

<!--
The bucket's copy is from before the database's. Two commits are on record, and their files are nowhere. Provenance names versions that nobody can open, and a table made in between has a row and no data.

No reconciler can help, because the bytes do not exist. The runbook says to refuse such a pair and to look for a better one.

Sources: `docs/runbooks/RUNBOOK-restore.md`
-->

---

# A newer store: two versions nobody will announce

![](assets/12-restore-3.svg)

<!--
The other way around looks harmless. The table opens, and the two newest versions are there.

But the reconciler announces a version only for the author that the catalog has recorded, and these two rows are gone. It counts them as unauthored, which raises
CatalogCommitsUnauthored, and that is all it can do. Their provenance door answers 404 for good. An erasure does not find what was derived from them, and
no alarm says so.

It would be easy to take the author from the version itself, where sjobod.author stands. But whoever can write a file can write that (deck 5).

So the order of the two copies does not matter. Their moment does.

Sources: `docs/runbooks/RUNBOOK-restore.md`, `services/catalog/src/catalog/services/commit_rows.py`
-->

---

# What nobody has tried, or promised

![](assets/12-limits.svg)

<!--
Four limits, for the people who will run it:

1. The six drills take away the store, OpenFGA, the bus, the issuer and the secret store, and kill the catalog. None takes Postgres away. What is said here of Postgres comes from one catalog process on one machine, and from the runbook.
2. A point-in-time restore of Postgres and a snapshot of the store are written down, and were never drilled. The dumps were.
3. There is no target for how long a restore takes or how much may be lost. Measure both on your own platform.
4. Sjöbod ships its alert rules as a file. Evaluating them, and waking somebody, is the platform's part.

And one more, from the middle of the deck: a Postgres that hangs can hold a request for the full 300 seconds.

Sources: `docs/RESILIENCE.md`, `docs/runbooks/RUNBOOK-restore.md`, `deploy/alerting/rules.yml`, `tests/e2e-py/test_the_estate_is_resilient.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
