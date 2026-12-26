# The data contract: what it is here, and where it is enforced

A data contract is the agreement between a table's **producer** and its **consumers** about what the data looks like and
how it may change. The decision is
[ADR 0212](adr/0212-publication-goes-and-a-tables-data-contract-is-checked-on-every-commit.md).

## 1 · What the contract is made of

| Layer | The contract | Where it lives |
|---|---|---|
| **Storage** | The Lance manifest is the schema, and the version is the handshake. Every write commits an immutable, numbered version whose manifest holds the full schema, so a table describes itself at every version. | `lance_docs/lance/format/table/index.md`, `schema.md` |
| **The table's own contract** | An ODCS v3 document its owner or a modifier sets, naming the columns consumers rely on. The catalog refuses a commit that breaks one of them. | `catalog/services/contracts.py`, a row of `sjobod.contracts` in the catalog's database |
| **Bus** | Events carry pointers, never data: a write's announcement names the table, its version, its branch and its author. | § 5 and § 7 |
| **Identity** | One uuid threads every plane: the catalog mints it for a table and keeps it across a rename (ADR 0173). It is the OpenFGA object (`table:<uuid>`), the key of the table's contract, and the `tableUuid` on its events. | `catalog/services/table_claims.py` |

The handshake in practice: a pipeline follows the catalog's commit feed ([`COMMIT-EVENTS.md`](COMMIT-EVENTS.md)), which
names each written table and the version the write produced. It reads its upstream at that version, writes downstream
through the catalog, and names its inputs at their versions.

There is no schema registry: the manifest is the schema, and the contract is one record beside the table.

## 2 · Stating a contract

A contract is an [ODCS v3](https://bitol-io.github.io/open-data-contract-standard/) document (Open Data Contract
Standard, Bitol). The table's owner or a modifier sets it at the catalog, and a producer keeps it in its own repository and applies it
from there:

```bash
curl -X POST "$CATALOG/management/v1/table/acme\$sales\$orders/contract/set" \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d @orders.contract.json
```

```json
{
  "apiVersion": "v3.0.2",
  "kind": "DataContract",
  "id": "orders",
  "version": "1.0.0",
  "status": "active",
  "schema": [
    {
      "name": "orders",
      "properties": [
        { "name": "id", "physicalType": "int64", "required": true, "primaryKey": true, "primaryKeyPosition": 1 },
        { "name": "placed_at", "physicalType": "timestamp[us, tz=UTC]", "required": true },
        { "name": "customer", "physicalType": "struct", "properties": [{ "name": "email", "physicalType": "string" }] }
      ]
    }
  ]
}
```

| Door | Asks | Does |
|---|---|---|
| `POST /management/v1/table/{id}/contract/set` | `can_set_contract` (the modifier rung, which an owner holds) | Reads the document strictly, checks the table meets it, records it under the table's uuid, announces `table_contract_set` |
| `POST /management/v1/table/{id}/contract/describe` | `can_get_metadata` | Answers the document as it was set, with who set it and when; `contract` is null for a table holding none |
| `POST /management/v1/table/{id}/contract/delete` | `can_set_contract` | Removes it (idempotent), announces `table_contract_deleted` |

**What each field becomes.**

- `physicalType` is the column's Arrow type as pyarrow spells it (`int64`, `string`, `timestamp[us, tz=UTC]`). A
  property with nested `properties` is a struct, judged child by child. `logicalType`, where stated, must be the
  family that type belongs to (`integer` for `int64`).
- `required: true` is a non-nullable Lance field. Lance refuses a fragment whose schema differs from the table's,
  nullability included, so Lance holds the rows to it and the catalog holds the schema to it.
- `primaryKey: true` is a field of Lance's unenforced primary key, which is fixed once set
  (`lance_docs/lance/format/table/index.md` § Unenforced Primary Key). The catalog already refuses a commit that
  repeats a key value (`catalog/core/primary_keys.py`).

**What a set refuses.**

| Answer | When |
|---|---|
| 406 (code 0) | The document states a `quality` rule, `slaProperties`, or `unique` on a column that is no primary key. The catalog scans no data and runs no timer, so a contract may not promise a check nobody runs. |
| 400 (code 13) | The document is not ODCS v3, or carries a field outside the enforced subset. |
| 409 (code 19) | The table does not meet the contract now, on main or on a branch: a contract states what the table already is. |
| 400 (code 13) | It takes back what the standing contract promises without a higher major version, or its version did not move forward. |

## 3 · Where a commit is held to it

A commit that drops, renames, retypes or loosens a contracted column is refused **409 (code 19)**, naming the
column and the contract's version. A commit is refused for what it breaks: a violation the version it follows
already had (a branch cut from a version older than the contract) is not the next writer's, so its commits land
and the owner mends the table or the contract. It is checked where every commit already passes, so no writer can go around it:

| Writer | Where | Code |
|---|---|---|
| A stock Lance client | `POST /v1/table/{id}/version/create`, which judges the staged manifest before it is finalized | `catalog/services/managed_versions.py::judge` |
| A catalog door (`alter_columns`, `drop_columns`, `restore`, …) | The stamped commit every door makes | `catalog/services/tables/commits.py::commit_stamped` |
| `create?mode=Overwrite` over an existing table | Before its rows are written, and again in the stamped commit | `catalog/services/tables/creation.py::create_table`, `commit_stamped` |

A column is named by its path, so a rename reads as a removal. Adding a column passes. Nothing else is checked, and
nothing is checked at any other time: the catalog holds no version back, scans no row and runs no freshness timer.

**Making a breaking change.** Set a contract that no longer forbids it, under a higher major version, then commit the
change, then (if the column returns in a new shape) set the contract that names it again.

Access is a separate gate, checked at every door: OpenFGA decides who may read, write or tag
(`packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `catalog/api/authz/`).

## 4 · What is and is not enforced

**Enforced and proven:**

- **Immutable versions and compare-and-swap commits.** The storage half rests on put-if-not-exists, proven against
  RustFS ([`DURABILITY.md`](DURABILITY.md)).
- **Breaking changes to a contracted column**, at every commit.
- **Additive schema evolution** is safe by construction: `add_columns` makes a new version, old versions stay
  readable, and each version's manifest carries its own schema.

**Not enforced, by design:**

- **Quality and freshness.** No rule on the data's values or its age is checked anywhere in the lakehouse. A pipeline
  that vets its data marks the version it vetted with a tag of its own
  ([`WRITE-GOVERNANCE.md`](WRITE-GOVERNANCE.md) § Marking a version ready).
- **Columns no contract names.** A table with no contract, and every column a contract leaves out, changes freely.
- **Inputs outside the run rule.** Under a namespace declaring `sjobod.requires_run = "true"` a write names its run and
  inputs ([`WRITE-GOVERNANCE.md`](WRITE-GOVERNANCE.md)). Elsewhere a writer names them only if it chooses, so a table
  there may record no upstream.

A contract cannot be declared in git: the operator has no resource for one, so a producer sets it at the door above.

## 5 · What NATS and the bus seam actually enforce (and what they don't)

NATS and the lakehouse's bus seam do **not** enforce the data contract. That is Lance's (the manifest's schema and the
compare-and-swap commit) and the catalog's, where a commit lands (§ 3). They enforce the **delivery contract** that makes
it *checkable*:

- **NATS JetStream** guarantees at-least-once delivery on durable streams. `LINEAGE`, `CATALOG_CONTROL` and `DLQ` keep
  Limits retention for `nats.streamMaxAgeSeconds` (604,800 s, 168 h). Maintenance's streams are work queues (ADR 0198):
  `MAINTENANCE_TASKS` holds one task per table for at most 24 h, `MAINTENANCE_SCHEDULES` holds the message schedules, and
  `STORE_EVENTS` holds the store's change events up to `maintenance.queue.storeEventsMaxBytes` (128 MiB), dropping its
  oldest (`chart/templates/nats-stream-job.yaml`).
- **An event is a pointer, never data (the claim check).** NATS bounds a message at about 1 MB, so every publish goes
  through `lakehouse.events.bus.publish_event`, which refuses an envelope past 900 KiB and logs one past 64 KiB. It guards
  the size, not the shape.
- **Every handler is idempotent**, so an event that arrives twice does no harm. Each service publishes and reads on a
  connection of its own, as its own bus user, and the bus lets each user pull only its own consumer. Who wrote an event is
  proven by its `sjobod_signature`, not by the bus ([`LINEAGE.md`](LINEAGE.md) § Signed events).

The bus is internal: a user's pipeline reads the durable feed, not the topic.

## 6 · Is this the same as Lakekeeper?

No. In Iceberg, schema evolution by column ID is part of the format. Here a commit is held to the Lance manifest and to
the table's own contract, so the check in § 3 is the catalog's, not something the format gives. Lakekeeper leaves that
check to an outside service, and its open-source binary installs none. The rest of the comparison is
[its own page](architecture/lakekeeper-comparison.md).

## 7 · The event fabric contract

The bus half of the contract, for whoever changes a producer or a consumer inside the lakehouse. Producers and consumers
import the same topic constant. No test refuses a topic literal typed at a publish site, so review has to catch one.

### 7.1 Envelope: CloudEvents, built by the lakehouse

Every publish goes through `packages/lakehouse/src/lakehouse/events/bus.py::publish_event`, which
sends the event in structured mode (`application/cloudevents+json`), under the envelope's `id` as the message's
`Nats-Msg-Id`. The envelope is derived from the event alone (`packages/lakehouse/src/lakehouse/events/cloud_events.py`; its
attributes are in [`COMMIT-EVENTS.md`](COMMIT-EVENTS.md) § The envelope on the bus), except its `traceparent` and
`tracestate`, which are those of the request that caused the event (ADR 0209).

Consumers read the envelope from the delivery (`Delivery.envelope()` in `lakehouse.events.bus_delivery`). It is None for a
body that is no JSON object or is nested deeper than 300 levels, which is handled as a message that carries no event.

### 7.2 The topic is the compatibility unit

| Topic | Producer → consumer | Schema (the pydantic model) | Where the name lives |
|---|---|---|---|
| `lineage.events.v1` | catalog (`catalog/core/lineage_emit.py`), maintenance (`maintenance/core/lineage_emit.py`), whose signed rows the catalog publishes → the catalog's commit feed, reading the stream by sequence, and, under `maintenance.arrivalEnabled`, the maintenance worker's write-event lane (consumer `maintenance-arrival`, a durable pull consumer the stream Job declares) | the OpenLineage `RunEvent` and `DatasetEvent` (spec 2-0-2, the envelope's `dataschema`), built through `lakehouse.events.openlineage` | defaults on `SJOBOD_LINEAGE_TOPIC` in each service's `core/config.py` |
| `catalog.control.v1` | the catalog (`catalog/services/owed_control.py`) and maintenance (`packages/lakehouse/src/lakehouse/events/control_emit.py`), whose signed events the catalog writes and publishes, each signed as `control_signer_role` names → every catalog replica, each following the topic by reading its stream by sequence (`lakehouse.events.bus.Bus.follow`), each verifying the signature | `lakehouse.events.control_events.CatalogControlEvent`, whose model ignores the top-level `sjobod_signature` member | `CONTROL_TOPIC` in `packages/lakehouse/src/lakehouse/events/control_events.py`, imported by every producer and by the catalog subscriber |
| `dlq.*` | a subscriber outside the release, on `dlq.<its own name>` | what that subscriber parks; nothing of the lakehouse's | the `DLQ` stream binds `dlq.>` in `nats-stream-job.yaml` |

The two **cross-plane** topics carry an explicit `.v1`: the version in the name is the compatibility
unit. A consumer of `lineage.events.v1` is entitled to OpenLineage-shaped payloads forever.

### 7.3 Schema = the pydantic model, validated on consume; invalid → taken, never crash

A consumer validates with the model (OpenLineage's own schema for
`lineage.events.v1`, `CatalogControlEvent` for the control topic). The rule at every consumer: a payload that fails validation is **acknowledged and counted** (redelivery cannot fix deterministic
garbage), and a handler never raises on malformed input, since a raise would be read as *again* and delivered back.

- maintenance's write-event lane: an event it cannot map to a table's task is acknowledged untouched and counted
  `ignored` (`services/maintenance/src/maintenance/services/arrival.py`).
- the catalog's commit feed: a message that is no OpenLineage run or dataset event in a CloudEvent is passed over and
  counted `unparseable` (`services/catalog/src/catalog/api/v1/endpoints/commit_events.py`).
- catalog control: `CatalogControlEvent.model_validate(data)` → on failure log `control_event_invalid` and return, so
  the event is taken (events are refresh hints; the audit trail is the durable record:
  `services/catalog/src/catalog/api/control_lane.py`).

### 7.4 Evolution: additive-only within a topic; breaking = a new `.vN` topic

Within `*.v1` a producer may **add optional fields**: the readers of `lineage.events.v1` read the fields they need from
the event's JSON and ignore the rest, `CatalogControlEvent` ignores unknown fields, and defaulted fields tolerate
absence, so old and new payloads coexist mid-rollout.
It may never rename/remove a field, change a type, or make an optional field required. A breaking
change ships as a **new topic** (`lineage.events.v2`), with the consumer subscribing to both `.v1`
and `.v2` until every producer has moved.

### 7.5 Why there is no schema registry

Inside the lakehouse, producers and consumers import the same model classes (`lakehouse.events.control_events`,
`lakehouse.events.lineage_events`, `lakehouse.events.openlineage`) from one repository, so `ty` type-checks both sides of
every topic in the same run. A client outside reads the published contract instead: [`COMMIT-EVENTS.md`](COMMIT-EVENTS.md)
and the facet schemas in `spec/facets/sjobod/`.

### 7.6 Becoming a notification producer

A notifier turns events into things addressed to a person, and the lakehouse runs none. A service that wants its work to
reach someone stamps the fields a notifier targets by
([`COMMIT-EVENTS.md`](COMMIT-EVENTS.md#telling-people-the-notifier-contract)); the producer's how-to is
`.claude/skills/sjobod-notifications`.

**A producer never writes into a notifier.** It publishes; a notifier derives the audience, re-checks visibility per
recipient, and keeps a pointer, never a copy of the payload. An event is a cue to read again, and the governed read is the
only path to the data.

## Related docs

[Catalog architecture](architecture/catalog.md) · [`DURABILITY.md`](DURABILITY.md) (compare-and-swap validation) ·
[`LINEAGE.md`](LINEAGE.md) · [`RESILIENCE.md`](RESILIENCE.md) (delivery semantics)
