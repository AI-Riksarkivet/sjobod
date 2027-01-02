# Resilience & failure modes

What happens when a service goes down, can we get corrupted state, and how do we recover.

> **The standing chaos suite** (`tests/e2e-py/test_the_estate_is_resilient.py`) takes one dependency down at a time (the
> object store, OpenFGA, the bus, the issuer, the secret store) or kills the catalog mid-commit, drives the doors a
> pipeline uses while it is gone, and restores it. CI runs it on every push. Against a deployed release it runs only
> when asked for: `bash scripts/e2e_live.sh -m phase1 --require-live --chaos`.
> `tests/e2e-py/test_a_lock_holds_while_a_part_of_the_release_is_down.py` runs with it: the catalog is killed while locks
> change, and OpenFGA is stopped under a locked table. No row is given to anybody the lock shuts out.

## The core guarantee: at-least-once and idempotent, so no corruption and no loss (within bounds)

The event-driven path is `catalog --publish on its own connection--> JetStream (LINEAGE / CATALOG_CONTROL streams) --> consumer --pulled or followed on the service's own connection--> service`.
Two properties make it safe:

1. **Durable buffer.** Both streams use **Limits retention** (messages persist after ack, up to `max-age`
   168h), so an event survives the subscriber being down.
2. **An idempotent record.** The catalog writes a commit's provenance (`sjobod.provenance` and its links, ADR 0231) in the
   transaction that owes the commit's event, and every statement is idempotent, so a re-announcement lands no second
   row. A follower of the commit feed identifies an event by its id: the stream stores a resend inside its two-minute
   duplicate window once, and holds an event twice under one id when a resend falls outside it. The worst failure mode
   is *under-reporting* (a lost event), never a corrupt one.

## The drills, as measured

Each drill ends with every version a commit the pipeline made, carrying the run it named, and the catalog owing the bus
nothing once the dependency is back. The durations are each drill's whole run in CI on
2026-12-26, outage and recovery included.

| Dependency | Taken down | What the doors answer while it is gone | Whole run |
| --- | --- | --- | --- |
| Object store (`sjobod-rustfs`) | scaled to zero | A write through the catalog's insert door is refused 503 code 17, or gets no answer within the bound the catalog's own store timeouts set (2 × 6 listings × (retries + 1) × max(connect, request): 60 s at the defaults). It never lands while the store is gone. | 30 s |
| OpenFGA | scaled to zero | A governed write answers 503 code 17 at its authorization check: never an allow, and never a deny that would read as a missing grant. | 31 s |
| The bus (`sjobod-nats`, three nodes) | scaled 3 → 0 for 70 s | Commits and grants land, and their announcements wait as rows the catalog owes the bus, which its relay sends once the bus is back. Each service's own connection is opened again by its own loop (`lakehouse.events.bus`), and its consumers are pulled or followed again on it (below). | 131 s |
| Dex | its Service cut from its pod | A door holding the issuer's key set (300 s) accepts an existing token. A door that must fetch the key set answers 503 code 17, never 401, and accepts the token again once Dex is back, with no restart. | 135 s |
| The secret store (`sjobod-openbao`) | sealed in place | The catalog goes on signing with the key it holds for as long as the login the store last admitted it under stands (`openbao.identity.tokenTtl`, 15m by default; ADR 0203), so a write it can still announce lands. Once that login has run out it drops the key at its next re-read (300 s), then refuses every write it would announce with 503 code 17 before committing it. The store's contents survive the seal, so nothing is minted again. | 294 s on a 2-minute login |
| The catalog | its uvicorn SIGKILLed, four writers committing through `version/create` | Every acknowledged commit lands once, a commit whose answer the kill lost lands at most once, and no run lands twice: Lance's put-if-not-exists of each `_versions/` manifest keeps one history. | 53 s |

**A bus outage of any length leaves every service pulling again once the bus is back, with no pod restarted.** Each
service publishes and takes its deliveries on a connection of its own (`lakehouse.events.bus`). While that connection is
away a publish fails at once, and the event stays a row the catalog owes the bus, which its relay sends once the bus is
back. Maintenance publishes nothing itself: its run reports are such rows too, so a bus outage loses none. nats-py
reconnects by itself through a short cut and when a session runs out; past its attempts, or when the bus ends a session
early, the service's own loop (`Bus.keep_connected`) opens a new client with the token the pod's file holds then. The
catalog's control topic is followed again from the message after the last one it handed on.

The maintenance worker holds its work queue on a connection of its own (`maintenance.services.queue.TaskQueue`), which
reconnects for ever, a session that ran out included, and keeps the task it runs across it. A bus that ends its session
early, as when it withdraws the user's key, ends the replica, and Kubernetes starts it again.

A node of the bus that dies without closing its connections is left within 60 s: 30 s until its pings are missed, and up
to 30 s more that asyncio waits for the dead node to end TLS. That can outlast the 60 s ack wait of a task, so a worker
whose pass is running then ends, and another replica takes the task.

## A delivery a reader cannot settle

A body that is no event envelope reaches the reader's own handling: the commit feed passes it over and counts it
`unparseable` on `catalog.commit_feed.events`.

**A service going down delays the pipeline; it does not lose or corrupt data.** A transient dependency failure is
asked for again by the lane that met it, on the numbers that lane names:

- **The maintenance worker** hands an announcement it cannot settle back with a delay drawn at random up to a bound
  that doubles with each delivery, and ends it on its `maintenance.queue.maxDeliver`-th (10): the table's recheck
  backs it up.
- **The catalog's control lane** judges an event whose signature keys it cannot read 5 times, 15 s apart, then gives it
  up (`bus.deliveries` outcome `failed`): the event is a refresh hint, and the audit trail is the record. It waits that
  way at most once in five minutes: a replica is handed one event at a time, so a wait holds back every event behind
  it, and until the five minutes have passed an event whose keys cannot be read is given up on its one judgement.

> **Delivery semantics per consumer.** The stream Job declares every durable consumer (`lance.busConsumers` in
> `chart/templates/_helpers.tpl`), and a service that pulls binds to its own and creates none. The worker's replicas
> share `LINEAGE/maintenance-arrival`, so each event is delivered to one of them, from the events published after the
> consumer's creation (`new`), so an event published while every worker was down is delivered on recovery. Each catalog
> replica follows `CATALOG_CONTROL` by reading it by sequence, so every replica sees every event, in the stream's order.
> A follower of the commit feed reads `LINEAGE` by sequence through the catalog's door, from a cursor it keeps itself.

## Where it can bite

1. **The commit-to-row window.** The catalog announces a write *after* the Lance write commits to S3: the announcement
   is a row the catalog owes the bus (ADR 0230 §7), written signed in a transaction of its own right after the commit,
   published by the door and marked sent, and a publish the bus did not take is sent by the catalog's relay. A crash
   **between the S3 write and the row** loses the announcement while the data exists on storage. The commit reconcile
   closes that window: it reads each table's version log and announces, under the event id the row would have held,
   every version of the last day (`catalog.commitReconcile.horizonSeconds`) that the provenance rows lack and whose
   author the catalog recorded.
   - An insert with no `Idempotency-Key` can lack an author: Lance commits it before the catalog can record who asked,
     so one cut short right there is counted (`catalog.commit_reconcile.unauthored`) and never announced.
   - With the database not answering after the commit, the announcement is published once with no row behind it; if the
     bus does not take it either, it waits for the reconcile.
   - A maintenance run report (`expire_versions`, COMPLETE or FAIL) that cannot be signed, or whose row the database
     does not take, is lost, counted and alerted (`MaintenanceLineageEventsLost`). The run itself stays recorded on
     `lance.audit`.

2. **Durable cursors.** The worker's consumer is durable: it keeps its place across pod death and redeploys, so an event
   published while every worker is down is **delivered on recovery** instead of skipped. A follower of the commit feed
   keeps its own cursor, any catalog replica answers it, and it is told `reset` only when it fell behind past the
   stream's retention (`nats.streamMaxAgeSeconds`). The catalog's control topic needs no durable consumer: each replica
   reads the stream by sequence, begins after the stream's last message when it first connects, and asks for the message
   after the last it handed on, through a read the bus refused and a connection it lost. A stream removed and made again
   numbers its messages from 1: a replica that finds the topic's last message behind its place begins at the new
   stream's first and logs `bus_follow_began_again`.

3. **Single points of failure (the development estate).** Every backing store but NATS runs as **one replica** there. If
   one of these pods dies, the pipeline stalls until it restarts. The volumes persist; the secret store is in memory and
   its seed writes it again:
   - **Postgres** — OpenFGA's datastore and the catalog's records and provenance: the `postgres` fixture's one
     StatefulSet pod in development, the platform's in production. Down → authz checks fail, every commit is refused, and
     every governed door answers 503 code 17.
   - **NATS / JetStream** — three nodes, `streamReplicas=3`, each on its own volume; the one bus every event rides. All
     down → no event flows: the catalog's writes still land and their announcements wait as rows it owes the bus, which
     its relay delivers once the bus is back, maintenance's run reports among them.
   - **The object store** (the RustFS fixture in development) — the S3 data plane. Down → no Lance read/write.
   - **The secret store / OpenFGA / Dex** — one pod each in development (the store and Dex are fixtures; production
     names the platform's). The store sealed or unreachable: a signer goes on signing with the key it holds until the
     login the store last admitted it under has run out (`openbao.identity.tokenTtl`, 15m by default), drops the key at
     its next re-read (300 s), and from then the catalog refuses every write it would announce; the bus is dialled with
     the pod's own token, not a credential read from the store. OpenFGA down: every governed door answers 503 code 17.
     Dex down: a door that still holds its key set accepts the tokens it verifies for up to 300 s, and one that must
     fetch the key set answers 503 code 17.
   *In production* each of these is the platform's, whose availability is its own; the lakehouse's services are stateless
   and run several replicas with disruption budgets.

4. **Lineage lifecycle emits.** **deregister** emits a lineage marker. **rename** emits one `RENAME` dataset change on
   the new name, naming the old one as `previousIdentifier` and the table's uuid, so a follower of the commit feed follows
   the table across it
   (ADR 0173 §10, ADR 0191).

5. **A consumer's config converges on every reconcile, and a change the bus refuses fails the reconcile.** The services
   bind to the consumers the chart declares and create none, so no consumer exists under a config the chart does not
   describe. The stream Job's declare phase edits every declared consumer to its rendered config in place, as it does
   every stream. A changed `ack_wait`, `max_ack_pending`, filter or metadata is applied in place, and a changed start
   sequence or `max_waiting` is refused (`... can not be updated (10012)`; removing such a consumer is in
   [OPERATORS.md](OPERATORS.md) § 7). A refused edit fails the Job with the server's reason, and the services keep
   pulling the consumer as it stands. The retire phase, after the sync, removes each consumer the chart no longer
   declares that carries the release's mark (`sjobod.dev/release`); a consumer with no mark is another subscriber's and
   is never touched. Each phase's log is its Job's (`kubectl logs job/<release>-nats-stream-r<rev>`,
   `kubectl logs job/<release>-nats-stream-retire-r<rev>`).

## Operational hardening (k8s posture)

What the chart sets on the deployment itself.

- **No plaintext secrets in the render.** No credential is a chart value, and none stands in a pod's env or args
  ([Deployment](architecture/deployment.md)).

- **Graceful rollout drain.** Every app Deployment has a `preStop` sleep + `terminationGracePeriodSeconds`
  (maintenance gets a longer budget: a running task has `maintenance.queue.drainSeconds` to finish, and one that has not
  is taken over by another replica) so endpoint removal propagates before SIGTERM —
  in-flight requests drain instead of connection-refusing (`lance.preStop`, `lifecycle.*`).
- **Bounded publishes.** Every `lakehouse.events.bus.publish_event` runs under its caller's `timeout_seconds`, and a publish
  with no connection fails at once, so a bus that does not answer cannot hold a write handler.
- **Liveness + readiness probes on every workload.** App pods get an HTTP `readinessProbe` (`/readyz`,
  dependency-aware) **and** `livenessProbe` (`/livez`, process-up only — never restarts on a slow backend);
  the issuer mirror's liveness is a `tcpSocket` probe (`chart/templates/issuer-mirror.yaml`), and OpenFGA's reads its
  metrics port, since its health check pings the database (`openfga.customLivenessProbe`).
  `/readyz` answers from memory: each dependency is read in the background every 5 s (`lakehouse.process.health`);
  the catalog's store and OpenFGA gate, and the bus, the secret store and maintenance's object store are reported
  only (ADR 0203).
- **A background loop that ends ends its process.** One that ends while the process serves ends it (exit 70) so
  Kubernetes starts the container again, rather than leaving a Ready pod that does nothing (ADR 0203).
- **Every request has a deadline and a panic catcher.** A request with no answer begun after
  `requestDeadlineSeconds` (300 s) is answered 503 code 17 and its door runs on to its commit or its undo; a native
  panic inside one is a 500 problem body, and the process serves on (ADR 0203).
- **Restricted container securityContext on every app pod.** `runAsNonRoot` (images ship a numeric
  `USER` — uid 10001 — so the kubelet can verify non-root at admission), drop **ALL**
  capabilities, no privilege escalation, `seccompProfile: RuntimeDefault`, and `readOnlyRootFilesystem`
  with a writable `/tmp` emptyDir for scratch (`lance.securityContext`, `security.readOnlyRootFilesystem`).
- **A timer's tick runs once a window.** Every replica of the catalog runs each of its fixed timers'
  loops; the timer's session lock on the catalog's database lets one replica run its tick at a time, and one conditional
  upsert of the timer's row (`sjobod.timer_windows`, `catalog.services.timer_windows`) lets one claim each window. A window
  is named by when it began on the database's clock, so no two pods' clocks are compared. A lock ends with its
  login: a replica that dies holds nothing once the server finds its client gone (about a minute), and a replica whose
  lock the server ended cancels its running tick, so two replicas do not work at once. A timer whose claims stop moving
  pages (`LakehouseTimerStopped`).

6. **A store that answers a change of a warehouse's table list too late.** Every create, declare, register, rename and
   drop of a table or a namespace writes the root's `__manifest` again. When the store takes that write but its answer comes
   after `LANCE_STORE_REQUEST_TIMEOUT_S` (5 s), or the store is out for longer, the door answers 503, and Lance 15.0.0
   deletes the data file of a version that stands: no name in that warehouse resolves. The `catalog-owed-steps` timer brings
   back the version before within 30 seconds of the store answering again, and `CatalogManifestVersionUndone` fires. It
   repairs only on the store's own word that the file is gone, and only as the next version, so it never undoes a whole
   version nor another writer's. The reclaim keeps the version before for the whole retention, and keeps everything while
   the newest does not read. With `catalog.manifestReclaim.retainSeconds` at 0 that protection is gone. A table's own
   commit does not have this fault: Lance keeps the files of a commit whose outcome it could not learn (measured for
   insert, merge, update, delete, add columns and `version/create`).

   A door never takes what the list shows after a failed change for done, because the version it reads may still lose its
   file. Accepted limits:

   - **A store that carries out Lance's delete much too late.** Lance sends the delete before the door answers, and gives it
     up after 5 s. If the store carries it out only after the timer's next tick (up to 30 s later, or 15 minutes where the
     request died), that tick has read the version whole and settled the step on it. The same follows a change answered 200
     where Lance itself read its own version whole after the store had refused its second try. The repair then takes the change
     out of the list, while the database's row still says it. Before the repair writes the list, it makes that row owe a
     step again, and the timer carries that step out: a dropped table or namespace loses its name again, and a table gets its
     name back at its own location, under its own uuid, so its grants and locks hold. A process that stops in between leaves a
     list that the next tick repairs. Not recovered is what no row says: a namespace just created or undropped (it was empty,
     and its row holds no name) and a table just deregistered (it has no row). The runbook says what to do.
   - **A list or a database that came back from another time.** One version holds one change, so a repair puts one row right at
     most, and only if that row can be the undone change. It takes no name from a table that stands. It takes a dropped table's
     name only if the undone version took a name away and the drop is at most 20 minutes older than the list, since that name
     keeps the files from the purge. Any other difference it leaves as it is and logs as `index_and_rows_differ`, and a person
     decides with the runbook. Until then later repairs leave
     their own change out as well.
   - **A rollout.** A pod of a release without the repair removes old versions by their own age, also the version that a
     repair needs, while it runs beside a new one.
   - **Two versions in a row that name a missing file** are not repaired.
   - **Many slow stores.** A tick starts on no further warehouse after 10 s, so a repair can wait for a later tick.

## Invariants of the lakehouse's own background work

The lakehouse runs no batch pipeline ([ADR 0155](adr/0155-the-medallion-is-tier-governance-in-the-catalog.md)); a
pipeline's own invariants are its engine's business. One rule binds the work the lakehouse does run:

- **A stopping worker starts no task it would cut.** A task a pull answers as the maintenance worker stops is handed
  back to the bus undelayed, so another replica runs its pass rather than one that would end under the drain, and the
  hand-back spends no delivery the task needs.

## Bottom line

- **Corruption:** not possible on the event path.
- **Loss:** only in the commit-to-row window, which the commit reconcile closes except for a keyless insert cut short
  before its author was recorded, and a maintenance run report that could not be signed or stored. Both are counted and
  page.
- **Recovery:** automatic, by redelivery for transient faults and by the stream's replay for a service that was down.
