# Lane 2: control (`catalog.control.v1`)

```python
announced = Announcement(  # catalog.api.announcing
    message=ControlMessage(
        event=CatalogControlEvent(
            action="grant_revoked",  # a ControlAction member
            object_type="grant",
            object_id=f"project:{project_id}",
            actor=actor_of(token),  # the VERIFIED caller that made the change, as its OpenFGA user (`catalog.api.security`)
            extra={"relation": relation, "subject": fga_ids.user_object(principal)},  # WHO this is about, as the OpenFGA user it is
        )
    ),
    landed=TupleGone(...),  # catalog.services.announcement_intents: what the relay reads to judge the change landed
)
async with announcer.announcing(door=..., target=..., announcements=[announced]) as filing:
    async with filing.changing():  # a refusal before the change withdraws the filing
        ...  # the change
    await filing.send(announced)
```

In the catalog every door **files its event before the change** (`catalog.api.announcing.Announcer.announcing`, ADR
0205) and sends it **after** the change and its audit succeed, so a change that did not happen is never announced: the
event is written `intended` in `sjobod.events_owed` before the change and marked owed when the door sends it, so a door
that fails between its change and its send has the event sent by the catalog's relay of events owed, under the
`event_id` it built, once the lease has passed and the store shows the change landed. A change on a table's refs (a tag,
a branch) is judged by `RefAt`, the ref read fresh from the table's Lance refs at its location: a create by the ref's
creation time, a tag's move by its update time, a delete by the incarnation it removed; a table gone from the store
lands a delete and tells no create or move, and a create whose first version was cleaned up is told by nobody. With the control lane
off the filing is still recorded and judged, and only its publish is skipped.

**In the catalog every control event is a row it owes the bus** (`sjobod.events_owed`, ADR 0230 §7,
`catalog.services.owed_control`). A door whose change is itself a row of the catalog's database (a principal's
offboarding, a role, a data contract, a maintenance policy, a project, a warehouse) OWES the event in that change's
transaction and sends it once the transaction committed: `owed = await control.owe(session, event)` (or
`owe_control(control, session, ...)`, or `filing.owe(session, announcement)` for a filed one) inside the
`database.writing()` block, then `await control.send(owed)` after it, so the change and its event commit together or not
at all.

An event naming a table or namespace by name is `await control.named(event)` BEFORE the block opens, since naming reads
the store. Every other producer files its event before its change as above, the erasure release's timer tick
(`catalog.api.erasure_release`) included, which files the events of the refs it moves once it recorded its plan; nothing
in the catalog emits after its change. Never call `emit` inside an open transaction (it is refused as a second
connection, and the event falls back to one unowed publish). A publish the bus did not take leaves the row owed for the
catalog's relay (`catalog.api.events_relay`).

A table's or namespace's `object_id` is its uuid object (`table:<uuid>`, the object its grants are held by) with its
name in `object_name`, and the typed `object_uuid` and `namespace_uuid` name it (or the one a grant or policy is scoped
to) by its uuids (ADR 0173 §10). The catalog's control emitter fills `object_uuid` from `object_id` and the namespace's
uuid from `object_name` after the door acts (`catalog.api.dependencies.UuidNamingControlEmitter`); a door whose act ends
or moves the object reads them first and passes them.

**`extra.subject` is the entire targeting**, and it is the OpenFGA user the change names: `fga_ids.user_object` (`user:`
and the principal key percent-encoded), or a userset. A notifier decodes it with `fga_ids.subject_of` and keeps only a
person (`is_person_subject`), expanding a userset through the decision door's `list-users`. A raw `f"user:{key}"`
anywhere is the defect: it names another principal whenever the key carries a character the encoding escapes (`|`, `@`,
a service account's `:`). So the `actor`, and every record naming who acted, is the same OpenFGA user, spelled by
`catalog.api.security.actor_of`, and an actor joins to `extra.subject` and to the grants as written. A missing subject,
a bare `user:`, `*` and a service account's principal name nobody.

**The emitter signs, and `make_control_emitter(sign=...)` has no default**. A producer passes `attach_control_signature`
over its own `SigningKeyHolder` (the catalog's, `catalog/core/control_signing.py`, declares the `user:` actor it
authenticated; maintenance signs as itself, `SigningControlEmitter`, and sends the event with the request that ends a
trash record, whose door writes the row the catalog's relay publishes), or `None` when it holds no signing identity,
which only a door verifying nothing acts on. The relay verifies each control row's signer by the role its action names
(`control_signer_role`): a catalog action only by the catalog, a purge only by an identity of
`SJOBOD_CONTROL_SIGNER_ROLES["maintenance"]`. A signer whose key is unresolved writes nothing unsigned and reports
itself not ready. In the catalog an event owed with its change (`control.owe`) it cannot sign fails that change's
transaction with a 503 code 17 (`ControlEventUnsignedError`), so the change is not made, and one a door or the release
tick files before its change refuses its filing the same way, so nothing is changed. The catalog also refuses every
write it would announce while its key is unresolved, 503 code 17 before the commit (`catalog/api/signing_gate.py`); a
producer with no such gate loses what it emits while its key is unresolved. No relay signs: the catalog's relay of
events owed publishes a row's own body (`publish_owed`) only when it verifies as signed by the catalog's own identity,
and marks anything else refused, kept and listed at `/management/v1/events-owed/refused` until the estate admin asks for
it again or ends it.

**A notifier that enforces signatures hears an action only from the role that emits it.**
`lakehouse.events.control_events.control_signer_role(action)` names that role; a notifier's door verifies the envelope's
top-level `sjobod_signature` against that role's identities, so a valid signature from another service is refused. A
person actor (a `user:` OpenFGA user) verifies only under a delegation from a delegator, `onBehalfOf` equal to the whole actor. No
action is exempt, so the lane carries only the lakehouse's own signed events (ADR 0171).

**One action erases rather than tells: `principal_deleted`**. The catalog's offboarding door names the principal in
`extra.subject`; nobody is left to tell, so a notifier erases what it keeps for them. A userset, wildcard or service
account names nobody to erase.

**A new action is a change to `lakehouse/events/control_events.py`:** add the member to `ControlAction`, or the envelope
will not validate, and its case to `control_signer_role` (ty fails the `assert_never` until it has one), which names the
role whose signature a notifier requires. Then name its subject in `docs/COMMIT-EVENTS.md` § Whom a control event names
if it names a person. `ControlAction` is a wire contract reaching the console through `docs/catalog-openapi.json`: see
`sjobod-lance-catalog` → `references/doors-and-errors.md` § The control-event vocabulary. A notifier's own reasons and
stored records are its own; a client that stores the action names it reads must survive a member it does not know, since
the lakehouse adds members without asking.
