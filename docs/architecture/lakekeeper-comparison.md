# Comparison with Lakekeeper

**Lakekeeper does 24 things that Sjöbod does not and could.** They are listed first. None of the 24 loses committed data
or gives a caller data they were not granted. The one that matters most: every credential handed to a client costs a call
to the store's token service.

Lakekeeper is a REST catalog for Iceberg tables, written in Rust. Sjöbod governs Lance tables, so much of Lakekeeper
answers questions Sjöbod does not have. After the open gaps, this page says where the two differ on purpose and why, and
what Lakekeeper has that Sjöbod does not need. What both do alike is not listed.

Compared: Lakekeeper `015778e` (2026-12-21) with its charts at `f8731d4`, its operator at `f617759`, its
console at `32f194e` with the components at `d4641ab`, its Terraform provider at `72592d2` and its client libraries at
`006212d`.

## How to read the tables

Lakekeeper paths are relative to the `src` directory of its `lakekeeper` crate, unless they start with another crate's
name or the section says otherwise, and rows cite the line. `P/` is `python/src/pylakekeeper/` of its client repository.
Sjöbod paths use three shorthands: `C/` is `services/catalog/src/catalog/`, `L/` is `packages/lakehouse/src/lakehouse/`
and `M/` is `services/maintenance/src/maintenance/`. The decision records are listed in the [index](../adr/README.md).

## What is still open

### Worth doing

| Gap | Lakekeeper | What it would take | Do it? |
| --- | --- | --- | --- |
| A release publishes images no lane has run. It is refused unless its commit passed CI, but the images are built again for it | `.github/workflows/release.yml:290` | A run of each architecture's image before it is published | Later, with the next release |
| No cache for vended credentials: each vending describe is one call to the store's token service, and a burst on one table is one call each. When the call fails, a describe that did not ask for a credential answers 200 without one, and one that asked answers 503 | `service/storage/cache.rs:197`: joins identical requests and keeps a credential for half its life, an hour at most. Everyone with the same right on a table gets the same one | A short per-replica cache that joins identical requests, keyed by the caller as well as the table so the store's log still names who holds the credential | Measure on the production token service first. No decision record settles it |
| No `SECURITY.md`: a stranger who finds a hole has no address to report it to | `SECURITY.md` | One page, with an address the owner chooses | Yes |

### When somebody needs it

| Gap | Lakekeeper | What it would take | Do it? |
| --- | --- | --- | --- |
| One KMS key for the whole estate. A bucket encrypted with another customer key cannot be used through a vended credential (`C/core/vending.py`) | `service/storage/s3.rs:197,657` | A key on the warehouse record, granted by that warehouse's session policy | A product choice: only if tenants bring their own keys |
| Label definitions, a namespace and a role inside a role cannot be declared in git. The rule that every write names its run can be set only when a namespace is created | The Terraform provider's `resource_namespace.go` and `resource_role_role_assignment.go`; no labels | Fields on the project and role resources, and a namespace resource | Each when a tenant asks |
| A stock Lance commit cannot name its run in request headers, only inside the commit (`C/core/run_context.py`). pylance's `write_dataset` can put it there; LanceDB's `add` cannot, so it is refused where a run is required | none | The catalog takes the run from the commit request's headers | Later, when somebody must write that way. The catalog's insert and merge doors take the headers today |
| The console lacks some controls whose doors exist: test a warehouse's storage again, change how long the drops of a standing warehouse can be undone, move a table to another namespace, and register a table. It also has no chart of table counts over time and no CSV download | In `src/components` of `console-components`: `WarehouseAddDialog.vue:347`, `EntitySettingsDialog.vue`, `MoveTabularDialog.vue`, `TableRegister.vue`, `HomeStatistics.vue` | A form or button each. The chart needs a door that stores past counts | The controls when a person asks. The chart and the download: no |
| One token audience for all sign-in providers, and one issuer for each (`L/governed/settings.py`). A provider that signs under two issuers makes two principals of one person | `service/authn.rs:134,141` | An optional audience and a list of issuers on each provider | Before a second provider is configured |
| No required claims or scope per sign-in provider | `service/authn.rs:144,181` | A list of claims on each provider, and a scope | When a provider shared by several organisations is configured. Until then OpenFGA refuses a stranger |
| Tokens signed with the EdDSA and PS algorithms are not accepted (`L/governed/oidc.py`). Sjöbod takes ES512, which Lakekeeper does not | The external crate `limes`, `jwks/keys.rs:88` | More cases in the token verifier | When a provider needs them |
| A person or machine whose token carries no name is shown by its key (`C/services/principal_profiles.py`) | `service/authn.rs:169` | A template on each provider that makes a name from other claims | When a provider sends no name. It changes what is shown and nothing else |
| A person cannot sign in from a terminal or a notebook. The token the console copies for them ends when the sign-in service says, two hours on the development estate, and is not renewed | `P/auth.py:290,487` | A sign-in client of its own, and a sign-in that ends in the terminal | When people run long scripts as themselves |
| The console works only at the root of a host name, never under a path (`chart/templates/console.yaml`) | `lakekeeper-bin/src/ui.rs:94,123` | A base path in its build and a value in the chart | When a platform puts several tools on one host name |
| A caller cannot narrow one request to a single role they hold | `service/authn.rs:44` | A header the authorization layer honours | When a client asks |
| Amazon's China and government partitions: the ARNs in a vended policy always say `arn:aws` | `service/storage/s3.rs:1412` | Take the partition from the region | When somebody deploys there. It fails closed |
| A vended credential does not allow `GetBucketLocation` or `ListMultipartUploadParts` | `service/storage/s3.rs:1399,1497` | Two more statements in the session policy | When a client fails without them |
| Data moves run inside the schema migration's transaction | `service/post_migration_hooks.rs:42` | A second phase after the migration commits | When a revision has to move many rows |

### Recommended against

| Gap | Lakekeeper | What it would take | Do it? |
| --- | --- | --- | --- |
| A connection that never finishes its request header stays open | `api/router.rs:592` | uvicorn has no setting for it | No: the Gateway's own limit is the place |
| The audit record does not say that a drop was forced, or which client program sent the request | `service/events/backends/audit/shapes.rs:64` | Two fields | No. The program's name is whatever the caller writes. A drop leaves its permission decision and its route, and a forced cascade over protected objects leaves a decision of its own |
| A table cannot be found by its storage path | `api/management/v1/tabular.rs:141` | A filter on the search door | No known user |
| Labelled objects cannot be filtered by the label's value or by date, nor labelled namespaces by warehouse, roles cannot be searched, and several objects cannot be restored in one call | `api/management/v1/{tag,role}.rs`, `api/management/v1/warehouse/mod.rs:2077` | One listing parameter or batch door each | No: the lists are short, and restoring a namespace restores what fell with it |
| A request grants or revokes one right. Lakekeeper takes up to 100 in one, and can revoke everything below a container after a dry run | `api/management/v1/grant.rs:106,1982` | A batch door | No: grants made in bulk belong in git, and Lakekeeper's revoke below a container does not work with OpenFGA |
| Every read goes to the one database address; reads cannot be sent to a replica (`L/database.py`) | `lakekeeper-storage-postgres/src/lib.rs:70`, `config.rs:17` | A second address and pool for reads | No: the load on one primary is not measured, and a replica that lags would still serve a warehouse that was just deactivated |
| The test of a warehouse's storage has no time limit of its own. A store that takes the connection and never answers is reported after about three minutes (worked out from the settings in `L/storage/client.py`, not measured) | `service/storage/validation.rs:425` | A limit per step, and the address that was tried in the answer | Not now: it is rare, and nothing is lost by the wait |

## `lakekeeper`: `api`

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Close idle connections | `api/router.rs:723`, after 75 seconds | `backendKeepAliveSeconds` in the chart, 3,700 seconds | Sjöbod's connections come from the Gateway. One the catalog closes first is a request the Gateway loses, so the catalog waits longer than the Gateway does |
| Which status a store's failure gets | `iceberg-ext/src/catalog/rest/error.rs:332` | `L/problems/ns_errors.py` | Both answer 503 when the store does not answer. When it refuses, Lakekeeper mostly answers 412. Sjöbod answers 500 with the cause in its log, since the caller cannot mend it, and 507 when the bucket is full (ADR 0234) |
| Rename a project or a warehouse | `api/management/v1/project.rs:187`, `warehouse/mod.rs:1526` | none | A warehouse's id is the first part of every table's name. A project has an id and no other name |
| Change a warehouse's storage or its credentials | `api/management/v1/warehouse/mod.rs:1843,1956` | none | Moving a warehouse would leave the data in its old bucket held by nothing. Sjöbod stores no credentials to change (ADR 0197) |
| Table and namespace counts of a warehouse | `api/management/v1/warehouse/mod.rs:1242` | `GET /management/v1/warehouses/{id}/statistics` | Sjöbod counts at the request; Lakekeeper keeps hourly counts |
| Remove a person | `api/management/v1/user.rs:294` | `C/services/principal_profiles.py` | A person removed from Sjöbod is not written back at a later sign-in. Lakekeeper brings them back |
| Change a role's name | `api/management/v1/role.rs:326` | its description only, `C/api/v1/endpoints/roles.py` | Git names a role by its name |
| List grants below a container and by principal | `api/management/v1/grant.rs`, `authz-openfga/src/grant.rs:536` | `C/services/scoped_grants.py`, the `/grants` doors | Lakekeeper answers "not implemented" for both when OpenFGA is its authorizer |
| Fail a check on an object that does not exist, when asked | `api/management/v1/check.rs:347` | `C/api/v1/endpoints/access.py` | Sjöbod answers the same for a missing and a hidden object, so nobody learns which it was |
| Labels (Lakekeeper: tags) that a project defines | `api/management/v1/tag.rs` | `C/api/v1/endpoints/labels.py` | Sjöbod labels tables and namespaces only, never columns, and a label is not inherited (ADR 0211) |
| Task list, cancel, run now, queue settings | `api/management/v1/tasks.rs:698,798,895` | `C/api/v1/endpoints/tables.py` (a table's last pass), `maintenance.py` | Sjöbod shows each table's last maintenance result and keeps no history (ADR 0230). An owner can delete a table's old versions at once, after a preview |
| First administrator | `api/management/v1/server.rs` (bootstrap) | `chart/templates/bootstrap-inputs.yaml`, `C/api/declaration_converge.py` | The administrator is declared in git, and a production install without one is refused (ADR 0235) |

## `lakekeeper`: `server`

The Iceberg REST catalog. Sjöbod's counterpart is the Lance Namespace doors.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Finish what a stopped request left behind | `server/io.rs:41`, best effort | `C/api/{owed_steps,name_steps}.py` | Sjöbod writes what a request still owes as a row, and a timer finishes it (ADR 0230) |
| Commit to one table, with a retry after a lost race | `server/tables.rs:747,120` | `C/services/managed_versions.py`, `C/services/commit_turns.py` | A Lance commit is decided by the store, when the table's manifest is written. The catalog judges the staged manifest first (ADR 0157) |
| Commit to several tables at once | `server/tables.rs:1046` | none | Each table's manifest is its own commit point, and no Lance backend offers more (ADR 0157, ADR 0230) |
| Tables of other formats, Lance among them | `server/generic_tables/create.rs:148` | the namespace doors | Lakekeeper records a name and a location for these and does not take part in their commits. Sjöbod stores Lance only, and judges every commit |
| Labels on a loaded table | `server/labels.rs:28` | `POST .../labels/describe` | Lakekeeper sends them with the load, so that an engine can mask what they mark, inherited and column labels included. In Sjöbod a label decides nothing (ADR 0211), and a door of its own answers it |

## `lakekeeper`: `service`

### Sign-in and secrets

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Verify a workload's Kubernetes token | `service/authn.rs:416` | `L/governed/oidc.py` | Lakekeeper asks the Kubernetes API. Sjöbod checks the signature itself, so no pod needs the right to review tokens (ADR 0083) |
| Start while a sign-in provider cannot be reached | `service/authn.rs:172`: refuses, unless told otherwise | `L/governed/oidc.py`, `refresh` | Sjöbod starts. Workloads sign in with Kubernetes tokens meanwhile, and a person is answered 503 until the provider is back |
| Admission gate after sign-in | `service/admission.rs:85` | none | Lakekeeper can ask an outside permission service. In Sjöbod OpenFGA is the one that decides |
| Stored secrets, cached | `service/secrets.rs:38` | `L/governed/secrets.py` | Lakekeeper can store a warehouse's keys. Sjöbod stores none: each session comes from the pod's own token (ADR 0170, ADR 0197) |
| Log in to the secret store | `lakekeeper-secrets-kv2/src/lib.rs:174`, with a user name and password | `L/governed/secrets.py` | A Sjöbod service uses its own Kubernetes token (ADR 0169) |

### Authorization

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Instance administrators from configuration, who bypass the authorizer | `service/authz/instance_admin.rs:88` | the estate rung in `L/governed/auth/model.fga` | An administrator is a grant like any other, so it can be listed, audited and revoked |
| Read or write rights over a whole project | the model's `project.fga` | `modifier` on a project, `L/governed/auth/model.fga` | Sjöbod gives reading and writing together, with the lifecycle. It gives neither alone over a whole project (ADR 0227) |
| A right to apply one label | the model's `lakekeeper_catalog_tag.fga` | none | An object's owner or modifier attaches any label of its project (ADR 0211) |
| Refuse a server-wide right to a project's role | `api/management/v1/grant.rs:981` | `C/api/authz/grant_authority.py` | Lakekeeper refuses it where its database holds the grants, and allows it under OpenFGA |
| Refuse long chains and rings of roles inside roles | `lakekeeper-storage-postgres/src/role_assignment.rs:1244` | `C/services/project_admins.py` | OpenFGA stops resolving a long chain, so Sjöbod refuses one above ten. Lakekeeper checks only while its own database keeps the members, never with OpenFGA |
| Repair of missing or stray tuples | `authz-openfga/src/reconcile.rs:174,216` | `C/services/grant_reconcile.py`, `C/api/authz/link_repair.py`, `M/services/{reconcile,repair}.py` | Lakekeeper's is a command somebody runs, and it rebuilds every link between an object and its container. Sjöbod's maintenance reports drift every hour. Once the chart turns the repair on, the catalog writes a lost link back from the object's own name, and never writes a grant. An object linked to another container than its name says is left for a person |

### Storage

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Characters in a path that mean something in a policy | `service/storage/s3.rs:1737` escapes them | `C/services/table_bases.py` refuses them | `*` and `?` would widen the credential to other tables, and `${` starts a variable |
| Name of the session a credential comes from | `service/storage/s3.rs:1199`, always the same | the caller, `C/core/vending.py` | The store's own log then says who holds each credential |
| Several warehouses in one bucket | `service/storage/s3.rs:96` | one bucket per warehouse | A bucket is the boundary between tenants (ADR 0015) |
| Table directories named by a template | `service/storage/storage_layout.rs:54` | `L/table_paths.py` | A table lives under its own id, so a rename or a reused name moves nothing (ADR 0173) |

### Tasks and table health

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Work queue with retries, heartbeats and drain | `service/tasks/heartbeat.rs:5`, `task_drain.rs:181` | `M/services/{queue,queue_worker,drain}.py` | NATS holds the queue; Lakekeeper's is a table (ADR 0198) |
| Schedules | `service/tasks/task_schedule.rs:44` | `M/services/queue.py` | A commit starts a table's maintenance, and NATS holds the delay |
| Health ranking and totals of a warehouse | `api/management/v1/table_health.rs:340,477` | metrics | The platform's telemetry store answers it (ADR 0215) |
| When to compact and rewrite manifests | `maintenance-rules/src/compaction.rs` | `M/services/due.py` | Sjöbod reports the work, and the user's own compute does it (ADR 0162) |

### Events and audit

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Tell others about a change | `service/events/publisher.rs:582`, `dispatch.rs:118` | `C/services/events_owed.py`, `C/api/events_relay.py`, `GET /management/v1/commit-events` | Lakekeeper sends from memory, waits 50 ms and drops the event if the channel is full. Sjöbod writes the event with the change and sends it until the bus confirms. Clients read a feed (ADR 0233) |
| Publish to NATS | `lakekeeper-events-nats/src/lib.rs:78` | `L/events/bus.py` | Lakekeeper does not wait for the bus to confirm. Sjöbod does, and signs each event |
| Start while the bus is away | `lakekeeper-events-nats/src/lib.rs:60`: refuses | `L/events/bus.py` | Sjöbod starts, keeps each event with its change, and sends it once the bus is back (ADR 0230) |
| Publish to Kafka | `lakekeeper-events-kafka/src/lib.rs:28` | none | NATS is the one bus (ADR 0199). A client on another bus follows the commit feed, and orders a table's events by version |
| Several destinations for audit records | `service/events/backends/audit/sink.rs:29` | one log scope, `lance.audit` | The platform's gateway routes it (ADR 0215) |
| Names and email addresses in audit records | `service/events/backends/audit/enrichment.rs` | ids only | The trail leaves for the platform's store as logs (ADR 0215), and a principal's id is enough to look the name up |

### Process, caches and hooks

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Read-only mode | `service/maintenance_mode.rs:29` | `C/api/maintenance_mode.py`, `readOnlyWindow` in the chart | Sjöbod's is a value in git that covers every replica. Lakekeeper also has a switch per process |
| Caches of rows, emptied through a change log | `service/cache_invalidation/mod.rs`, `service/catalog_store` | none | Sjöbod reads the row at each request, so a revoked right or a deactivated warehouse holds at once on every replica. Describing a table in a project's warehouse costs three short database reads and one permission check. With a credential it adds one to three checks and the token service call. This is counted in the code, not measured (ADR 0230) |
| Usage counts per endpoint | `service/endpoint_statistics.rs:63` | `http.server.request.duration` | A metric in the platform's telemetry store (ADR 0215) |
| Ask an outside service whether a schema change is allowed | `service/contract_verification.rs:13` | `C/services/contracts.py` | Sjöbod holds the table's data contract itself and checks it on every commit (ADR 0212). Lakekeeper also asks before a drop or a rename; in Sjöbod, protection is what stops those |
| Start an older program on a newer schema | `lakekeeper-bin/src/main.rs:86` (`force_start`) | `C/core/schema.py` | The schema records the oldest image it serves. Sjöbod has no switch to override that |

## Tests

Lakekeeper tests Spark, Trino and other Iceberg engines on several stores and Postgres versions
(`lakekeeper-integration-tests`, `tests/`). Sjöbod proves Lance clients on RustFS and Postgres 19, and no other store.

## The Helm charts

Paths are relative to `charts/lakekeeper` in the charts repository.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Way in from outside | `templates/catalog/catalog-ingress.yaml` | `chart/templates/route.yaml` | The platform's Gateway is the edge (ADR 0165) |
| Bundled Postgres | subchart | none | The platform's Postgres is named, not bundled (ADR 0228) |

## The operator

Lakekeeper's operator runs the catalog. Sjöbod's declares what is in it: projects, warehouses, roles and grants, which
Lakekeeper leaves to its Terraform provider.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Run the catalog: deployment, services, migration | `internal/controller/lakekeeper_controller.go:226,425,537` | none | Helm and Argo CD do this (ADR 0235). The chart migrates the database before new pods start and refuses a release older than the schema allows. An operator would need rights over workloads and secrets for that, and would write to the same objects as Argo CD |
| Claim the first administrator | `internal/controller/lakekeeper_controller.go:702` | the chart's declaration | The administrator is declared in git (ADR 0235) |
| Read secrets | `internal/controller/lakekeeper_controller.go:86`, cluster-wide | none | Sjöbod's operator has no right to read a secret (ADR 0235) |
| Rights in the cluster | `internal/controller/lakekeeper_controller.go:84`: deployments, services and jobs in every namespace | `operator/charts/sjobod-operator/templates/rbac.yaml` | Sjöbod's operator starts no workload. It may touch its own resources, their events and its lease, and only in the namespaces it watches (ADR 0235) |
| Say that the catalog has stopped answering | `internal/controller/lakekeeper_controller.go:723`, only until the first administrator is claimed | the condition `CatalogAnswered`, `operator/internal/controller/declaration.go` | A ready resource stays ready on purpose, so that those that depend on it do not stop |
| Correct a change made behind its back | `internal/controller/lakekeeper_controller.go:1511`, at once | `operator/internal/controller/declaration.go`, every 5 to 6 minutes | Kubernetes reports a changed deployment. The catalog does not report a changed warehouse, so Sjöbod's operator reads it again, and says what differed before it corrects it (ADR 0235) |
| Delete a resource | `internal/controller/lakekeeper_controller.go:325` | `operator/internal/controller/declaration.go` | Lakekeeper's lets go at once. Sjöbod's waits until the catalog has released or deleted the object, and until nothing else names it. By default the data stays (ADR 0235) |
| Metrics, traces and logs | `cmd/main.go`, metrics that are fetched from it | `operator/internal/telemetry/telemetry.go` | Sjöbod's sends all three to the platform's gateway, as its services do (ADR 0215) |

## The console

Lakekeeper's paths are relative to `src/components` of its `console-components` repository, and `W/` is Sjöbod's
`frontend/console/src/lib/`.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Preview an older version | `TablePreview.vue:84,101`, by branch and version | `W/data/TablePreview.svelte` | By version or tag. A version on a branch is refused, because the catalog's query reads the main branch alone |
| Everything one person holds, and take it all away | `PrincipalGrantsPanel.vue:16,117` | `W/access/PersonAccess.svelte` | Lakekeeper's page answers "not available" when OpenFGA is its authorizer |
| Compare two versions | `SnapshotCompare.vue` | `W/data/table-detail/SchemaDiff.svelte` | Lakekeeper compares the figures of two versions, Sjöbod their schemas |
| Code to connect from an engine | `ComputeConnectPanel.vue:339` | `W/data/connect.ts` | Lakekeeper writes the person's token into the snippet. Sjöbod's reads it from the environment |
| Keep the tokens | `src/stores/user.ts:77`, in browser storage | `W/auth.svelte.ts`, in memory | A token kept in memory ends with the page. A reload signs the person in again |
| Run SQL in the browser | `SqlExplorer.vue` | none | Queries run on the user's own compute (ADR 0154) |
| Browse, upload and delete files in the bucket | `StorageExplorer.vue` | none | A file changed past the catalog is neither judged nor announced |
| Charts of requests by status | `HomeStatistics.vue:82` | none | The platform's telemetry store holds them (ADR 0215) |
| Run, move or cancel background jobs, and see past attempts | `TaskManager.vue:226`, `TaskDetails.vue:229` | `W/data/table-detail/{TableHealth,OldVersions}.svelte` | Sjöbod shows the last pass and what is due (ADR 0230). Compaction and indexing run on the user's compute (ADR 0162) |
| Pages another application can reuse | the whole repository is such a library | none | Code with one user stays with that user (ADR 0201) |

## The Terraform provider

Sjöbod needs no Terraform provider of its own. Its operator declares the same objects from git, and a team without
access to the cluster only needs to commit a file. A provider would hold a powerful credential outside the cluster,
and would compete with the operator over the same objects.

Lakekeeper calls its provider a preview that is not ready for production. Its paths are relative to `internal/provider`.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Declare grants on a namespace | `assignment_resource.go`, to roles only | `operator/api/v1alpha1` | Sjöbod's operator also grants to people |
| Correct what was changed by hand | when somebody runs Terraform | the operator, every 5 to 6 minutes | Nobody has to run a command. The catalog also refuses a hand change of what git declares (ADR 0235) |
| Storage address and keys of a warehouse | `warehouse/storage_profile_schema.go` | none | Sjöbod has one store for the estate and holds no key to it (ADR 0170) |
| Rights over the whole server | `resource_server_{user,role}_assignment.go` | `auth.bootstrapAdmin` in the chart, `C/api/declaration_converge.py` | The estate's own grants belong to the chart, so the operator cannot give itself rights (ADR 0235) |
| Tables | `resource_generic_table.go:139`, `resource_table_protection.go` | none | Tables belong to the pipelines that write them (ADR 0235). In Lakekeeper's, a changed description replaces the table |
| Sign in | `provider.go:89`: a client secret, a fixed token or a pod's token | the operator's pod token | The operator holds no secret (ADR 0235) |

## The client libraries

Sjöbod needs no client library of its own. The stock Lance clients, pylance and LanceDB, reach its tables, commit through
the catalog and renew their store credentials by themselves ([Use Sjöbod from Python](../getting-started/python.md)).
Lakekeeper wrote a library because its catalog keeps Lance tables behind an API of its own, which no stock client speaks.

| What it does | Lakekeeper (file) | Sjöbod (file or door) | How Sjöbod differs, and why |
| --- | --- | --- | --- |
| Create, open, list and drop Lance tables | `P/generic_tables.py:54` | the Lance Namespace doors | Sjöbod speaks the Lance specification, so the stock client is the client. pylance has 51 of its 54 operations (`lance_docs/PROVENANCE.md`) |
| Write to a table | `python/examples/generic_tables_lance.py:91`, straight to the store | `C/services/managed_versions.py` | Sjöbod judges and announces every commit (ADR 0157). Lakekeeper's catalog does not see the write |
| Java and Spark | `java/core`, `java/spark` | none | Sjöbod ships no library in any language. Nobody has tried Sjöbod from Java or Spark |
| Files beside a table, and memory for agents | `P/objects.py`, `P/agents` | none | Binary data is a column of a governed table in Sjöbod, and an agent's memory is an application's |

## What Sjöbod does not need

| What Lakekeeper has | Lakekeeper (file) | Why Sjöbod does without |
| --- | --- | --- |
| Cross-origin requests | `api/router.rs:133` | The console is served from the same origin as the API (ADR 0165) |
| Routes added by a plug-in, and a choice of authorizers | `api/management/v1/extension.rs:36`, `service/authz/implementations` | Sjöbod is one program with one set of doors and one authorizer |
| Demand endpoint for an autoscaler | `api/task_queue_demand.rs:76` | The queue is a NATS consumer, and a scaler can read its backlog from NATS |
| Move a namespace, change its properties | `api/management/v1/namespace.rs:369`, `server/namespace.rs:634` | Lance Namespace has neither operation, and a move would change who inherits access |
| `ETag` on a table load, a client configuration endpoint | `server/tables/etag.rs:156`, `server/config.rs:30` | An Iceberg load carries the whole metadata; a Lance client reads the manifest from the store. Lance Namespace has no configuration endpoint |
| Signing each store request for a client | `server/s3_signer/sign.rs:154` | An Iceberg protocol. Clients of Sjöbod get a credential, and a browser reads blobs through the catalog (ADR 0019) |
| Views | `server/views/commit.rs:63` and its siblings | Lance's directory backend has no views. The doors answer 406 |
| Roles read from the token | `service/authn.rs:158` | Only Lakekeeper's other authorizers use them. With OpenFGA they decide nothing there either |
| Names that ignore case | `service/authz` with `server/namespace.rs` | Sjöbod compares names exactly and grants on ids (ADR 0173) |
| Checks of a store's cross-origin rules and bucket policy | `service/storage/cors.rs:27`, `bucket_policy.rs:51` | The browser never calls the store. The bucket-policy check is for one provider |
| Azure, Google and in-memory storage | `service/storage/az`, `gcs`, and the `io` crate | Sjöbod speaks S3 only |
| Findings on snapshot summaries, manifest lengths and partitions; a reader of Iceberg manifests | `service/table_health/findings.rs:178,234,540`, the `manifest` crate | Lance has one manifest per version and no partitions, and pylance reads it |
| Clean-up of the task log | `service/tasks/task_log_cleanup_queue.rs:26` | One row per table, deleted with the table |
| Memory allocator settings | `alloc/src/lib.rs:63` | Sjöbod limits the number of glibc's arenas instead (`lance.allocatorEnv` in the chart) |
| Bridge that lets Trino ask for permissions, workers for paid table maintenance | `templates/catalog/opa-bridge-service.yaml`, `templates/optimize`, `templates/task-workers` in the charts | Trino reads Iceberg, and the user's own compute maintains tables |
| People created before they sign in, and look-ups of existing objects | `resource_user.go` and 21 files `datasource_*.go` in the Terraform provider | A grant names a person by provider and user id, before or after they first sign in. The look-ups feed other Terraform files |

## What Sjöbod has that Lakekeeper does not

- Every commit to a Lance table is judged before it lands: its schema, its files, its data contract and its run.
- A credential fits one table's layout, and a warehouse's storage is refused if it does not honour conditional writes.
- A bucket is marked as one warehouse's, and nobody else can claim it.
- Events are written with the change, signed, sent until confirmed, and can be read again from a feed.
- Provenance: which run and which inputs made each version. An erasure stays open until every table derived from the
  erased one has an obligation of its own (ADR 0178).
- Tenants, roles and grants that the cluster itself keeps as git declares them. Lakekeeper's Terraform provider corrects
  them only when somebody runs it.
- Grants that end at a set time.
- A revoked right holds at the next request, because checks ask OpenFGA for its freshest answer and no row is cached. A
  store credential already handed out works until it ends, after 15 minutes at the earliest.

## What nobody read

A gap in any of these would not show on this page.

- Most scripts behind Lakekeeper's console. Its page templates were read, so a feature that shows only in a script
  could be missed. Whether its console shows figures per column that Sjöbod should have was not settled.
- The examples and generated documentation of the Terraform provider. Its 73 test files were skimmed.
- The notebooks and most unit tests of the client libraries, and most of their Flink example.
- The `adls` and `gcs` parts of `io`.
- The bodies of 2,113 of the 4,030 Rust tests, set aside by file or name: Iceberg, views, signing by proxy, Azure, Google,
  the caches, the task queue and features Sjöbod decided against. Of the 159 Python tests only the six Lance ones were
  read, so the Spark, Trino, StarRocks and pyiceberg suites were not.

The compose files, the examples and part of the operator's tests were read by name. Neither console was run, and neither
operator was made to fail: those rows come from reading the code.
