# Commits and their announcement

How a catalog door commits, who is recorded as the author, and how each commit and change reaches the bus once. A
stock client's commit is judged in `version-create.md`.

## Every version names its author, and every door commits stamped

Every version names its author, and every door commits stamped. Each catalog door stamps `sjobod.author` (the verified
caller) and `sjobod.operation` (the lineage operation it announces) on its commit, on main and on every branch,
through `tables.commits.commit_stamped`: the door's transaction is planned on the ref's latest version, committed
detached with the stamp and finalized as exactly the next version by the backend's put-if-not-exists, and a writer
that lost that version plans again.

An attempt that cannot land (its finalize lost, or a judge refused it) first deletes its own transaction file, the
files it wrote and their committed-files record, for an operation that writes its own (a `Restore` keeps the files it
names), so nothing waits for Lance's 7-day rule.

## The commit turn

A commit that lost its race takes its ref's commit turn for its remaining attempts (ADR 0186,
`catalog.services.commit_turns`, a row of `sjobod.commit_turns` per table uuid and ref, revision 0040, ADR 0230 §4),
and a stock writer that lost its race, its staged version found taken by `version/create` (409 code 14) or its
finalize lost, is handed the ref's next turn under its verified caller and its transaction's uuid, which pylance keeps
when it stages again, unless it staged a Merge, which Lance never retries (`transaction.md` § Merge Compatibility); a
handed turn that lapses unused simply lapses. Every other writer of the ref waits while a door's commit holds the turn
(`HOLD`, 30 s, Lance's own commit-retry budget, which pylance's backoff needs on the estate: 6.2-11.7 s between
attempts, measured), and a turn handed to a stock writer holds the catalog's own writers, not that writer's peers.

`/insert` and `version/create` wait in the event loop (`DoorTable.wait_for_turn_in_loop`), holding no request thread;
a wait only a thread can make takes one of 4 seats per process (`catalog.core.config.COMMIT_TURN_THREAD_WAITERS`; with
`catalog.maxConcurrentWrites` it stays below the request pool's 24 threads), past which its commit is refused 409 code
14 (`TurnWaitRefusedError`) when the row it reads once shows the turn held.

The database picks the holder: a take is one upsert that overwrites only a turn lapsed on the database's clock, so two
replicas' takes never both win, and a turn never released lapses after `HOLD` with no sweep. A ref's waiters in one
process share one watch of its row (`commit_turns._Watch`, on the pool's loop): it reads the row in a short read-only
transaction, sleeps 20 ms doubling to 250 ms and never past the turn's end, holds no pooled connection while it
sleeps, and is woken by the process's own takes and releases (read per waiter, 53 waiters pegged the catalog's CPU on
the estate); only waiting takes that view, and who holds a turn is read from the database (`TableTurns.wait_in_loop`'s
answer once its wait ends, for a handed turn's release, a take's own `RETURNING`). Without the turn a writer
committing in a tight loop won every version: measured, a `cast(NULL)` add lost all ten plans and a stock writer
landed 0 appends beside 639.

## How a door plans its commit

The capturing namespace answers no version after the one planned on, so Lance stages the next one rather than spending
its own retries on a version committed since. Most pylance operations take no transaction properties (14.0.3:
`update`, `delete`, `add_columns`, `alter_columns`, `drop_columns`, both metadata updates, `drop_index`,
`MergeInsertBuilder.execute`), so for those the plan is Lance's own call made on a handle opened through an in-process
namespace under managed versioning (`tables.commits.captured`), which keeps the staged manifest instead of finalizing
it; the transaction read off it leaves the rows, schema, indices and version Lance's own call leaves (measured).

Building a schema op's transaction by hand is not possible: `LanceSchema.from_pyarrow` renumbers field ids, and a
`Project` built from it read one column's data as another's. A keyed insert and a merge plan `execute_uncommitted`
instead, since `LanceDataset.commit` of one rebases past a racing writer without its key check (a duplicate key
landed). A restore is planned as Lance's `Restore`, and `drop_index` keeps the `dir` backend's own refusals (a system
index 406, a missing one 404).

An append with no idempotency key and no primary key to check is committed by Lance, which rebases it over other appends
(`tables.writes._append`). The door writes the data files, opens the branch's latest version once, and answers 409 code 14
with nothing committed when a column the rows were fitted to is gone or has another name, type or nullability. It commits on
the handle the rows were planned on, so Lance judges every version since, and a reclaim of the planned version does not fail
the append. A drop and an
add that reuses the field id, both landing between that look and Lance's put, still put the rows' values in the new column
(pylance 15.0.0).

## The recorded author of a commit

Every commit of an operation the doors announce records the caller it was authorized for (ADR 0187), as a row of
`sjobod.commit_authors` keyed by the table's uuid, the transaction's uuid and the version
(`catalog.services.commit_rows`, revisions 0037, 0044 and 0052; the key is the create-if-absent). The row keeps the person
the request was made for (`originator`) and the permit that proves it (`permit`, null for a claim), so an announcement made again names them too, and the ref's key (`ref_key`:
the branch and its incarnation, `""` for main), so a version put past every door under another commit's transaction
uuid (pylance 13.0.0 commits any uuid it is given, measured) matches no record; a record written before its finalize
also names the SHA-256 of the manifest the catalog judged, which the backend lands unchanged (measured), and the
reconciler signs only when that manifest is the one committed there, so a writer past every door that lands an
in-flight commit's version first under its uuid matches nothing.

A commit keeps one when the door stamps it with its author (`sjobod.author`). Written once (one held for another
caller or ref refuses `version/create` 400 code 13, as does a staged commit naming no transaction or a non-canonical
uuid; a row is written only while its table's row stands, else 409 code 14) and ended with the table by its row's
cascade: `commit_stamped` and `version/create` (every stock commit, one naming itself as `sjobod.author` included)
before the finalize, an attempt whose finalize did not land deleting its record (at `version/create` only the request
that created it, and only when the version it was staged for does not hold the manifest it judged, which a finalize
whose answer was lost landed); the create door's write of a new table before the put of version 1, from the manifest
Lance staged (`tables.creation._FirstVersionRecord`), keeping the record when the put's outcome is unknown and
deleting it when the version is not this create's; an unkeyed append, which Lance commits itself, just after it
lands, under the transaction `committed_files.record_landed` read
(`commit_authors.record_landed`), a failure logged `commit_author_unrecorded` at ERROR and counted on
`catalog.commit_authors.unrecorded`.

## A write's lineage event names the commit it made

A write's lineage event names the commit that write made, never a reopen. `lineage_deps.emit_committed_write` takes
`readback` and `branch` with no default: a new write door passes the `CommitReadback` its write answered, which
`tables.commits.commit_stamped` builds from the version it staged (`Landed.readback`) and which asks the store for
nothing. `tables.versions.read_version_and_schema` opens a pinned version, for a commit whose transaction the catalog
did not stage (`version/create`, `commit_reconcile`) and for the table an ExistOk create kept.

A branch write also carries `lance.branchIdentifier`, the last uuid of pylance's `branch_identifier` chain, because a
recreated branch restarts its numbering. Pinned by `tests/integration/test_a_write_event_names_the_commit_it_made.py`,
which drives every branch door.

## The table a commit names

A derived table inherits its upstream's `lineage.dataset_id` unless the stamp drops it. No maintenance reader names a
dataset by it, and `lineage.dataset_id` is schema METADATA, which survives `set_column` / `append_column` /
`drop_columns` — so a table derived from another declares its upstream's id unless something re-declares it. The
catalog re-declares it on every table it writes (`catalog.core.provenance_stamp.declare_dataset_id`, which DROPS an
inherited id when none is given).

When you check a declared-id chain, ask not "is an id stamped" but "whose uuid, on the table that derived it": the
catalog stamps the uuid its row holds, never the name (`tables.creation._named_by_its_uuid`, ADR 0173 §10).

## The commit is the outbox

The commit is the outbox. A write's announcement is a row of `sjobod.events_owed` (ADR 0230 §7):
`catalog.services.owed_lineage.BusEmitter` signs it and owes it in a transaction of its own right after the Lance
commit, which no transaction can share, then publishes the row and marks it sent (`owed_publisher.OwedPublisher.owe`,
the process's one publisher, which the control emitter shares); a row the database will not write (an outage, a
request past its deadline) leaves the event published once with no row, counted under `reason="no_row"` (alert
`CatalogEventsSentWithoutRow`), and one the catalog sends unsigned while it signs (no author) is published once and
owed nowhere (`OwedPublisher.direct`).

Every caller of `lineage_deps.emit_committed_write` and the reconciler's re-announcement run it after their commit,
holding no transaction. A versioned announcement's OpenLineage run id is a UUIDv8 of HMAC-SHA256 under `commit-id-key`
(a secret only the catalog reads; a stack with no store derives under the empty key) over the table's uuid, the ref,
its incarnation and the version (`catalog.core.commit_ids`), and its `eventTime` is the commit's own time, so every
announcement of one commit is one run, under one envelope id, on the commit feed.

## The events the catalog owes the bus

Rows of `sjobod.events_owed` in the catalog's database (`lakehouse.events.owed_rows.EventOwedRow`, revision 0007; the
one seam `catalog.services.events_owed`), one a control event, a lineage marker or a write's announcement (owed right
after its Lance commit, `catalog.services.owed_lineage`), its `body` the signed envelope as published (text: a
signature covers bytes). A door whose change is a row owes the event in that change's transaction
(`catalog.services.owed_control`: `control.owe(session, event)`, then `control.send(owed)` once committed); every
other door files it before its change (`Announcer.announcing`), so no door owes an event after its change, and neither
does the erasure release's timer tick, which files the events of the refs it moves once it recorded its plan.

## The relay and the refused events

The door publishes it once and marks it sent; the relay (`catalog.api.events_relay`, timer `catalog-events-relay`,
`catalog.eventsRelay`) reads `owed` rows by state in `seq` order past a grace, publishes each under its `event_id`,
marks it sent, refuses with its reason one the bus can never take or that does not verify as the catalog's own, and
prunes sent rows after `sentRetentionDays`. An event owed with its change that cannot be signed
(`ControlEventUnsignedError`, 503 code 17) or that its model refuses fails that change's transaction. One event id is
one row, and a door or the relay publishes only the row's own body (`owed_publisher.publish_owed`; a door's lineage
rows through `owed_publisher.OwedPublisher`, `app.state.owed_publisher`); the relay verifies a lineage row as the
catalog's own signed event as it does a control row; a publish the stream refuses because it holds another event under
the id (`MessageIdTakenError`) refuses that row and the pass goes on. The refused doors are
`GET /management/v1/events-owed/refused`, `POST /management/v1/events-owed/{event_id}/retry` and
`DELETE /management/v1/events-owed/{event_id}` (`can_read_parked_events`, `can_replay_parked_events` on the estate
root).

## Signals and settling of owed events

Signals: `catalog.events_owed.owed`, `.oldest_age`, `.refused`, `.oldest_intended_age`; alerts
`CatalogEventsOwedAging`, `CatalogEventsRefused`, `CatalogEventsIntendedPastLease`,
`CatalogEventsFilingDeletedUnread`. The relay's period is positive (`LANCE_EVENTS_RELAY_PERIOD_SECONDS`, 0 refused at
start). A door settles the filings past their lease on its object before it files; on an id a row still `intended`
holds, its write takes the row over (its filing, a lease of its own); its exit deletes only rows of its own filing
whose send it never tried. A marker the catalog would send unsigned while it signs is sent directly and never filed
(`UnsignedMarkerError`).

The relay logs `events_relay_tick` only for a tick that acted. Only the catalog's role holds a grant on the table |

## Announcements filed before their change

The catalog refuses an announced write while it holds no commit id key (`api/signing_gate.py`). A table's lifecycle
markers (declare, register, rename (one `RENAME` dataset change naming the old id as `previousIdentifier`, ADR 0191),
drop, deregister, undrop), a table's create (judged by `NameResolves` with the create's attempt,
`sjobod.create_attempt` on the table's first version), a tag's and a branch's events (judged by `RefAt`, the ref read
fresh from the table's Lance refs at its location: a create by its creation time, a tag's move by its update time, a
delete by the incarnation it removed), the tags an erasure's verification drops, the refs an erasure release's tick
deletes and recreates (door `release_erasure_pins`) and a deregister of a table no uuid identifies are filed before
their change, with the control event each door sends, a refusal before the change withdrawing the filing
(`Filing.changing`), a filing recorded and judged with the control lane off too (only its publish skipped), as
`intended` rows of `sjobod.events_owed` written in one committed transaction before the change
(`Announcer.announcing`, `events_owed.intend`; the row's `evidence` an `announcement_intents.Filed`: door, target,
identity, the judge's evidence and the store's clock at the filing), each marked owed and published by the door after
its change (`Filing.send`), or in the change's own transaction where that change is a row (`Filing.owe`: offboarding,
role end, project create and delete, warehouse delete, which marks its end owed with the counts it actually had).

A door that fails after its change has them judged and sent by the relay of events owed (`catalog.api.events_relay`,
`Announcer.settle_left`) once the lease has passed, under the run id and event id the door built, and a filing whose
change did not land deleted (ADR 0205, ADR 0230 §7); the namespace and warehouse cascades file theirs the same way; a
door that files on an object reads what stands intended there first, reuses an earlier filing's id for the same
change, and judges a filing past its lease before its change. Pinned by
`tests/integration/test_a_commit_whose_announcement_was_lost_is_announced_once.py`.

## How a filing is judged landed

A destroying drop, a deregister and each table of a cascade are judged landed by `Unregistered`, never by the name
alone: the table's row is gone or is the residue of a final drop (`Announcer._unregistered`), so a table renamed
since, or kept by a recoverable drop, is no retire; while the row owes a step other than a drop, a door is at work on
it and the filing stays untold until the step settles, and a drop whose detach is still owed is told once the catalog
completes it; a recoverable drop is judged landed by its mark on the row (`TrashedUnder`); a filing whose evidence
carries an unknown field is never judged: the relay deletes it unread once past its lease
(`event_owed_filing_unreadable`, `catalog.events_owed.filings_unreadable`); one whose judgement raises or a drop at
work leaves is counted (`catalog.events_owed.filings_left`) and measured (`catalog.events_owed.oldest_intended_age`,
alert `CatalogEventsIntendedPastLease`), and the next pass resumes past it; an outage ends the pass
(`events_relay_judging_stopped`), since to go on would tell a later event of the same object first; a grant's filing whose tuple
OpenFGA refuses to read (`fga_resilience.is_refusal`) did not land, since no such tuple can have been held; the trash
release's wait for a standing filing (409 code 19) notes nothing on the record.

Pinned by `services/catalog/tests/test_a_door_that_stopped_after_its_change_is_announced_by_the_relay.py`.

## The commit reconcile

The `catalog-commit-reconcile` timer's tick (`catalog.api.commit_reconcile`) lists the filings doors made before their
commits (rows of `sjobod.commit_pending`, one a request, removed once older than a door's lease and the grace on the
database's clock; a door that cannot file one makes no commit), reads the row holding the location each entry names,
while it holds the entry's uuid (`table_rows.at_path`; the `catalog-commit-walk` timer takes every table's row
instead, `table_rows.every_table`, which is what counts a version committed past every door), reads each ref's
versions after its mark (`sjobod.commit_marks`, raised only, and dropped where it stands above the ref's head, so the
ref is read again within the horizon; a register writes its marks at each ref's head in its row's transaction) older
than `LANCE_COMMIT_RECONCILE_GRACE_SECONDS`, looks each up among the table's rows of `sjobod.provenance` recorded
inside the horizon (one query a table, `provenance.recorded_since`, through `Database.read_blocking` from the pass's
thread; keyed by the table's uuid, ref, incarnation and version, so a renamed table is not announced again), and
announces every one the catalog holds no provenance of from the version log alone, through the same emitter, so its
event id is the one the commit's own row holds, and it announces by that row's state (`OwedPublisher.reannounce`, a
path no door takes, recording the provenance in the same transaction):

- no row, written owed and published, counted once the bus took it and left to the relay where it did not;
- a row owed, left to the relay and not counted;
- a row sent, its stored body published again and counted and audited once the bus took it;
- a row refused, nothing published and counted on `catalog.commit_reconcile.refused`.

A commit whose row the catalog wrote has its provenance beside it, so a sent or refused row is announced already; an
event published with no row (`OwedPublisher.direct` keeps its provenance, a database outage after the commit does not)
is announced again, the stream then holding it twice under one id. The pass reads no Lance table but the ones it
judges.

## For whom a lost announcement is signed

The reconcile's announcement is signed for the author the catalog recorded authorizing the commit, never for the
`sjobod.author` a version carries, which any writer that can put a final manifest can stamp, so a reader verifies it
on the catalog's signature as it verifies the original; each find counts `catalog.commit_reconcile.reannounced`, and a
version of an announced operation the catalog recorded no author for at that version, or whose transaction cannot be
read (`commit_reconcile_unidentified`), counts `catalog.commit_reconcile.unauthored` (both page,
`deploy/alerting/rules.yml`).

A mark moves only past versions confirmed announced, unannounced by design (a `Clone`, a pure disarm of commit-path
cleanup), confirmed by its recorded author (a config-only commit needs a recorded author, ADR 0204) or unauthored, and
in the transaction that deletes each confirmed version's author row: a database that refuses it moves no mark.

## A registered table's first mark

A registered table's first mark is its register's: the register door mints the table's uuid, reads each ref's head
(`commit_reconcile.registered_heads`, answered by `store_refusal` as its two other guards are, the read of the row
holding a clone's source and the filing of the clone's ending: 503 code 17 where the store or the catalog's database
did not answer, 500 code 18 for any other failure; a dataset pylance refuses over its feature flags is left to the
judge, which refuses it, 400 for flag 256; any other is refused 406 code 0 before the row, at the clone read) and
writes the marks there in the transaction of the table's row holding the location (`registering.claim_the_location`,
owing `register`, through `table_claims.claim`'s `then`), before its native register, which is what makes a table one
the tick reads.

The door then admits the dataset, files its announcements and records the admission on the row
(`registering.record_the_admission`, `{"admitted": true}` beside the `reads` in `owed_detail`); the catalog's timer completes a stopped
register only once its row records it admitted and its name resolves to the location, and otherwise detaches it,
releases a clone's tags, revokes its grants and ends the row, keeping the base record as a deregister does
(`catalog.api.name_steps`), so a dataset nobody admitted is never governed, and takes no commit. Nor does a table that moves to another namespace
(`table-rows.md`).
While a table's row owes a `create`,
`register` or `rename`, the relay leaves the filings that judge its name (`announcing._resolves`): the timer decides
first.

A rename whose two names other tables took since stays owed (`name_step_rename_without_a_name`, alert
`CatalogNameStepUnsettled`). The versions a register attaches were committed past every door, so none is announced or
counted, whatever `sjobod.author` it carries; its `register_table` marker is their announcement. A refused or undone
register ends the records under that uuid.

## The commit feed

What the lineage lane carries is served back to a follower by the commit feed, `GET /management/v1/commit-events`
(`catalog/api/v1/endpoints/commit_events.py`, ADR 0231): a page is one batched read of the `LINEAGE` stream by
sequence (`Bus.read`: the end from the leader, the messages by `$JS.API.DIRECT.GET`), judged in one worker thread: the
`table` and `namespace` filters first, then each event verified under the signature doors' rule (each verdict kept
once a replica, `catalog.api.commit_feed_verdicts`) and served to a caller holding `can_get_metadata` on every table
it names, or to the event-feed account (`can_read_event_feed` on the estate root), which alone is served an event
naming no table or a dataset no table uuid identifies, a bus that does not answer, or none named, is 503 code 17 (the
first counted on `catalog.commit_feed.unreadable`, alert `CatalogCommitFeedUnreadable`), and a page past the replica's
seats (`catalog.commitFeed.maxConcurrentPages`, `catalog.api.load_shed.Seats`) is 429 with `Retry-After`, counted on
`catalog.commit_feed.shed`.
