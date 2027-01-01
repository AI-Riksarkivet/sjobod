---
name: sjobod-notifications
description: What a feature must emit so a person can be told of its outcome: the producer's side of the targeting contract the lakehouse's events publish for any notifier (docs/COMMIT-EVENTS.md § Telling people). Use when adding a feature whose outcome a person should hear about; when someone "should have been told" and was not; when adding a `ControlAction`; when emitting an OpenLineage run event from any service; or when wiring a new producer into `lineage.events.v1` / `catalog.control.v1`.
---

# Sjöbod notifications: what a producer must emit so a person can be told

**The lakehouse emits; a notifier delivers** (ADR 0193). The lakehouse runs no notifier, and this repository hosts none:
the console's bell is a browser-side log of the reader's own writes, never a feed of what the lakehouse did. The
lakehouse publishes its events, the fields in them that name whom each is about, and the verbs a notifier asks before it
tells anyone (`can_be_notified` through the catalog's decision door, the whole commit feed at the catalog's `GET
/management/v1/commit-events` for an `event_reader`). That contract lives in `docs/COMMIT-EVENTS.md` § Telling people,
and a client reads it from there, importing nothing of the lakehouse's; inside the lakehouse its producers and doors
share one definition of it (`lakehouse.events.control_events`, `lakehouse.events.lineage_events`,
`lakehouse.governed.subjects`, `lakehouse.events.signature_settings`).

**A notification names a PERSON and a REASON; a feed names an estate.** A notifier's whole job is to discard everything
except events that name a person under one of six reasons. So **a state change that names nobody is not
under-delivered, it is UNDELIVERABLE**: no subscriber can repair it. Coverage is decided at the **producer**, here.

## The decision procedure

Run top to bottom. First match is your source. No match means the feature has **no audience** and needs a producer
change before anyone can be told: say that in the design rather than emitting something adjacent.

| | Question | Source | What you emit |
| --- | --- | --- | --- |
| **Q1** | Does a named person cause it, ending in a terminal run over a governed object? | `AUTHOR` | terminal lineage event + verified `sjobod_author.sub` + ≥1 output |
| **Q2** | Does a **service** run it, on a named person's behalf? | `ORIGINATOR` | the same event carrying `sjobod_lance.originator` = that person's sub |
| **Q3** | Should people *other than the actor* know, because it is the project's work? | `WATCH` | the same event **plus** `sjobod_lance.project` |
| **Q4** | Does it give a specific person access? | `GRANT_ADDED` | `CatalogControlEvent`, `extra.subject` = the principal |
| **Q5** | Does it take access away from a specific person? | `GRANT_REVOKED` | the same envelope, `action="grant_revoked"` |
| **Q6** | Does a tool hand a person work, or take it away (an annotation task, a review)? | none | nothing on the lakehouse's lanes: a tool's work queue is the tool's, announced on its own channel (ADR 0171) |
| **Q7** | Will a scheduled act take something from a person unless they act first? | `ERASURE_RELEASE_SCHEDULED` | the same envelope, one per person (the erasure obligation's requester and each table owner), when a verification settles the obligation; `extra.due_at` is the deadline (ADR 0138, ADR 0163) |

**Q2 is the one people miss, and it exists because Q1 is unreachable for most long work.** Expensive runs execute
detached, hours after the request, and commit as a service. The catalog then stamps the author facet with that
service's verified sub (trap 2), so the human CANNOT be the author and must not try to be.
`originator` is the field for a run authored by a service but run FOR a person; it is a TARGETING hint that authorizes
nothing, because a notifier re-derives every recipient's visibility at delivery. Every hop between the request and the
job's own events must carry it, or the person is not told.

**Long-running jobs need the identity in TWO places, and they are not interchangeable.** A detached job that emits its
own events carries the person in `sjobod_lance.originator` on every event, and in whatever record its own orchestrator
keeps, so a job that dies before emitting can still be traced. Put it in only one and you lose either the self-emitted
lane or the post-mortem one.

**A user's pipeline is its own producer** (ADR 0155). The lakehouse emits no run event for work it does not run: a
pipeline's runs reach people through the OpenLineage events its job emits, targeted by their `sjobod_author.sub` (Q1),
or by `sjobod_lance.originator` when the job authenticates as a service (Q2). The catalog's own COMPLETE for each commit
the pipeline makes is authored as the verified caller.

**A tag's move names nobody.** A pipeline marks the version it vetted with a tag of its own (ADR 0212), and the tag
doors announce it as an untargeted control event (`table_tag_created`, `table_tag_updated`): no lineage run, so no
watcher is told. A pipeline that wants its project's watchers told emits its own run (Q1 to Q3). Targeting reads only
what the event itself names: a person is never reached through a table upstream or downstream of it.

Q4 is the sharpest and is why the control lane names its subject at all: *losing access silently is how someone
discovers it by hitting a 403 in the middle of work*. After a revoke the subject can no longer see the object, so a
notifier runs no visibility check on a control event: **being named IS the targeting**.

## The two lanes

What an event must carry and how it is sent is per lane. Read the one your source above emits on, before you write the
emitter:

| Your source | Lane | Read |
| --- | --- | --- |
| `AUTHOR`, `ORIGINATOR`, `WATCH`: a run over a table | lineage, `lineage.events.v1` | `references/lineage-lane.md` |
| `GRANT_ADDED`, `GRANT_REVOKED`, `ERASURE_RELEASE_SCHEDULED`, a new `ControlAction`, `principal_deleted` | control, `catalog.control.v1` | `references/control-lane.md` |

## The five traps — an event emitted is not a person addressed

1. **A role literal in `sjobod_author.sub` names nobody.** A notifier reads `sjobod_author.sub` and **nothing else** —
   never `sjobod_author.name`, never the standard `ownership` facet — because those are producer-supplied and honouring
   them would let any producer address a named person. A service that authors with a role literal or its own identity
   names that literal; the literal is *correct* as the author, and what reaches the person is the ORIGINATOR riding
   beside it, so every hop that carries the work re-carries it. **A service subject in the originator is the same
   defect, and it is worse than silence because it looks addressed.** A service authenticates to the catalog AS ITSELF,
   so an originator derived from a control event's `actor` names the service. The catalog reduces a caller's
   `x-lance-originator` claim to a person's subject or nothing (`catalog.api.dependencies.originator_hint`) and stamps
   it on the run it emits for that request. The catalog owns that decision because its door is the one that verified the
   caller: a `ServicePrincipal` (a projected service-account token) is a service, and an IdP token is a person whatever
   claims it carries.
2. **A service token SUBSTITUTES the author.** If your write reaches the catalog behind a service bearer, the catalog
   stamps the commit's author from the caller it verified, which is that service's sub — "never trust the request
   body" is doing its job, and your human is gone. Carrying the human's sub through your own call graph is the only fix.
3. **No `sjobod_lance.project` disables WATCH silently.** The catalog resolves the tenant in the emitter itself, in
   `BaseLineageEmitter.emit_write` (`catalog/core/lineage_emit.py`), the one method every catalog event passes, for the
   table's warehouse, the first segment of its name (`identifiers.warehouse_of`), whose registry record names its
   project: a request's emitter hands over the record the request was served by (`dependencies._owner_read`,
   `EmitFields.owner`), and an emitter outside a request reads it (`project_for`, `warehouses.project_of`); no door
   passes a project. Two properties of that are the reusable part: resolve the tenant ONCE at the choke point, and **omit
   rather than sanitize** a project that fails `is_safe_project` — a project-less run reaches its author and no
   watchers, while a coerced one could reach the WRONG tenant's watchers, which is disclosure rather than a miss. The
   residue: `project_for` is best-effort, so a write in the estate's own warehouse (`lance_catalog`, which has no record
   and belongs to no project) reaches zero watchers, silently; one whose resolution failed reaches zero watchers too,
   and the cause is logged at WARNING (`lineage_project_unresolved`).
4. **A non-personal principal is not an address.** `user:*` (managed access) is a statement about everyone and
   addresses no one. A userset (`team:acme#member`) on the control lane is expanded to the persons it holds, and names
   nobody with authorization off. An address must identify a person.
5. **An unsigned event, or one from a publisher the estate does not list, is served to nobody.** The catalog's commit
   feed verifies every event against the keys its signers publish and passes over one with no signature, an identity
   outside `SJOBOD_EVENT_SIGNERS`, a signer that is not its stamped author (only the catalog signs for a person), or
   bytes that do not verify (`SJOBOD_SIGNATURE_DOORS`). The refusal is counted under the feed's `refused` outcome
   (`catalog.commit_feed.events`) and never retried, so a notifier reading the bus without enforcing would tell a
   person about a run the feed does not serve. **A new lineage-lane producer is a `lance.signers`
   entry in the chart** (it mints the pair, sets `SJOBOD_SIGNING_IDENTITY` and lists the identity in `SJOBOD_EVENT_SIGNERS`)
   that calls `attach_signature` on every event it emits and emits nothing while its key is unresolved
   (`SigningKeyUnavailableError`), and, since the catalog's relay publishes its rows, a role the relay verifies it by
   (`catalog.api.events_relay._verifier`: today the catalog's own identity and the `maintenance` role). Worked reference: `services/maintenance/src/maintenance/core/lineage_emit.py`.

## The FGA prerequisite

A producer ships **one** grant: the recipients' grants on the objects its outputs name, since a notifier asks
`can_be_notified` on `table:<output uuid>` per recipient. See `openfga` — `can_*` relations are never directly
assignable. A notifier's own roles (`decider` for the check, `member_expander` for a userset, `event_reader` for the
whole feed) are grants to its identity made at the catalog's access doors (ADR 0192), never a values file, and are the
client's to request.

## Testing a producer

Assert on the emitted event's targeting fields — the terminal state, `sjobod_author.sub`, `sjobod_lance.project` and
`originator`, each output's `sjobod_lance.tableUuid`, a control event's `extra.subject` and its signature — never on the
emit call's status: an event that names nobody is emitted successfully too, which is exactly how a coverage gap hides.

## What a notifier is entitled to discard

Rules with reasons, so a producer does not rely on the opposite:

- **Non-terminal states** — "your run started" tells the clicker nothing and is noise to everyone else.
- **Output-less runs** — a notification names the object it is about, and there is no honest value for that field.
- **Unverified authors** — see trap 1. Attribution and targeting are different questions.
- **Wildcards** — a statement about everyone addresses no one. A userset is not a wildcard: it is expanded to its person
  members, or addresses no one when authorization cannot expand it.
- **Actions naming no party** — delivering every catalog mutation recreates the estate-wide feed targeting exists to
  replace.
- **Synchronous HTTP failures** — the caller already has the 4xx, and the console's bell already records it for the
  person who sent the write.

## What is still uncovered — the CLASSES, not a row list

These classes recur every time a new feature asks to tell somebody.

1. **No identity at the door.** A producer that never captured a verified sub can never name a person, and nothing
   downstream can repair it. Closed for every write through the catalog's namespace doors, whose event the catalog
   authors as the verified caller (data enters the lakehouse only there, ADR 0154). An emitter without an identity
   produces events a notifier is *designed* to discard, which reads as coverage and is not.
2. **No principal at all.** Some transitions are caused by a TIMER, not a person. The audience usually exists, but a
   timer's emit site has no `Request` to resolve `ControlEmitterDep` from, so it must be given a handle to an emitter.
   Before filing such an emit site as impossible, separate "no audience" from "no handle": only the first is structural.
3. **A fact that only exists while somebody is looking.** Several failures are composed at read time inside an HTTP
   handler and never persisted or published. Nothing can tell anyone what was never recorded.
4. **An audience that is real but unmodelled.** A producer with no project and no lakehouse output fails the output rule
   even with a perfect emit.
5. **Steady states wearing an event's clothes.** A permanently un-granted service, a repeating denial, a degraded lane —
   these are METRICS, and `docs/adr/0039-lineage-records-what-happened-to-data-an-authorization.md` records why lineage
   must not carry them.

**The line, worth re-reading before adding anything:** lineage answers *what happened to this dataset and who produced
it*; the control lane answers *what changed for this person*; metrics answer *how often is this happening*. A fact that
names a principal and touches no data is never lineage.
