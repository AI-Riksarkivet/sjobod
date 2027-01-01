# Lineage: what a table was built from

The **provenance axis** from [Catalog architecture](architecture/catalog.md). The catalog is the one record of provenance
([ADR 0231](adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md)): every commit it
announces leaves a row of its run, job, author, table, ref and version, and of each input table at its version, in the
catalog's own database. The catalog answers lineage from those rows and serves the commit feed; a lineage graph tool,
with column lineage, job history and its own views, is a client's, and follows the feed.

```
a pipeline ── CreateTable / InsertIntoTable / MergeInsertIntoTable / version/create ──▶ catalog
                                                       │  rows: sjobod.provenance, sjobod.provenance_links,
                                                       │        sjobod.provenance_declared, sjobod.provenance_tables
                                                       ├─▶ upstream · downstream · provenance doors
                                                       └─▶ lineage.events.v1 (stream LINEAGE) ──▶ GET /management/v1/commit-events
                                                                                                   └─▶ a client's lineage tool
```

## How it complements OpenFGA and Lance

| Question | System |
|---|---|
| **who** may read/write/commit | OpenFGA (`can_*` on `table:<uuid>`, the uuid each event's `sjobod_lance` facet names) |
| **what / when** changed | Lance versions + tags (immutable, time-travel) |
| **how / from where / by whom** | the catalog's provenance rows, its three lineage doors and its commit feed; the full graph in a client's own lineage tool |

## Where the record comes from

A writer names its run and its inputs on the commit itself, as `sjobod.*` transaction properties; where the
run rule is on, a write that adds data must name them or is refused ([`WRITE-GOVERNANCE.md`](WRITE-GOVERNANCE.md)).
The catalog checks that each named input is a table the writer may read, declares each input as a row before the commit
can land (`sjobod.provenance_declared`, the record an erasure walks), and writes the commit's own row and its links in the
transaction that owes the commit's event (`sjobod.provenance`, `sjobod.provenance_links`, `sjobod.provenance_tables`). A
commit therefore has its event and its provenance, or neither. A declared input is kept for good: no commit, door or
reconcile pass deletes one.

A table is recorded under the uuid the catalog minted for it, so a rename does not split its lineage, and its current
name is read from the table's row at each answer; a dropped table is answered under the name it was last recorded with, as
`standing: false`. Once it has ended its grants are gone while its provenance stays, so an answer shows its last name only to an
admin of the project it was in and to an admin of the estate. It is left out for every other reader, and their answer says
`complete: false`. Where no project is recorded, as for a table that had ended before the catalog kept the project or a
registered clone that no commit named afterwards, or where the project itself was deleted, only an admin of the estate sees
the name. A new project under the same id does not show it.
A deregister, or the delete of its warehouse, ends a table at once. A dropped table ends when maintenance releases it after
its deadline, and until then its own grants alone show it, also when it can no longer be restored.

A link is recorded only when a commit declared its input: a source outside the catalog's tables is not a table and is not
linked.

## The doors

All under the catalog's `/management/v1/table/{id}/`, all `GET`, each asking `can_get_metadata` on the named table, as
a describe does. Every other table an answer names is judged on its own uuid with the same relation: a table the reader
may not see is left out with every link that touches it, and the answer says `complete: false`. A table that has ended is
judged on its project and the estate as well (above).

| Door | Answers |
|---|---|
| `upstream?depth=` | what the table was written from, within `depth` links (1 to 20, default 20) |
| `downstream?depth=` | what was written from the table, within `depth` links |
| `provenance?version=&branch=` | the run behind one version, or behind the last commit that changed rows or columns when `version` is left out: operation, author (and, for a write under a [permit](AUTHZ.md#permits), the `person` who gave it and the `permit`), time, run and job, and each input at its version and branch |

A project's own commits, newest first, are at `GET /management/v1/projects/{id}/commits`, read from the same rows and judged the
same way, a page at a time ([`API.md`](API.md)). A table belongs to the project of the warehouse its name starts with.

A walk answers at most 500 tables; `complete` is also false when it stopped at the depth asked or at 500 tables with
more beyond. A table reached only through a table the reader may not see carries `via_hidden: true` and no depth, and
nothing of the hidden table is disclosed. The console's table page draws the `upstream` and `downstream` answers on its
Lineage tab, as the signed-in reader is answered, with a dashed edge to a `via_hidden` table and a line saying when an
answer is incomplete. The catalog's erasure verification walks the same rows, every declared input
among them, to the last table (ADR 0178, ADR 0183).

## The commit feed

`GET /management/v1/commit-events` reads the commit topic's stream (`lineage.events.v1`, stream `LINEAGE`) from a cursor.
Each event is verified as signed (below) and served to a reader who holds `can_get_metadata` on every table it names, or
to the estate's event-feed account whole. The call, its limits and refusals, the cursor rule and the event's fields are in
[`COMMIT-EVENTS.md`](COMMIT-EVENTS.md). Maintenance's run reports are published on the same topic, and nothing in the
lakehouse reads them.

## Bring your own lineage tool

A lineage graph tool (any OpenLineage backend) is a client of the lakehouse: its engines report to it directly, and it
reads the catalog's commit events by following the feed with an account of its own, the event-feed account when it must
read every table's commits. The lakehouse holds no credential to it and delivers nothing into it.

## OpenLineage facets

The catalog and maintenance build each `RunEvent` through one shared helper
(`lakehouse.events.openlineage`): a UUID `runId`, the top-level `schemaURL`, and `_producer`/`_schemaURL` on every facet,
so an OpenLineage backend ingests a feed event unchanged. The facets to read:

| Facet | Kind | Carries |
|---|---|---|
| `sjobod_author` (custom) | run / dataset | the verified author of the commit |
| `sjobod_lance` (custom) | run / dataset | the catalog operation, the run's write ref, the ref an input was read on, each table's uuid |
| `version` | dataset | the Lance version on each side of a link |
| `errorMessage` | run | the failure of a failed run |
| `sjobod_signature` (custom) | run / dataset | the producer's signature (below) |

## Signed events (the `sjobod_signature` facet)

The bus's permission table says which user may publish on a topic, not who wrote a given event, so the author an event
stamps is a claim until a signature proves it. Every producer that publishes to `lineage.events.v1` signs each event
with its own Ed25519 key, in the `sjobod_signature` facet. The facet's members, the bytes it covers and how any client
verifies one are in [COMMIT-EVENTS.md](COMMIT-EVENTS.md) § Verifying a signature. A verifier holds public keys only, so it
can admit or refuse an event and cannot forge one (`packages/lakehouse/src/lakehouse/events/signing.py` owns the format).

- **Who signs.** The identities the chart lists in `SJOBOD_EVENT_SIGNERS` (`lance.signingIdentities`): the catalog and
  maintenance. A signer is its own author. The one exception is
  the catalog, the sole entry in `SJOBOD_EVENT_DELEGATORS`, which signs for the person it authenticated.
- **Control events.** A `CatalogControlEvent` on `catalog.control.v1` has no facets, so the signature rides as its
  top-level `sjobod_signature` member, and its `actor` plays the author: a `user:` actor, the OpenFGA user of a
  caller the catalog authenticated, verifies only under a delegation (`onBehalfOf` equal to the whole actor) declared by
  a delegator, and an absent or non-`user:` actor is a service acting for itself, signed with no delegation. Who signs
  which action is `lakehouse.events.control_events.control_signer_role`: the catalog signs every action it emits;
  maintenance signs `table_purged` and `namespace_purged` as itself. No action is exempt: the lane carries only the
  lakehouse's own signed events, and a client tool publishes nothing on it (ADR 0171).
- **A signer without its key.** It publishes and owes nothing unsigned, and reports itself not ready. In that window the
  catalog refuses a change whose event it cannot sign, 503 code 17, and does not make it, and a purge's trash record waits
  for the key.
- **The relay signs nothing.** It publishes an owed row as it was written, only when it verifies as signed by the
  role its event names (the catalog, or maintenance for its own) against the keys that signer publishes, whatever
  `signing.doors` says. It refuses anything else and keeps it with its reason
  ([Events owed not sent](runbooks/RUNBOOK-oncall.md#events-owed-not-sent)), so a row another writer put there never
  becomes a catalog-signed event.
- **Who verifies.** The catalog's commit feed, the catalog's control lane (which feeds `GET /management/v1/events`), the
  maintenance worker's write-event lane and a notifier a client builds verify the same signatures, in the mode
  `SJOBOD_SIGNATURE_DOORS` names (chart `signing.doors`: off, observe or enforce), with the same settings
  (`lakehouse.events.signature_settings`). A commit event verifies against `SJOBOD_EVENT_SIGNERS` and
  `SJOBOD_EVENT_DELEGATORS`. A control event verifies against the identities `SJOBOD_CONTROL_SIGNER_ROLES` lists for the
  role its action names. Only an event the door would act on is verified. Enforcing, a refusal is passed over and
  drives nothing: the commit feed counts it on `catalog.commit_feed.events` under outcome `refused`, and the lanes in
  `<service>_signature_refused_total` by reason, where a single refusal pages
  ([RUNBOOK-oncall.md](runbooks/RUNBOOK-oncall.md#a-bus-door-refusing-events)). A key list that cannot be read is an
  outage, not a verdict: the maintenance lane retries, the catalog's control lane gives the event up after five tries, and
  the feed ends its page before that event and serves it once the keys can be
  read. Observing, the door acts as before and counts what enforcing would refuse in
  `<service>_signature_would_refuse_total`.
- **What is refused.** An event with no facet (`unsigned`), a malformed facet (`malformed`) or an unsupported `alg` or
  `canon`, an identity outside `SJOBOD_EVENT_SIGNERS` (`signer`), a signer that is not the stamped author and declares no delegation
  (`author`), a delegation from a non-delegator (`delegation`) or for another subject (`author`), a `kid` its signer does
  not publish (`kid`), and bytes that do not verify (`signature`, `uncanonical`, `encoding`). A refusal is final, so
  nothing retries it.
- **The previous-key window.** Each identity publishes `signing-public-<key name>` with its current key first and at
  most one previous key. An event signed just before a rotation verifies while the previous key is listed, and a
  verifier reads a list from the secret store under its own login and caches a successful read for 60 s
  (`lakehouse.events.published_keys`). Provisioning, rotation and loss of the keys: [OPERATORS.md](OPERATORS.md) § 6.

## Code shape

- `catalog.services.provenance`: every statement on the provenance rows (the declare before a commit, the write with
  the owed event, the walks).
- `catalog/api/v1/endpoints/table_lineage.py`: the `upstream`, `downstream` and `provenance` doors, and a project's `commits`.
- `catalog/api/v1/endpoints/commit_events.py`: the commit feed.
- `catalog/core/lineage_emit.py` and `maintenance/core/lineage_emit.py`: the producers' events;
  `lakehouse.events.openlineage` and `lakehouse.events.lineage_events`: their shared builders and readers.
