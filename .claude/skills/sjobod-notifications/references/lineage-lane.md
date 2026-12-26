# Lane 1: lineage (`lineage.events.v1`)

Four things must ALL hold, or the run names nobody. A notifier answers such an event "ack it, tell nobody", and that
ack is a SUCCESS, so nothing anywhere reports the loss: the estate's most expensive silent failure mode.

1. **Terminal state** — `COMPLETE` / `FAIL` / `ABORT` (`lakehouse.events.openlineage.TERMINAL_STATES`). `START`/`RUNNING` end nothing.
2. **A VERIFIED `sjobod_author.sub`** — see traps 1 and 2 in `SKILL.md`. This is the one that keeps biting.
3. **`sjobod_lance.project`** — optional, but omitting it costs you **every** watcher.
4. **≥1 output, each naming its table's uuid.** A notifier asks `can_be_notified` (and renders on `can_get_metadata`) on
   `table:<uuid>`, the uuid the output's own `sjobod_lance` facet carries (`tableUuid`, ADR 0173 §10). An output without
   one names no object any grant could reach. The catalog and maintenance stamp the uuids, and the commit feed serves
   the event as signed, each output's `sjobod_lance` facet with it; an event naming a dataset with no table uuid is
   served to the event-feed account alone.

**And the event is SIGNED.** The catalog's commit feed verifies the `sjobod_signature` of every event it reads, in the
mode `SJOBOD_SIGNATURE_DOORS` names, and passes over what does not verify (trap 5 in `SKILL.md`). A notifier verifies
the same signature against the same signer sets, by the contract `docs/LINEAGE.md` § Signed events (the
`sjobod_signature` facet) publishes, so an unsigned event reaches nobody whose notifier enforces.

```python
event = {
    "eventType": "FAIL",  # (1) TERMINAL. START/RUNNING end nothing.
    "eventTime": datetime.now(UTC).isoformat(),
    "run": {
        "runId": str(run_uuid),
        "facets": {
            # (2) The VERIFIED principal key (`token.subject`, `<idp-id>~<user id>`). NOT settings.author,
            #     NOT a role/team string, NOT a display name. `{name, sub}` together is what every verifying writer stamps.
            #     (5) binds it: a signer is its own author, so a service stamps its own signing
            #     identity and the person rides in `sjobod_lance.originator` (Q2). Only the catalog signs
            #     for a person it authenticated (`on_behalf_of=`).
            "sjobod_author": {"name": token.subject, "sub": token.subject},  # AUTHOR_FACET, lakehouse.events.lineage_events
            "sjobod_lance": {  # LANCE_FACET
                "operation": "promote",
                "runId": producer_run_id,  # what YOUR detail door answers to; a catalog commit names its writer's run as `parent` (ADR 0191)
                "project": project_id,  # (3) WATCH's key. Omit -> zero watchers.
            },
            "errorMessage": {"message": reason},
        },
    },
    # (4) Each output carries its table's uuids (`lakehouse.events.openlineage.dataset_lance_facet` names `facets.sjobod_lance.tableUuid` and
    #     `namespaceUuid`), as the table's and namespace's DescribeTable/DescribeNamespace answer them (`sjobod.uuid`).
    #     An output without one names no object any grant reaches, so the run reaches nobody.
    "outputs": [{"namespace": "gold", "name": f"{project_id}-gold$catalog", "facets": {"sjobod_lance": wire(dataset_lance_facet(PRODUCER, uuids))}}],
}
# (5) SIGNED with this service's own key, through the service's one emit door
#     (`maintenance/core/lineage_emit.py` is a worked service emitter). A bare dict is passed over by every verifying reader.
event = attach_signature(event, key=holder.key(), identity=holder.identity)
# Written as a row the catalog owes the bus, in the envelope derived from the event
# (`lakehouse.events.cloud_events.lineage_envelope`): its `id` is the event's identity and state, the row's `event_id` and
# the message id the stream deduplicates on, and its trace is the caller's, so derive it inside the work's own span. The
# catalog's relay verifies the signer by role and publishes it (ADR 0230 §9): a service other than the catalog publishes
# nothing itself, and its database role may only insert an `owed` row.
# A report no row holds is lost: counted on the service's undelivered counter (`no_row`, `unsigned`) and warned of by
# `MaintenanceLineageEventsLost` (a warning, not a page). This is maintenance's shape; in the catalog the door publishes
# its own row once its transaction commits (`catalog.services.owed_lineage.BusEmitter` over `owed_publisher.OwedPublisher`).
async with database.writing() as session:  # lakehouse.database
    await owe_event(session, lineage_envelope(event), topic="lineage")  # lakehouse.events.owed_rows
```
