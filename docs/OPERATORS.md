# Operators: what the platform runs, and what Sjöbod's own would reconcile

Which Kubernetes operators sit around Sjöbod, who installs them, and the operational procedures Sjöbod itself owns
(secrets, signing keys, NATS users, credentials, the catalog's database, § 5 onward).

## 1 · Prerequisites are the platform's

The product chart installs Sjöbod and nothing else ([ADR 0153](adr/0153-the-app-chart-is-the-product.md)). Every
operator and control plane Sjöbod relies on is a prerequisite the platform runs, named by reference; development
installs each from `deploy/fixtures`, its own Helm release, before Sjöbod's (`make k3s-up`;
[architecture/deployment.md](architecture/deployment.md)):

| Prerequisite | What Sjöbod renders against it |
|---|---|
| **External Secrets Operator** | the ExternalSecrets and SecretStore behind every credential a pod takes as a Kubernetes Secret (§ 8) |
| **NATS JetStream** | the stream Job that declares Sjöbod's streams and durable consumers, and one bus user per app (§ 7) |
| **Postgres** | the catalog's own database, always (§ 9: its migration Job, issued its credential by the store, and the catalog's and maintenance's pods with their credential files), and OpenFGA's config file (`<release>-infra-credentials`) while the chart runs OpenFGA: `postgres.externalHost` with `postgres.egress`, or in development the `postgres` fixture (`postgres.enabled`) |
| **The OTLP gateway** | `observability.export.endpoint` and `observability.identity.audience`: each service exports to the gateway as itself with its ServiceAccount token ([ADR 0215](adr/0215-each-service-exports-its-telemetry-to-the-platforms-gateway-as-itself.md)); the gateway, store, dashboards and alerting are the platform's |

**Six things the platform owes the lakehouse**, since Sjöbod runs no identity provider, no gateway, no telemetry store,
no object store and, in production, no OpenFGA:

- **A subject that is opaque, never given to a second person, and no personal data.** Every grant is keyed on the
  principal `<idp-id>~<subject>`, so an address or a login name given to somebody else hands them the first holder's
  grants, and OpenFGA's changelog keeps the principal after its grants are gone. Use the issuer's `sub`, or name
  another such id in `auth.oidc.subjectClaims` (Entra's `oid`); the render and the catalog refuse `email`, `name`,
  `preferred_username` and `upn`. Behind a Dex connector (`auth.oidc.connectors`) the subject is the user id that
  connector reads, such as an LDAP connector's `idAttr`: choose an opaque attribute there, since nothing in the lakehouse
  can check it.

- **An OpenFGA sized for every door's checks at once, with its ListObjects deadline named.** Every governed door asks
  OpenFGA with `HIGHER_CONSISTENCY`, so its caches answer none of it, and the doors share its datastore connections.
  With 10 of them, 100 tenants of 20 tables were enough for the warehouse listing to miss its 4,000 ms ceiling
  ([load/2026-12-20-rev282.md](load/2026-12-20-rev282.md)). Size the platform's OpenFGA so that the size leg of
  `make e2e-load` passes against it, and set `auth.fgaListDeadline` to the `OPENFGA_LIST_OBJECTS_DEADLINE` and
  `OPENFGA_LIST_USERS_DEADLINE` it runs with, which must be equal
  ([ADR 0237](adr/0237-the-root-listing-narrows-its-warehouses-by-openfgas-whole-list.md)). Keep its
  `OPENFGA_REQUEST_TIMEOUT` (3s by default) no shorter than that deadline: OpenFGA answers a list its request timeout cut
  as a success, and one that comes back before the deadline is read as whole. Keep its
  `OPENFGA_LIST_OBJECTS_MAX_RESULTS` and `OPENFGA_LIST_USERS_MAX_RESULTS` at 1,000 (their default) or above: the catalog
  reads an answer of 1,000 as possibly cut (`fga_reads.LIST_OBJECTS_SERVER_CAP`, `LIST_USERS_SERVER_CAP`) and every
  shorter one as whole, so under a lower cap a caller is shown fewer tables, warehouses, projects and roles than it may
  see, or an access list with people missing, and nothing says so. Set none of these under its spelling with no
  underscore inside the setting's name (`OPENFGA_LISTOBJECTSMAXRESULTS`), which OpenFGA reads first. The render refuses
  all of this of the OpenFGA the chart runs, and sees nothing of the platform's. A list that stops at the deadline is
  answered 503 wherever it would decide what a caller sees of a project, warehouse or namespace. Run v1.23.1, the version
  the chart pins, or a later one: on v1.18.3 one question that takes every datastore connection locks the
  server up, so that it answers nobody and does not stop on SIGTERM.

- **A traffic policy on the Gateway that serves the chart's HTTPRoutes.** No lakehouse service limits a caller's
  request rate (the catalog sheds only concurrent writes). The door to limit first is the catalog's decision door,
  `POST /management/v1/decisions/check` under the catalog's public prefix: one question names up to 1,000 objects and
  costs about 40 OpenFGA batch requests, and any signed-in caller may ask. A per-client limit of a few requests a
  second there, and a looser one on the rest of `/api/*`, is the platform's to set and tune; Sjöbod has measured none. No
  lakehouse service compresses an answer either, so compression, where it is wanted, is this Gateway's as well. The Lance
  Namespace spec puts a merge's filters, which hold rows' values, in the query string, so the Gateway's access log should
  leave the query out.
- **A count of the audit records the OTLP gateway admits**, as the metric `audit.records.admitted`
  ([architecture/deployment.md](architecture/deployment.md), "The trail's records are counted"). The rules in
  `deploy/alerting/rules.yml` compare it with what the services count, so a trail that loses records pages somebody.

- **A byte quota on a warehouse, where one is wanted, as a hard quota on its bucket.** The lakehouse counts no bytes
  and sets no quota ([ADR 0234](adr/0234-a-warehouses-byte-quota-is-the-platform-stores-and-a-full-store-is-answered-507.md)).
  A write through the catalog's doors that the store refuses at its quota is answered 507 and recorded once at WARN as
  `object_store_full`; a client writing on a vended credential reads the store's own refusal. The words the catalog
  recognises are RustFS's ("Bucket quota exceeded", measured on 1.0.7): on another store, a full bucket reads as a 500
  until that store's words are added to `lakehouse.storage.outage`.
- **An end to the older versions of the store's objects.** The buckets keep versions, so that a file somebody wrote over
  can be restored. A cleanup, the purge of a table and an erasure therefore remove only the current object. The catalog
  releases an erasure obligation on the files the store serves now, and the erased rows stay in the older versions, in a
  replica and in a backup until those expire. Set that expiry past the time it takes to answer a page, and count it into
  the date you promise the person: `catalog.erasure.deadlineDays` (30) counts the obligation alone.

The lakehouse runs no compute and submits no job
([ADR 0155](adr/0155-the-medallion-is-tier-governance-in-the-catalog.md)): KubeRay, Kueue, GPU operators and whatever
orchestrates a pipeline belong to the user who runs that pipeline.

### Which Lance log answers which question

`observability.lanceLog` is the services' `LANCE_LOG`. By default it logs each file Lance creates or deletes and each
dataset it opens or commits. Add one of these to the value while you look for a cause, and keep `lance::error=off`:

- **Why is a query slow?** `lance::events::execution=info` logs one line for each plan: its rows, requests, bytes read
  and peak memory. `lance::events::io_events=info` adds each index and index part it loaded from the store.
- **Does the store slow Lance down?** `lance::events::object_store::throttle=debug` logs each request the store
  throttled, and each change Lance made to its request rate.
- **Why did a commit of Lance's own not go through?** `lance_table::io::commit::external_manifest=warn` and
  `lance_table_runtime::commit::publish=warn`, in place of the default's `=error`, log the store's answer to it. Each
  update, delete, merge and schema change that succeeds logs a failed commit there too, because the catalog takes the
  commit from Lance and makes it itself.
- **What uses the memory?** `lance::events::memory=info` logs the peak memory of each write, update and index build, step
  by step. It logs nothing unless the process runs with `LANCE_MEMORY_OBSERVE=1`, which the chart does not set.

### Which figure answers which question

The services and the operator export these to the gateway as themselves: `service.version` names the build, and
`service.instance.id` tells one process from another (the development gateway adds the pod as `k8s.pod.name`). The names
are OpenTelemetry's; a Prometheus-shaped store writes `.` as `_` and adds the unit and `_total`. The development
dashboards *Processes* and *Commits* draw them.

| Question | Figure |
| --- | --- |
| Does a pod come near its memory limit? | `process.memory.usage` |
| Is a pod short of processor time, or does something block it? | `process.cpu.time`, `eventloop.delay` |
| Who does not answer a pod? | `dependency.answering`: 1 or 0 for each `dependency` |
| Can the services still fetch the keys that verify tokens? | `oidc.fetch.failed`, by `issuer` |
| Is the database slow, or refusing? | `db.client.operation.duration` by `db.operation.name`, with the server's code in `error.type` |
| What became of the commits? | `catalog.commit.attempts` by `lance.catalog.outcome`: `landed`, `lost` (another writer came first) or `gave_up` (the last try lost too) |
| Why does a door answer 409? | `problems.answered` by `error.type` |
| Do writers wait for one another? | `catalog.commit_turn.wait.duration` by `lance.catalog.outcome` |
| What did a slow insert wait for? | its trace: `catalog.write <operation>` is the write of the files, beside the turn, the commit and the database |
| Does a timer run, and how long does a turn take? | its trace, `timer <name>`, and `timer.turns` by `outcome` |
| Is telemetry itself lost? | `otel.sdk.processor.*` and `otel.sdk.exporter.*` with an `error.type`, and `otel.sdk.exporter.operation.duration` with an `http.response.status_code` of 400 or more for an export the gateway refused; the alert `TelemetryLost` reads them |

### How much memory a request takes

The doors that read or rewrite rows run in pods of their own, `<release>-catalog-rows` (ADR 0239), so the size of a row
decides what one request can do there and nothing in the catalog's other pods. An `update`, a `merge_insert` or a condition
may take a third of the rows pods' memory limit (`resources.catalogRows.limits.memory`), or of 1 GiB where there is no
limit, so a higher limit admits larger ones. A query's
answer may take `catalog.queryMaxResponseMb`. A request over either is refused 400, with the number of rows that fit where
fewer would.

- **Keep images, audio and other large values in a blob column.** An update or a merge rewrites whole rows and reads a plain
  column in batches of 128 rows, up to six at once, so with 1 MB in each row an update of 300 rows takes about 770 MB. Of a
  blob column it reads only the rows it changes.
- **A condition on a plain column reads the whole column**, in the same batches. With 1 MB in each row that is about 770 MB at
  once, so a filter on it is refused, in a query and its plans, an update, a delete and a merge, and so is an alias over it
  for more rows than fit. A condition on a blob column, such as `image is not null`, reads none of its bytes, and `count_rows`
  answers either, since it reads fewer rows at a time.
- **A merge holds the rows it is sent about five times**, so one of more than about a fifteenth of the memory limit is refused,
  whatever the size of a row.
- **Work that does not fit runs on the caller's own compute**, with the credential the catalog vends.
- **The budget is one request's.** Several heavy requests at once can still exceed a rows pod, and Kubernetes then ends it
  and every request it was answering. Permission checks, metadata and the commits of files a client wrote go on.
- **The commit of files a client wrote runs in the catalog's own pods**, and may take a third of their limit
  (`resources.catalog.limits.memory`): 8 bytes for each key it writes and 40 for each row it moves. At the default 640 MiB
  that is about 27.9 million keys or 5.59 million moved rows. A larger commit is refused 400 with `rows_that_fit`: commit
  fewer rows at a time, or raise that limit.

**What a caller sees when a rows pod is ended.** 503 code 17 where nothing can have been written or sending again is safe. A
read, a request that reached no rows pod and a write whose body had not been taken whole are told `Retry-After: 5`. A write
with an `Idempotency-Key` that was lost is told `Retry-After: 60`: the ended attempt holds its key that long, and the request
sent again earlier is refused 409. Any other write is answered 500 code 18: it may have landed, so read the table before
sending it again. So is a create with `mode=Overwrite`, even with a key: read the table, then send it under a new key. An
answer that had begun ends with its connection.

**Sizing the two.** The smallest limit, in steps of 128 MiB, under which a catalog process ended the request well three times
in a row (measured with 2 CPUs; a pod on the development estate rests about 60 MiB higher than the process measured):

| What it runs | Limit | Peak |
| --- | --- | --- |
| nothing (1 CPU) | 384 MiB | 278 MiB |
| 32 describes at once | 512 MiB (none smaller tried) | 291 MiB |
| one query answering 15 MiB (1 CPU) | 384 MiB | 292 MiB |
| eight such queries at once (1 CPU) | 512 MiB | 426 MiB |
| one insert of 64 MiB (1 CPU) | 640 MiB | 552 MiB |
| one insert of 128 MiB (1 CPU) | 896 MiB | 789 MiB |
| one insert of 256 MiB | 1408 MiB | 1299 MiB |
| two inserts of 256 MiB at once | 2304 MiB | 2262 MiB |
| those two and eight queries | 2560 MiB | 2541 MiB |
| an update of as many 1 MB rows as the limit admits (1 CPU) | 512 MiB | 471 MiB |

- **The rows pods** (`resources.catalogRows`) are filled by inserts. A rows pod admits `catalog.maxConcurrentWrites` of them
  at once (8), which together count for at most `catalog.maxConcurrentWriteBytes` (512 MiB). A write counts for its body as
  it is sent, or for what has arrived where it declares no length, and from just before its rows are unpacked for what they
  take unpacked and cast to the table's types, which is more for a compressed body or for rows a cast makes larger. Rows that
  share one value count for it once each. Beside its values a write counts 512 bytes for each column of each record batch,
  nested ones too, and 90 for each blob, a quarter more for the rows of a merge, and for JSON a quarter more than its text and
  what its costliest value holds. A write that would pass either limit is answered 429 with `Retry-After` and has changed
  nothing. One whose body sends nothing for 60 seconds is answered 408 and has changed nothing either, so a client that lost
  its network does not keep a place. In memory a write takes up to about four times what it counts for (measured with eight at once: 2.0 times for
  uncompressed creates, 1.1 for zstd ones, 2.6 to 3.6 for compressed inserts whose cast doubles them; one at a time over some
  fifty kinds of rows: at most 4.4). So the memory limit must hold 768 MiB, for the process with its caches full, plus 4 ×
  `catalog.maxConcurrentWriteBytes`: 2816 MiB at the defaults, under a limit of 3 GiB. The render refuses a smaller limit, one
  not in `Mi` or `Gi`, and a `maxConcurrentWriteBytes` below `catalog.maxBodyBytes`.
- **One JSON value is taken by what is in it more than by its length.** To store it Lance builds every object, array and
  element in memory, up to 560 bytes for each byte of text (`[{},{},…]`, pylance 15.0.0), so a value counts for each of them
  beside twice its text. One that counts for more than `catalog.maxBodyBytes` is refused 400: at the defaults one of more than
  about 500,000 objects, 1 million arrays, 3 million numbers or 128 MiB of text. Split it over rows, or keep it as text.
- **The catalog's own pods** (`resources.catalog`) are filled by their caches, which take up to 40 % of the limit
  (`catalog.lanceCache`) and reach their full size from 960 MiB.
- **More replicas of either** need more database connections: § 9.

## 2 · What git declares: the estate in the chart, the tenants as resources

An estate is declared in git in two parts (ADR 0235), so an install from git holds its tenants with no call to any
door. Argo CD applies both: the lakehouse's chart and the tenant resources.

**The estate, in the chart.** The chart renders the estate's own grants into the ConfigMap
`<release>-catalog-declaration` (key `declaration.json`), which the catalog mounts as a volume at
`/etc/sjobod/declaration` (`LANCE_DECLARATION_FILE`), so a change reaches a running pod with no roll: `admins`, from
`auth.bootstrapAdmin` (`admin` on `estate:sjobod` and `owner` of the estate's own warehouse, `warehouse:lance_catalog`),
and `roles`, the machine roles the release's services hold on the estate root (`lance.fgaEstateRoles`), the Sjöbod
operator's `operator` among them where `operator.enabled` names its ServiceAccount, and its `lock_operator` where
`operator.declaresLocks` is on too. Changing `auth.bootstrapAdmin` moves
both tuples to the new principal at the next tick, and the audit trail names each revoke and grant
(`access_tuple_delete`, `access_tuple_write`, subject `system:declaration`). No hook writes OpenFGA.

**The tick.** The catalog's fixed timer `catalog-declaration-converge` (`catalog.declarationConverge.periodSeconds`,
every 60 s by default) runs in every replica and one replica claims each window on the catalog's database
(`catalog.services.timer_windows`); that replica reads the mounted file and writes the grants it asks for, and takes
from the release's own accounts each machine role on the root git stopped declaring
(`catalog/api/declaration_converge.py`). `operator`, `lock_operator`, `reclaimer` and `reconciler` on the root it takes from
every holder the file does not name, with the alarm `LockChangedOutsideItsDoors`. A grant it writes is recorded as a row of `sjobod.declared_grants`
(`source = 'converge'`) before its tuple, and only a recorded tuple is revoked once git stops declaring it, so a grant
made at a door is never taken. The estate's administrator moves only once the successor holds both rungs. A file that
cannot be read as a declaration converges nothing and releases nothing.

**Accounts held to a permit.** `auth.permitOnly` lists machine accounts that act only under a
[permit](getting-started/agents.md) (ADR 0244). The
catalog refuses every request of such an account that presents none with 403, whatever it was granted. Only the
doors that read, insert and merge-insert accept a permit, so an account named there can make no table, change no schema
and drop nothing. The list is in the same file and is read at each request of a machine account, so a change holds once
the kubelet has refreshed the file, with no restart. While the file cannot be read, every machine account is answered 503, maintenance's and the
operator's among them, and the catalog logs `declaration_unreadable`; people are not affected.

**The tenants, as resources.** Projects, warehouses, a project's roles and grants on a project, warehouse or namespace
are lakehouse resources (`sjobod.dev/v1alpha1`: `LakehouseProject`, `LakehouseWarehouse`, `LakehouseRole`,
`LakehouseGrant`), applied to the namespaces the Sjöbod operator watches. A project's locks are resources too
(`LakehouseLock`, § 12). The operator is its own release
(`operator/charts/sjobod-operator-crds`, then `operator/charts/sjobod-operator`, ADR 0235) and reaches the catalog only
through its doors, as the declaring identity (below); each resource reads `Ready` once the catalog holds what it
declares. A lakehouse installed with no operator holds no tenant until a door makes one. Namespaces, tables and
people's grants other than a project's admins stay with their doors.

A first tenant, a project administered by one person and its warehouse on a bucket of its own, applied beside the
operator's release:

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseProject
metadata: {name: research, namespace: <a namespace the operator watches>}
spec:
  id: research
  admins: ["<idp-id>~<user id>"]
  maintenancePolicy: {retentionDays: 30}
---
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseWarehouse
metadata: {name: research, namespace: <the same namespace>}
spec:
  projectRef: {name: research}
  id: research
  bucket: research
  active: true
  managedAccess: true
  deleteProfile: {mode: soft, graceDays: 7}
```

`maintenancePolicy` is the policy of every table of the project that has none of its own and none on a namespace, with the
fields of the catalog's policy door. The operator sets it before the project reports `Ready`, and a warehouse waits for its
project's `Ready`, so the first table already stands under it. `managedAccess: true` takes the right to grant from the
owners of the warehouse and of what is in it; a holder of `manage_grants` and the project's admins keep it. Leaving either
out is a statement too: the project has no policy of its own (the estate's defaults apply) and the warehouse no managed
access, and the operator removes what was set earlier, a policy somebody set by hand before the project was declared
included.

The operator's release lists, per watched namespace, the ids its resources may declare
(`watchNamespaces: {<namespace>: {projects: ["research", "team-a-*"], warehouses: [...]}}`, each an exact id or a prefix
ending in `*`; the release's own namespace may declare any id unless it is listed). A resource naming an id outside its
namespace's list reports `Ready=False` reason `Conflict` and the operator calls no door for it (ADR 0235).
`kubectl wait --for=condition=Ready -f <file>` returns once both stand, marked `managed_by: git`. A project or warehouse
that already stands is taken over only with `adopt: true` on its resource, and is otherwise refused and left as it
stood. A grant to a pipeline's ServiceAccount is a `LakehouseGrant` (`target: {warehouseRef: {name: research}}`,
`relation: writer`, `principal: kubernetes~system:serviceaccount:<namespace>:<name>`). `make k3s-tenants` applies the
development estate's own files under `deploy/tenants/`.

**Before an id leaves `watchNamespaces`, delete its resources.** Deleting one whose id is no longer listed releases, deletes and
revokes nothing, whatever its `deletionPolicy`: the project, warehouse or role stays as it is and stays git's, so its doors go on
refusing everybody else, and a grant goes on holding. A role goes by its project, and a grant by its project and its warehouse. So
delete the resources first and wait until they are gone, then take the id or the namespace off the list. Where it is too late, declare
the same again from a namespace that is listed for it, which takes it over without `adopt`, and delete that resource if it is to end.
A namespace that is taken off whole is not read any more, so a resource deleted there stays on its `sjobod.dev/...` finalizer
until the namespace is listed again, with empty lists if it may declare nothing.

**`managed_by: git` and the lock.** Each declared project, warehouse and role carries `managed_by: git` on its record. A
door asked to change what git declares of it answers 403 code 15 naming the declaration, audited as a denial with reason
`managed_by_git`:

- for a warehouse: a re-`POST /management/v1/warehouses` of its id, `deactivate`, `activate`, `protection`,
  `managed-access/set`, `DELETE` and `release`;
- for a project: a plain re-`POST /management/v1/projects` of its id, `protection`, `policy/set`, `policy/delete`,
  `DELETE` and `release`;
- for a role: its `assignees`, `owners`, `description`, `DELETE` and `release`
  (`POST /management/v1/projects/{id}/roles/{role_id}/release`), for an owner of the role too.

The lock is asked after the door's own authorization, so only a caller who could otherwise make the change learns that
git owns it, and it holds on a stack that authenticates nobody. Reading a declared role and granting to it stay with
their doors, and so do the grants, namespaces and tables beneath a declared object.

These doors admit one caller past the lock: the account holding `operator` on the estate root (the Sjöbod operator's
ServiceAccount, declared with the chart's `operator.enabled`). The estate's administrator does not hold that role. The
account makes an object as git's with `managed_by: "git"` on the create, takes over one that stands with `adopt: true`
(refused 409 without it, the object left as it stood), reads one git declares, and releases one at its `release` door.

A declared warehouse:

- is marked only once the catalog has established it to the end (its record, its row in its own catalog, its grants), so
  one whose establish failed part-way is not locked, and the operator's next reconcile establishes it again;
- gives the account that made it no grant: the project's admins own it through the project;
- is deleted only when it is empty and unprotected. `cascade`, `purge_bucket` and `force` are refused 400, as `force` is
  on a declared project, and a warehouse whose trash still holds a dropped table is refused 409 naming it. A bucket the
  delete keeps is left to the project's admin to purge, and comes back as git's only with `adopt: true`;
- is still released when its delete started and stopped, and its project's admin then finishes the delete.

A declared role:

- is made in a project git declares, or refused 409 code 2, and is made with no owner. One adopted keeps whoever is in
  it and the owners it had, who fill nothing until it is released;
- is answered 200 as it stands when git already declares a role of that name, with the description the create names or
  none. 409 code 14 means the role changed while it was claimed: send the create again;
- holds only people and declared roles. Another role as its assignee is refused 400, and an adopt of a role holding one
  409 code 2;
- is released, as its project is, only once no declared role is held by it (409, the roles in `holds`);
- ends with its declared project.

The account may not put itself in a role, fills a role that administers a project on `can_declare_grants`, and is
refused, like anyone, removing the last person a project's `admin` reaches (409 code 14).

**A warehouse's bucket** carries its mark, the tag `sjobod.warehouse=<warehouse id>`, which the catalog writes on a
bucket it makes. A create over a bucket that already stands is admitted only on that mark, and a bucket marked for
another warehouse is refused 409 whatever the create says.

- A platform that makes its own buckets sets the tag when it makes one, and the declared warehouse takes the bucket with
  no step by hand.
- A bucket that `vending.externalBlobBases` names, or in which a table has a base outside every warehouse, backs no new
  warehouse: the create is refused 400 code 13, also with `adopt_bucket` or from git, and a `LakehouseWarehouse` then
  reads `Ready=False`, reason `Refused`, with the catalog's answer. The answer does not say whose base it is. The
  catalog's log does, in `warehouse_refused_bucket_of_bases`, with ten bases and ten tables at most. Name another bucket,
  or free this one: take the base out of `vending.externalBlobBases`, and drop the tables with `purge=true`. The
  operator asks again at its next recheck.
- A table whose external blob base comes to lie in a warehouse's bucket all the same, as when both are made at once, is
  refused 409 code 19 at every door that reads it, writes it or gives a key for it. Make the table again with its files
  in another bucket.
- A bucket without the tag is taken over only by a create with `adopt_bucket: true`, which asks `can_adopt_bucket` on
  the estate root and writes the mark. The operator's resource carries no such field, so the estate's administrator
  adopts the bucket once before git declares the warehouse.
- A create the storage probe refuses takes its mark off the bucket it adopted and keeps the bucket's other tags. Where
  the store does not take that, the catalog logs `warehouse_bucket_not_given_back` and the tag is yours to remove.
- A platform store must honour bucket tagging, and its copy of the catalog's canned policy must hold
  `s3:GetBucketTagging` and `s3:PutBucketTagging`. It must also hold `s3:ListBucketVersions` and
  `s3:DeleteObjectVersion`, or a warehouse delete with `purge_bucket=true` is refused on a bucket that keeps versions,
  with the bucket still standing.
- A bucket whose default encryption is a customer-managed KMS key works only when `vending.encryption` names that key: a
  vended session may use no other, so its reads and writes there are refused. The one value serves every warehouse of
  the estate.

**Removal from git.** The operator releases an object when its resource is deleted under `deletionPolicy: Retain` (the
default), at the object's release door: its `managed_by` clears, its data and records stay, and its doors change it
again. While the estate declaration names no declaring identity (`operator.enabled: false`), the catalog's tick releases
every marked project, warehouse and role to its doors.

**Locks are a right of their own.** The operator declares locks and lock managers only with the chart's
`operator.declaresLocks: true` (default `false`, and it needs `operator.enabled`), which gives its account the estate role
`lock_operator`. Turn it on only where git is to keep locks: whoever can change those resources can make themselves a lock
manager and let themselves past a lock. With `operator` alone:

- each of its requests that declares a lock, a place, a lock manager or a clearance is refused with 403;
- the locks that git declared earlier pass to the project's lock managers at the next tick, within about a minute. All of them
  go on standing, and nobody is let in or taken away;
- nobody can change which locks a project expects while git declares the project, since that takes both rights. Turn
  `declaresLocks` on, or release the project.

`POST /management/v1/projects/{id}/locks/{name}/release` does the same for one lock, for the operator alone.

**Taking an estate down.** Delete the tenant resources first and wait until none is left (`kubectl delete -f <tenant
files>` returns then), next `helm uninstall sjobod-operator`, then the lakehouse (`helm uninstall sjobod`), and last the five
`sjobod.dev` resource definitions, which `helm uninstall sjobod-operator-crds` keeps: `kubectl delete crd` removes them with
any resource of theirs still standing. With the operator gone first, a deleted resource and its namespace stay
`Terminating` on a `sjobod.dev/...` finalizer and nothing reports why. With the lakehouse gone first they stay so too,
while the operator asks a catalog that does not answer: a deleted resource reads `Ready=False` reason
`CatalogUnreachable`. One that is not deleted keeps the `Ready` the catalog last answered, and its `CatalogAnswered`
condition reads `False`. Installing the missing part again lets both finish, within one `recheckSeconds`. A deleted project waits for the
warehouse, role and grant resources that name it, and a deleted warehouse or role for the grants that do: until those are deleted too it
reads `Ready=False` reason `DependentsRemain`, naming them.

**Deleting one tenant's namespace.** The operator holds its rights in a watched namespace through a Role and RoleBinding
its chart renders there (`sjobod-operator`), and no right across the cluster. Deleting the namespace deletes those two with
everything else, in no set order, so a tenant resource may be left on its `sjobod.dev/...` finalizer with an operator that
may no longer read it. Take the tenant down in this order:

1. Delete the resources and wait until none is left:
   `kubectl -n <namespace> delete lakehouselocks,lakehousegrants,lakehouseroles,lakehousewarehouses,lakehouseprojects --all`. The command
   returns once each is released; the order among them is the operator's to keep.
2. Take the namespace out of the operator's `watchNamespaces` and `lockNamespaces` and upgrade its release. An operator that starts while it
   still watches a namespace without its Role cannot read it, and never becomes ready.
3. Delete the namespace.

Where the namespace was deleted first and stays `Terminating`, the Role cannot be made again: the API server refuses every
create in a namespace being deleted. Give the operator the same rights across the cluster until it has finished, from the
Role of a namespace it still watches (its release's own, say), then take them back:

```sh
kubectl -n <release namespace> get role sjobod-operator -o json \
  | jq '{apiVersion, kind: "ClusterRole", metadata: {name: "sjobod-operator-finishing"}, rules}' | kubectl apply -f -
kubectl create clusterrolebinding sjobod-operator-finishing --clusterrole=sjobod-operator-finishing \
  --serviceaccount=<release namespace>:sjobod-operator
kubectl wait --for=delete namespace/<namespace> --timeout=15m
kubectl delete clusterrolebinding,clusterrole sjobod-operator-finishing
```

The operator tries each resource again within its `recheckSeconds`, so nothing is restarted. Do not remove the finalizers
by hand: the namespace goes, and whatever the operator had not released yet, the project at least, stays marked as git's
with no resource left to release it, so its doors refuse everyone until a resource declares it again.

**Grants the declaring identity makes.** The identity hands out a rung on a project, a warehouse or a namespace at the
object's own grant door (`POST .../access/grant` and `.../access/revoke`, and a project's `PUT`/`DELETE .../members`),
admitted on `can_declare_grants` on the estate root in place of the object's own grant rung; a table's rungs and the estate's own warehouse, with every name in it, are not its to hand out on, and it may not name itself (403 code 15). Every rung it asks for is recorded in
`sjobod.declared_grants` under `source = 'identity'`, so `access/declared` lists it and the identity stops asking for it:
one the store lacked with `written = true`, before its tuple is written, and one somebody already held, granted at a
door, with `written = false`, left as it stands. Its revoke removes a tuple it wrote; of a rung it found it drops the
record and leaves the tuple, and it answers 200 for either and for a rung it never asked for, changing nothing, so a
grant made at a door outlives every declaration of the same shape. Its revoke on a namespace reaches the one that stands
and each one in the trash that it recorded the rung on under that name, so an undrop brings back no rung git took away. The catalog's own tick reads only the rows it wrote
(`source = 'converge'`, on the estate's own objects) and revokes none of the identity's. A project's or a warehouse's delete removes the identity's
records on it with its row. A namespace that does not exist is answered 404 code 1. The last-administrator rule refuses
the identity's revoke of a project's `admin` as it refuses anyone's (409 code 14). A rung the identity recorded that
anyone else revokes at a grant door loses its record with its tuple, so the same rung granted again at a door is the
door's and the identity's revoke leaves it. Where the store did not answer a grant's write, or the tuple was removed by
the raw tuple door or an offboarding, the record stays, and the identity's next grant of the rung writes it; a rung of
that shape granted at a door in between is taken back by the identity's revoke.

The role itself is git's alone: the raw tuple door refuses a write of `operator` on the estate root (403 code 15), so
no estate admin can make a declaring identity git does not name, and the offboarding door refuses an account the
mounted declaration names (400 code 13), whose role the converge would write back. Every tick takes `operator` on the
root from each holder the declaration does not name, a user or a role's assignees alike, and announces each revoke as
any of its revokes; no holder is reviewed or removed by hand. `lock_operator` and maintenance's `reclaimer` and `reconciler` are
held the same way.

`maintenance` on a warehouse, which opens the files under every lock, belongs to the accounts of `LANCE_FGA_MAINTAINERS`. The
raw tuple door refuses a write of it (403 code 15). Every five minutes the lock repair takes it from each other holder on every
warehouse and raises the alarm, but leaves the release's own accounts (`LANCE_OWN_ACCOUNTS`) to the start of a pod, so that two
releases in the middle of a rollout do not undo each other's grants.

**Tuples a model change leaves behind are the catalog's to remove.** A model change that rewrites or removes tuples
ships a tuple migration (`lakehouse/governed/auth/tuple_migrations.py`; the model's `CHANGELOG.md` names each under
`Tuples:`). The catalog's boot runs every migration the store does not record, after it publishes its image's model and
before it serves, one replica at a time, and records each on the estate root once it has run to its end. There is no
step to take at a door. A migration that fails leaves no record and ends the boot, which the next start runs again.

The log says what ran: `openfga_tuple_migration_ran` for each migration (`migration`, `model_change`, `changed`), and
`openfga_tuple_migrations_current` at every boot (`ran`, `already_recorded`). `openfga_tuple_migration_step_skipped`
(WARNING) names a `step` the boot could not take, and leaves that migration and those after it (`waiting`) to a later
boot: `2026-12-03-lineage-account-leaves` takes `decider` from the release's former account `<release>-sa-lineage`,
which the catalog names from its own account, so `<release>-sa-catalog` must stand in its `LANCE_OWN_ACCOUNTS`. The
records are read at the tuple door, which refuses to write or delete one:

```sh
curl -sS -H "Authorization: Bearer $TOKEN" \
  "$EDGE/api/catalog/management/v1/access/tuples?object=estate:sjobod"
```

Each migration the store has run is a `tuple_migration:<id>` user on the relation `tuple_migration`.

**The drift report's grant census is bounded by time.** Maintenance's hourly audit reads the store's grants through the
catalog (`GET /management/v1/grants/census`), which pages the whole store within `catalog.requestDeadlineSeconds` (300 s
by default). A page of 100 tuples took 5.5 ms on the development store, so the bound is about 54,000 pages. A store the
catalog cannot read to its last page in that time is answered 503 (code 17), and:

- the catalog logs `openfga_census_deadline_passed` (ERROR), and maintenance `reconcile_source_unavailable` with source
  `fga:tuples`. No alert fires on it: read those log lines;
- maintenance's `reconcile_report` lists the eight categories built on the census as unavailable (`ghost_projects`,
  `ghost_warehouses`, `unreferenced_projects`, `untenanted_warehouses`, `ghost_tables`, `ghost_namespaces`,
  `ungoverned_tables`, `unlinked_objects`), and their `maintenance_drift_items` series keep the last count;
- the expired-trash purge waits, as it does whenever a category other than `ghost_namespaces`, `unlinked_objects` and
  `untenanted_warehouses` is unavailable.

Raising `catalog.requestDeadlineSeconds` moves the bound, and with it maintenance's wait for the answer.

**A warehouse that lost its link to its project** is named under `untenanted_warehouses`: OpenFGA lacks its `project`
tuple, so the project's rungs do not reach it, or the project's `child` tuple that names it, so whoever sees only
something in the warehouse does not see the project. `POST /management/v1/grants/tenancy/rebuild` writes what is
missing.

**A table or namespace that lost its link to its container** is named under `unlinked_objects`: OpenFGA lacks its
`parent` tuple, or the container's `child` tuple that names it, so the container's readers cannot read it. With
`maintenance.driftRepair` on and `maintenance.driftRepairDryRun` off, the audit has the catalog write the missing tuples
back (`POST /management/v1/grants/links/rebuild`), and `drift_repair_result` lists them under `linked`. The catalog
judges each object again as it writes, and says why it left one (`kept_by_the_catalog`). An object whose `parent` tuple
names another container than its name does (`linked_elsewhere`), alone or beside the right one, lets that container's
readers in. It is reported and never asked for: find out from the audit trail which is right, then correct the tuple.

A table that holds no tuple at all is under `ungoverned_tables` instead, and the same repair writes its link back, so its
container's readers read it again. A grant made on the table itself, its owner's included, is not restored: make it
again. A table without a uuid is only reported. Neither finding holds up the trash purge.

**Why a link repair cannot race another request.** The catalog locks each object's row, judges the object again, and
writes the tuples before it lets the row go. Every request that moves or ends an object writes its row, and after that
reads, or reads again, the tuples it moves or revokes. So it either came first, and the row says so, or it waits for the
row and then finds the tuples written.

A table is judged on its row, and one that has none is refused:

- A create, declare or register owes its step on the row until the tuples are written or, when it is undone, until the row
  goes. A table that owes a step is refused.
- A rename owes its step from before it moves the `parent` tuple until it has written the `child` tuple on the
  destination. The row's revision tells a finished rename from none.
- A drop, a cascade, a deregister and a warehouse's delete mark the table before they take its name away, and revoke its
  tuples afterwards. An undrop moves the revision too. While a table's row is unchanged its namespace also stands: a drop
  of the namespace alone is refused, and a cascade marks the table first.
- The catalog's timer acts only on a row that owes a step.

A namespace is never renamed and may have no row to lock, so the repair claims it first, as the ghosts' repair does. The
claim is committed by itself, since a delete that finds no row waits for nobody:

- A drop into the trash, an undrop and another repair are refused by the claim, or refuse it.
- A final drop, its cascade and a warehouse's delete take a namespace out of its index, delete the `child` tuple of the
  topmost one, delete each one's row, and then read its tuples again and revoke them. They delete a row whatever it holds,
  so the repair looks the namespace up in its index once it holds the row, and refuses one that has left. A repair that
  found it there may write the `child` tuple back after it was deleted. It still holds the row then, so the delete of the
  row waits for it, and the read that follows finds both tuples.
- The repair also keeps off the fence a drop raises, on the namespace and all above it. A warehouse's delete raises none,
  and the lookup and the row alone decide against it.
- A create writes its `child` tuple last, once the index names the namespace. The repair may write the same one before it.
  A create that is undone raises the fence, takes the namespace out of its index, and then revokes.

**Reading whether it converged.** A tenant resource says so itself: its `Ready` condition is true once the catalog holds
what it declares, and otherwise names the reason and the catalog's own refusal (`kubectl get lakehouseprojects,lakehousewarehouses,lakehouseroles,lakehousegrants,lakehouselocks -A`,
then `kubectl describe` the one that is not Ready). Its `CatalogAnswered` condition says whether the catalog answered when
the operator last asked: while it is `False`, `Ready` is what the catalog said before. A resource that failed is tried
again after a wait that grows to `recheckSeconds` (300 by default) and no further. From outside:

- the operator's gauge `sjobod.operator.resources` counts the resources by `sjobod.operator.kind` and `sjobod.operator.ready`,
  and the alert `LakehouseResourcesNotReady` fires on a kind that has held one not Ready for 15 minutes. The replica holding
  the lease reports it, so with no operator running there is no series and no alert;
- each reconcile is one trace of the operator's: the span `reconcile <Kind>`, with the resource in `k8s.namespace.name` and
  `sjobod.operator.resource.name`, and beneath it the catalog calls it made. One that failed has the status `ERROR` and names
  what failed in `error.type` (`CatalogUnavailable`, `Conflict`, …);
- Argo CD calls a resource of a kind it does not know Healthy. `deploy/argocd/lakehouse-health.yaml` teaches it the five
  kinds, and the platform merges it into its `argocd-cm`
  (`kubectl -n argocd patch configmap argocd-cm --type merge --patch-file deploy/argocd/lakehouse-health.yaml`, or the same
  file as a Kustomize patch). `Healthy` is `Ready` for the current generation; `Degraded` a refusal, a conflict or an
  operator without its role on the estate; `Progressing` everything that may still finish by itself: a resource not reported on yet, one waiting for
  another, a catalog that does not answer.

The estate's own grants have no resource; read the catalog:

- the log line `declaration_converged` (logged when a tick changed something or failed), whose `grants_written`,
  `grants_revoked`, `released` and `failed` say what it did; `declaration_converge_failed` (WARNING)
  for each object a tick could not converge, and `declaration_unreadable` (ERROR) for a file it could not read;
- the counter `catalog.declaration_converge.failed`, labelled `lance.catalog.step` with the kind of step that failed,
  which `CatalogDeclarationNotConverging` reads; the log line names the object;
- `managed_by` on `GET /management/v1/projects/{id}` and `GET /management/v1/warehouses/{id}` (`"git"`, or `"self"` for one its own doors manage), which
  the console shows as "Declared in git".

**The operator keeps no state of its own.** A resource is intent, never a copy of what the catalog or OpenFGA holds. The
object store's policies, the bus permissions and the signing pairs are no resources of the operator: the chart's Jobs
and seed provision them in development, and the platform in production.

## 3 · Optional: NACK for the streams

The stream Job declares every stream and durable consumer (§ 7), converges each to its declared config on every
reconcile and retires the consumers git no longer declares. The NATS operator's (NACK's) `Stream` and `Consumer`
resources could replace it. That would be the platform's operator, and each resource would have to set `preventDelete`,
because NACK otherwise deletes a stream when its resource is deleted.

## 4 · Does Lance need an operator story?

No. Lance is a format and libraries: its control plane is the manifest on the object store. The lakehouse needs no
workflow engine either ([ADR 0154](adr/0154-the-lakehouse-runs-no-ingest-and-no-workflow-engine.md)).

Version expiry, the trash purge, the orphan scan, the drift report and the due list are `services/maintenance`'s: one
pass per table on a NATS work queue, held after each commit and at least every `maintenance.queue.recheckHours`, plus
the hourly audit and the daily scan (ADR 0198). Compaction and index builds are a bring-your-own job's (ADR 0162), which
runs what the due list names ([MAINTENANCE-JOBS.md](MAINTENANCE-JOBS.md)).

## 5 · Secrets: what a restart of the store does

The development store keeps its contents **in memory**: it is the openbao fixture, not for production. Its seed runs
beside the server and seeds an in-place restart again (§ 6), so a bare pod restart needs no release. Each service logs
in to the store itself before it serves, asks again for about two minutes, and then fails its start naming its role, so
an empty or unreachable store shows as a start that failed on its login.

In production the store is the platform's Vault or OpenBao, whose operator owns unsealing, durability and rotation. What
it must hold: [architecture/deployment.md](architecture/deployment.md), *Prerequisite in production: the secret store*.

## 6 · Event signing keys: provisioning, rotation and loss

Every signing identity (the catalog and maintenance) signs the lineage it emits with its own Ed25519 key. The store
holds two secrets per identity, named by its key, which is the signer's ServiceAccount name (`lance.signingKeys`):

- `signing-public-<key>`, field `keys`: its public NKEYs, comma-separated, current first, at most one previous;
- `signing-key-<key>`, field `seed`: its NKEY user seed.

A signer is Ready only while the public key of its own seed is in its list, so the list is always written before the
seed it belongs to. Each service logs in as its own ServiceAccount, and its role's policy reads what its own app needs
and no other app's signing key.

**The dev OpenBao (`openbao.enabled`) needs nothing from you.** Its `mint` init container generates a candidate
pair per identity on a memory volume the server never mounts, and its `seed` container chooses one pair per identity
(the kept copy, else the store behind the Service, else the candidate), keeps it, and writes the list first. A
rollout therefore carries every pair over; an in-place restart of either container writes the same pair again.

**The platform's store mints nothing.** The render refuses it until its operator has written both secrets of each
identity (`nk -gen user -pubout` prints a pair; [RUNBOOK-prod-install.md](runbooks/RUNBOOK-prod-install.md) step 3.2)
and `signing.provisioned=true` attests it. Until the keys exist no signer is Ready and none emits.

**Rotation, at most once per 7 days** (the bus keeps 168 h and a retired key must stay listed until nothing signed with
it remains to verify). On the dev OpenBao, with its pod Ready (2/2) and not recently restarted, because the replacement
carries a pair over only from an outgoing pod that is serving a seeded store:

```
kubectl exec deploy/sjobod-openbao -c seed -- bao kv metadata delete secret/signing-key-<key>
kubectl rollout restart deploy/sjobod-openbao
```

The seed in the replacement pod finds the list without its key, mints, prepends the new public key and keeps one
previous. A replacement pod starts with an empty kept copy, so the old key is not written back (an in-place restart of
the `seed` container would write it back from `/tmp/seed/signing-key-<key>`).

**The command is the metadata delete, never a soft `bao kv delete`.** After a soft delete the seed takes the store for
unreadable, so the replacement pod never becomes Ready and the rollout wedges (the outgoing pod keeps serving,
`maxUnavailable: 0`).

Rotation on the platform's store has no written procedure yet. The rule stands: the list before the seed, at most once
per 7 days, one previous key kept. The signer re-resolves its key within 5 minutes and heals in place, and the retired
key leaves the list at the next rotation.

**Loss.** A dev OpenBao replacement with no outgoing pod to carry from (a deleted pod, a drained node) mints every
identity afresh and the old public keys go with the old store. The seed does so only when the headless Service
`sjobod-openbao-pods` lists its own pod alone. While another pod of the store is listed and the Service does not answer, the
seed stops with `cannot read secret/<name> behind the Service` and the addresses it found, and tries again: bring the listed
pod back, or, when its node is lost for good, delete that pod with `--force` so that it leaves the list. Events
signed before the loss are refused once enforcement is on (acked and counted); every signer re-resolves within 5 minutes
once the store admits its login again.

**Every replacement invalidates every store token, a surge one included.** The store's tokens live in memory with it.
Each service has its token ask the store about itself every 15 s (`auth/token/lookup-self`, which the rendered policy
grants). A replacement answers `403 permission denied`, and the service logs `secret_store_token_dropped` and logs in
again, within one pass of the replacement admitting the login. Until then a read that reaches the store is refused and
logged `secret_store_read_failed`, and readiness reports `secret-store: unavailable` as `degraded`, which keeps the pod
in rotation. The store's replacement alone restarts no pod.

During a surge two stores answer at the Service's address, and each refuses the other's tokens. A service whose new
token the other store refuses logs `secret_store_token_cannot_ask_about_itself` once and logs in again at its next pass.
A role whose policy lost the `auth/token/lookup-self` grant logs the same line. Each further login the store refuses in
turn waits twice the passes the last did (1, 3, 7, then 15, four minutes), and the store's first answer ends that. A
replacement that mints a new bus root still needs the NATS pods restarted and the stream Job run again (§ 7).

**Reading it back.** Logged in to the store as an app's own account and role (a token from
`kubectl create token <release>-sa-<app> --audience sjobod-openbao`, presented at `auth/kubernetes/login` as
`<release>-<app>`), `signing-key-<its key>` reads with a `seed` field, every other identity's key is refused 403, and
`signing-public-<key>` reads for that signer and for every verifier.

## 7 · Bus users: a session per pod, no stored credential

The NATS bus is a prerequisite Sjöbod never installs; development runs it from `deploy/fixtures/nats` (release `nats`,
Service `sjobod-nats`). It runs in operator mode, and each connection may publish and subscribe only what its user's row
of `nats.auth.users` (values.yaml) grants. There is one user per connection a service opens:

- `catalog` publishes and takes its deliveries;
- `maintenance-worker` works the queue, pulls the write-event lane, and publishes its own tasks and schedules but no
  event: maintenance's events are rows the catalog's relay publishes;
- `admin` is the stream Job, and `monitor` is nats-box, read-only: stream and consumer state, no messages.

Each service's replies arrive under `_INBOX_<user>`, a prefix the table grants to that user alone. A service that pulls
binds to the durable consumer the stream Job declares for it, and no service may create, edit or delete one. A grant
only a flag's call site uses sits under `nats.auth.flagged` and is issued only while that flag is on.

**A session user holds no credential.** A row with a ServiceAccount is a session user, and no `nats-user-<user>` secret
exists for it. The lakehouse's own rows take theirs from the chart (`catalog` -> `<release>-sa-catalog`,
`maintenance-worker` -> `<release>-sa-maintenance`, `admin` -> `<release>-sa-jobs`), and a row supplied by values names
its own with `serviceAccount` (a ServiceAccount of the release's namespace, never one the lakehouse renders or
`default`). Its pod projects the ServiceAccount token for the audience `nats.auth.audience` (default `sjobod-bus`, 600
s, at `/var/run/secrets/sjobod/identity/<audience>/token`, `lance.busIdentity`) and presents it as the connection's
token, under the user's name, over TLS. The bus hands the connection to its signer, which checks the token with a
TokenReview for that audience and answers with a session as that user that ends within `nats.auth.sessionSeconds`
(default 300, at least 60 and below 600), signed by that user's scoped signing key; the bus enforces the key's scope,
which is the user's row. The client asks for a new session shortly before the old one ends, on the same connection. The
pod is given `SJOBOD_BUS_URL`, `SJOBOD_BUS_USER`, `SJOBOD_BUS_TOKEN_FILE`, `SJOBOD_BUS_SESSION_SECONDS` and, with
`nats.ca.configMap`, `SJOBOD_BUS_CA_FILE` (`lance.busEnv`). The stream Job runs `nats` with `NATS_TOKEN` read from the
projected token file on every call and `--connection-name admin`.

**While the signer is away**, a session works on until it ends, and no pod can open or renew one. The pods connect by
themselves within seconds of the signer's return, and what the catalog had to announce meanwhile waits as rows it owes the
bus. **To replace the key a user's sessions are signed with**, add the new scoped key, have the signer use it, and remove
the old one `sessionSeconds` later: removing a key ends every session it signed. **To cut one service off at once**, remove
its scoped key; every new connection as that user is then refused too.

**The signer's table.** The chart renders every session user's ServiceAccount, publish and subscribe lists, with the
audience and `sessionSeconds`, as ConfigMap `<release>-nats-permissions` (key `permissions.json`,
`templates/nats-permissions.yaml`) in every mode. The signer picks the user whose ServiceAccount equals the token's and
whose name equals the connection's name, and refuses a connection whose name matches none.

**A static user is a row with no ServiceAccount** (`monitor`, `object-store`, a client's row without `serviceAccount`):
its credential is `nats-user-<user>` in the store (fields `jwt`, `seed`), read by a development fixture (nats-box's
`monitor` and the object store's `object-store` creds are files written by ExternalSecrets) or by a client under its own
store login (`openbao.externalReaders`). No lakehouse pod is one.

**TLS is required on a real deployment.** Each pod's token crosses in `CONNECT`, so a render on a real deployment
refuses a `nats.url` whose scheme is not `tls://` (`templates/prod-credentials.yaml`). `nats.ca.configMap` (key
`nats.ca.key`, default `ca.crt`) names a ConfigMap of the release's namespace holding the CA the bus's certificate
chains to; it is mounted read-only into every session user's pod. Empty means the system trust store. A running pod
takes a new CA from the ConfigMap by itself, once its connection has failed against it: the maintenance worker at its next
attempt, the catalog when its client has used up its attempts and it opens another. The CA before stays trusted in the
worker until its process ends and in the catalog for as long as its client lives, session renewals included, so restart
both after withdrawing a CA.

**A `tls://` server takes the TLS handshake before its greeting** (nats-server `tls { handshake_first: true }`, or
`auto` to serve clients of both kinds; the NATS fixture sets `auto`). Every client of the release opens with the
handshake, because the greeting crosses unencrypted, where anyone on the path can write it. Against a server that greets
first the handshake fails and no token is sent: the pods stay unconnected, and the catalog says `bus_not_connected`.

**Production: the platform runs NATS, its TLS, its signer and its store; Sjöbod owns no trust root.** Name the bus in
`nats.url` (`tls://`), its CA in `nats.ca`, and have the signer read ConfigMap `<release>-nats-permissions`: for every
session user it admits a token of that ServiceAccount for the audience, only under that user's name, with a session of
at most `sessionSeconds` signed by a signing key scoped to the user's row; a changed row changes that key's scope.
Create `nats-user-<user>` for each static user the table lists, signed by the bus's operator. Then
`--set nats.auth.provisioned=true`. Until then a render naming the platform's store (openbao.enabled=false) fails and
names every session user and static user it needs. The server's own config, operator and route credential are the
platform's.

**The dev OpenBao mints the fixture bus's trust root.** It writes `nats-server` (operator, system account,
`resolver_preload`, the `default_sentinel`), `nats-route` and `nats-callout`, which the fixture's ExternalSecrets read
into the server's config and the stand-in signer through Sjöbod's SecretStore. The trust root `nats-root` holds the
operator, the SYS, APP and AUTH accounts and their keys. What the seed converges in them:
[openbao-seed.yaml](chart/templates/openbao-seed.yaml.md). A replacement with no outgoing pod mints a new root: a server
in operator mode then refuses every client until the NATS pods restart onto the new `nats-server`, and that restart
starts an empty JetStream. After any non-surge OpenBao replacement, restart the NATS pods (the signer reads its keys
from `nats-callout` through its own ExternalSecret) and rerun the stream Job; each service's own connection opens again
by itself.

**The dev estate runs the bus like a platform's.** `make k3s-up` installs the NATS fixture with `nats.auth.server=true`
(`k3s-fixtures` in the Makefile): operator mode, TLS on the client port from a CA and certificate the fixture makes once
and keeps (Secret `sjobod-nats-tls`; the CA alone in ConfigMap `sjobod-nats-ca`, which `deploy/values-local.yaml` names in
`nats.ca.configMap` beside `nats.url: tls://sjobod-nats:4222`), and the stand-in signer `sjobod-nats-signer`
(`deploy/fixtures/nats/callout`, two replicas, bound to `system:auth-delegator` for the TokenReview). The development
object store publishes its events over the same CA (`events.busCa`, `deploy/fixtures/rustfs`) as the static user
`object-store`. The stand-in logs one line per decision (user, ServiceAccount, granted or the reason it refused) and never
a token. On an empty cluster the fixture's servers and signer start once Sjöbod's release has seeded the dev store, so its
install does not wait for them (`WAIT=false`) and `make k3s-up` waits for them at its end.

**Switching operator mode on (or after a trust-root change)** takes the bus down for a few minutes, because a reload
cannot change the operator or the system account and a pod restarted alone into operator mode cannot join the others:

1. Quiesce: `catalog_events_owed_owed` at 0.
2. `kubectl scale statefulset/sjobod-nats --replicas=0`, and wait until no NATS pod exists.
3. `make k3s-up`. It installs the fixture with `nats.auth.server=true` and restores the three replicas together (each
   waits for ESO's `sjobod-nats-auth`), and its stream Job recreates the streams and their durable consumers empty. Each
   service's own connection opens again by itself.

On an estate whose store holds no signer yet (the first switch), the fixture's servers and signer wait for secrets that
Sjöbod's own seed mints. Step 3 is then:

1. `scripts/fixtures.sh nats -- --set nats.auth.server=true`, which makes the CA and the TLS Secret at once and leaves
   the pods waiting for `sjobod-nats-auth`.
2. Upgrade Sjöbod, whose seed mints what they wait for.
3. Have ESO read it:
   `kubectl annotate externalsecret sjobod-nats-auth sjobod-nats-signer sjobod-nats-signer-keys force-sync=$(date +%s) --overwrite`.
   The three servers and the signer then start, and the stream Job declares the streams.

Operator mode stays on only while git declares it: `scripts/fixtures.sh nats` run by hand installs with
`--reset-values`, so a `--set` given on one command line is dropped by the next install, which turns operator mode off
and restarts the bus into an empty JetStream as above.

**A reload of the bus's config ends every session, and each is opened again at once.** When the server's config changes
(a changed row re-scopes a key, so the APP account's JWT in `resolver_preload` changes and the reloader signals the
servers), the server asks its signer about each open connection again, without the token that connection presented; the
signer refuses (`no token presented`) and the server closes the connection. A service opens a new one in-process the
same second (`bus_connection_ended`, then `bus_connected`); a maintenance worker ends its process and starts again (ADR
0198). ESO refreshes the fixture's Secrets every minute (`sjobod.refreshInterval` in
`deploy/fixtures/nats/chart/values.yaml`), so a changed row reaches the bus and the signer within about two minutes, or
at once with the `force-sync` annotation above.

**Revoking a service** is a change of the table: remove its row, or its `serviceAccount`, and the signer's key for it goes
at the next reconcile (the dev seed removes the key of a user that is no session user), which closes every session that
key signed; a new connect is refused. A deleted pod's token fails its TokenReview, so its next connect is refused, and a
session it holds ends within `sessionSeconds`.

**A consumer removal** (a consumer whose start sequence or `max_waiting` changed, which the bus refuses to edit in place:
RESILIENCE.md gap 5) needs `admin`, because nats-box runs as `monitor`.
Ask the bus for a session as `admin` the way the stream Job does, with a token for its ServiceAccount, without printing
it:

```
kubectl get configmap sjobod-nats-ca -o jsonpath='{.data.ca\.crt}' | kubectl exec -i deploy/sjobod-nats-box -- sh -c 'umask 077; cat > /tmp/ca.crt'
kubectl create token <release>-sa-jobs --audience sjobod-bus --duration 10m \
  | kubectl exec -i deploy/sjobod-nats-box -- sh -c 'NATS_TOKEN=$(cat) nats --no-context --server tls://sjobod-nats:4222 --connection-name admin --tlsfirst --tlsca /tmp/ca.crt consumer rm <STREAM> <consumer> -f'
kubectl exec deploy/sjobod-nats-box -- rm -f /tmp/ca.crt
```

**Reading it back.** On each node's monitoring port, `/connz?auth=true` lists every client connection with an
authorized user and none anonymous; `/connz?state=closed&auth=true` keeps short-lived ones; each connection's `name` is
its bus user. The signer's log (`kubectl logs deploy/sjobod-nats-signer`) names each decision: the user, its ServiceAccount
and granted, or the reason it refused. A connection with no token, or whose name matches no session user of the token's
ServiceAccount, is refused and leaves the stream's last sequence unchanged; a publish on a subject outside the user's row
is refused ("Permissions Violation") and the connection is kept.

**Residuals, named.** `admin`, `monitor` and the development object store receive their replies on the shared
`_INBOX.>`, so within the account each of the three could read the replies to another (answers about streams and
consumers, never a service's, which arrive under an inbox of its own). A publisher's read-back grant
(`$JS.API.STREAM.MSG.GET.<stream>`, with which it checks the stored copy a duplicate acknowledgement names) reads any
message of the stream it publishes into, since the bus scopes that call by stream and no finer. No service's user may
create a consumer (each catalog replica reads CATALOG_CONTROL by sequence instead): the bus holds a consumer's deliver
subject to no grant of its creator, so a create grant would let its holder have the bus copy a stream's messages onto a
subject it may not publish (nats-server 2.15.4). Port 8222 is unauthenticated by design.

## 8 · Credentials: generated for the dev store, provisioned for a real one

No credential is a chart value (`templates/prod-credentials.yaml` refuses one by name), so none is in `helm get values`,
the manifest, a hook or a Job spec. The one exemption is the bundled dev Dex's configuration; the dev OpenBao's
administrator token is generated in-cluster and mounted into its seed alone. A real-deployment render refuses both the
bundled Dex and the dev OpenBao.

- **Dev (the openbao fixture).** Each generated credential is a Secret of its own, `<release>-dev-credential-<key>` for
  `object-store-secret-key`, `postgres-password` and the catalog database's issuer, `database-issuer-password`
  (`lance.devCredentials`, § 9). On a fresh install ESO's Password generator creates each once
  (`refreshPolicy: CreatedOnce`, `helm.sh/resource-policy: keep`), so a credential the chart adds later is generated on
  the next reconcile and the others never again. The OpenBao pod mounts them as one directory, and its seed writes the
  root to `secret/object-store-root` and each other generated field to its own secret (`postgres`, `database-issuer`) as
  `@file`, and the issuer's into its database engine's connection. The Secret outlives an OpenBao replacement, so the
  development Postgres and the object store, which keep what they were initialised with, see the same values after a
  re-seed. The seed re-reads the mounted Secret every 5 s and re-seeds when it changes, so a rotation never needs the
  OpenBao pod replaced.
- **An estate whose stores already exist keeps its credentials.** If the development Postgres's or the object store's StatefulSet exists
  and the credential it holds (`postgres-password`, `object-store-secret-key`) has no Secret, the render refuses
  (`lookup`, so only against a cluster): generating beside live data would lock every consumer out of it. Create that
  credential's Secret, `<release>-dev-credential-<key>` with the one key `<key>`, from the value the estate holds first;
  a Secret that exists without an owner is operator-held and the chart generates nothing beside it.
- **Real deployment.** The platform's store holds every field docs/architecture/deployment.md lists, provisioned
  by its operator; the chart generates nothing.
- **Never delete the OpenBao pod to make it re-seed.** A replacement with no outgoing pod re-mints every signing
  pair (§ 6) and the NATS root (§ 7, an empty JetStream). The seed's loop is the re-seed path; a rollout restart
  (`kubectl rollout restart deploy/sjobod-openbao`, a surge) is the only safe replacement.
- **Rotating,** one class at a time, so a server learns a value only after the store and every ExternalSecret
  hold it and its consumers restart right after:
  1. Change the key of the credential's Secret, `<release>-dev-credential-<key>` (a real deployment: the field in the store), with a value
     generated in the cluster; wait for the seed's "the mounted credentials changed; seeding again".
  2. Force-sync each ExternalSecret that reads the changed credential (`kubectl get externalsecret` lists them)
     with the `force-sync`
     annotation, and wait for Ready. Their refresh is otherwise `externalSecrets.refreshInterval`, and a pod
     restarted before it takes the old value.
  3. Tell the server, when one holds the credential: `ALTER ROLE` inside the development Postgres (`sjobod-postgres`) from stdin for
     `postgres-password`;
     restart `sjobod-rustfs` for `object-store-secret-key`. RustFS signs every STS session token with the root secret, so
     rotating root invalidates every outstanding session at once: every workload's own and every vended one. Clients
     re-vend, and a long write in flight fails.
  4. Restart the consumers at once: OpenFGA reads its mounted config file at start, so nothing rolls on its own. Postgres: OpenFGA (its migrate Job reads it at its next run).
     The root: the catalog and maintenance, whose store sessions the old root signed and which exchange a new
     one at boot rather than at half a session's life.
  5. Read it back by refusal: one `ListBuckets` signed with the old root answers 403 `SignatureDoesNotMatch`, and the
     Postgres role refuses the old password over the pod's own IP (`password authentication failed`). The image trusts
     loopback, so a login from 127.0.0.1 succeeds with any password and proves nothing.
- **No workload's store identity needs rotation (ADR 0170, ADR 0197).** None holds a key pair: the catalog and
  maintenance exchange their projected ServiceAccount token for an hour's store session, and exchange again once half of
  it is used. A service whose session cannot be renewed logs `store_session_renewal_failed`, then
  `store_session_expired` once the session runs out, and answers 503 (code 17) until an exchange succeeds. What a
  platform store must grant each is in [architecture/deployment.md](architecture/deployment.md), *Prerequisite in
  production: the secret store*.

## 9 · The catalog's database: what the platform's DBA creates, and what a pod says about it (ADR 0230)

The catalog keeps its governance records and the events it owes the bus in a Postgres database of its own on the
platform's server, beside OpenFGA's database when the chart runs OpenFGA, each with roles of its own
([ADR 0230](adr/0230-the-catalogs-governance-records-live-in-postgres.md)). The chart creates no database, no role and
no grant on a server: the release applies the schema, and the platform's DBA creates the database and its roles once. In
development the `postgres` fixture's provisioning Job (`sjobod-postgres-provision-r<n>`) runs the same statements on
every install of the fixture, from `deploy/fixtures/postgres/chart/files/provision.sql`, which a DBA can run as it is
(`psql -v migrator=... -v catalog=... -v maintenance=... -v issuer=... -v ender=... -v database=... -v
issuer_password_file=<the issuer's password file> -f provision.sql`).

**Run Postgres 19**, the major the development fixture (`postgres:19.0`) and every test run on. An older major is
untested. 16 is the hard floor: the issuer's `GRANT ... WITH ADMIN TRUE, INHERIT FALSE, SET FALSE` is a syntax error
before it, and there a `CREATEROLE` role could grant itself membership in any role but a superuser, so the issuer would
not be bounded to the three base roles.

**Every session is a credential the store issues** (ADR 0230 §8). Nobody logs in as the three base roles: they hold the
grants, and each consumer connects with a login role of its own that the store's database secrets engine creates as a
member of one of them, with a password and a `VALID UNTIL` of its own, and drops at its lease's end
(`postgres.catalog.credentials.ttlSeconds`, an hour). The engine logs in as the issuer, the one role with a password,
which only the store holds.

**The database, its three base roles and the issuer**, as the server's superuser, with the chart's default names
(`postgres.catalog.database`, `postgres.catalog.roles`) and the issuer's password the one the store's engine holds:

```sql
CREATE ROLE sjobod_migrator    NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE sjobod_catalog     NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE sjobod_maintenance NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
CREATE ROLE sjobod_issuer      LOGIN NOSUPERUSER NOCREATEDB CREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '<the engine connection's password>';
GRANT sjobod_migrator, sjobod_catalog, sjobod_maintenance TO sjobod_issuer WITH ADMIN TRUE, INHERIT FALSE, SET FALSE;
CREATE ROLE sjobod_session_ender NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD NULL;
GRANT pg_signal_backend TO sjobod_session_ender;
CREATE DATABASE catalog OWNER sjobod_migrator ENCODING 'UTF8' TEMPLATE template0;  -- the migration refuses any other encoding; any collation: every key column of the schema compares by code point (revision 0006, and each key a later revision makes), and a search folds case by the server's built-in rules
REVOKE ALL ON DATABASE catalog FROM PUBLIC;
GRANT CONNECT ON DATABASE catalog TO sjobod_catalog, sjobod_maintenance, sjobod_issuer;
-- for each other database on the server, unless a role of another tenant relies on PUBLIC's CONNECT there:
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
-- connected to the catalog's database (\connect catalog):
CREATE SCHEMA sjobod_revocation AUTHORIZATION sjobod_session_ender;
REVOKE ALL ON SCHEMA sjobod_revocation FROM PUBLIC;
GRANT USAGE ON SCHEMA sjobod_revocation TO sjobod_issuer;
-- then sjobod_revocation.end_sessions_of_dropped_roles(), exactly as provision.sql defines it: owned by
-- sjobod_session_ender, SECURITY DEFINER with search_path pinned, EXECUTE revoked from PUBLIC and granted to sjobod_issuer.
```

The issuer may grant the base roles (`ADMIN`) but neither acts as one (`SET FALSE`) nor holds what one may do
(`INHERIT FALSE`), and it is a member of no role it creates (leave `createrole_self_grant` unset for it), so its own
login is refused schema `sjobod`. The issuer holds no right to signal a session. At every revocation and every issue the
engine drops the credential's role (at a revocation) and then calls `sjobod_revocation.end_sessions_of_dropped_roles()`,
the one function the issuer may call: owned by `sjobod_session_ender`, a role nobody logs in as and the one holder of
`pg_signal_backend`, it ends the sessions on the catalog's database whose login role no longer exists and takes no
argument, so the issuer names no session it ends and reaches no other tenant's. The engine runs each statement set in
one transaction, and a drop refuses no login until it commits (Postgres takes no lock on a role at login), so a session
that logs in while its credential is being revoked outlives that revocation, acting as its base role, until the next
issue or revocation of any consumer ends it: at most `postgres.catalog.credentials.refreshSeconds` later, and at once in
the early revocation below, which issues straight after. The `ADMIN` it needs to issue credentials is the one strong
right it holds: it could make itself a login in a base role, which is why its password is the store's alone (rotate it
into the store, below). The `REVOKE CONNECT ... FROM PUBLIC` keeps a credential inside the catalog's database: PUBLIC
holds `CONNECT` on every database by default. On a server whose other databases other tenants' roles reach through
PUBLIC, grant those roles `CONNECT` by name before revoking it from PUBLIC.

That is all the DBA grants. The migrator owns the database, creates schema `sjobod` and owns every object in it; every
other grant is made by the revision that creates the table, so least privilege is reviewed in git with the table
(`services/catalog/src/catalog/migrations/versions/`). The catalog's role writes the governance records, the provenance
and the events owed; maintenance's reads what it judges a table by, writes its own rows (its due list, its cadence
stamps, each pass's outcome) and the holds both services take, deletes the records of a commit's files once it has
checked them, and owes the bus its events in the same table as the catalog. Neither may create or alter anything.
`\dp sjobod.*` on the server lists what stands.

Size the server's connection limit for the sum of:

- `postgres.catalog.pool.size` connections a catalog replica (6), `postgres.catalog.pool.rowsSize` a rows replica (5)
  and `postgres.catalog.pool.maintenanceSize` a maintenance replica (1);
- a readiness login of each pod;
- one for each catalog timer whose tick a replica runs (ten at most, each held while its tick runs: the timer's session
  lock, `<application name>-lock` in `pg_stat_activity`);
- one for each running migration Job.

**Plan its disk for the provenance.** Each commit the catalog announces leaves a row that is kept for good, also after the
table has ended ([ADR 0231](adr/0231-the-catalog-keeps-provenance-and-the-lakehouse-runs-no-lineage-service.md)). With a
run and two inputs it takes about 0.55 KB, its indexes included, so 10,000 commits a day add 2 GB a year. Nothing else in
the database keeps growing with the number of commits.

**Connect the pods to Postgres directly or through a pooler in session mode.** A transaction-mode pooler drops the
timers' locks and each connection's base role, time zone and timeouts, which it carries as startup options
(`-c role=...`), and breaks the statements psycopg prepares (`prepared statement "..." does not exist`).

What the catalog owes the bus, and what to do with a row the bus refuses:
[RUNBOOK-oncall.md](runbooks/RUNBOOK-oncall.md#events-owed-not-sent).

**The store's database engine** (the store operator's, once). Enable the database secrets engine at
`postgres.catalog.credentials.mount` (default `database`), write its connection to the catalog's database as the issuer,
and write each engine role the release renders, from the ConfigMap `<release>-secret-store-identities`:

```sh
bao secrets enable -path=database database
bao write database/config/<release>-catalog plugin_name=postgresql-database-plugin \
  connection_url='postgresql://{{username}}:{{password}}@<postgres.externalHost>:5432/catalog?sslmode=verify-full' \
  username=sjobod_issuer password=@<the issuer's password file> \
  allowed_roles=<release>-catalog,<release>-migrator,<release>-maintenance password_authentication=scram-sha-256
bao write database/roles/<release>-catalog @database-role-<release>-catalog.json      # and -migrator, -maintenance
bao write -f database/rotate-root/<release>-catalog                                    # then only the store knows the issuer's password
```

The last line replaces the issuer's password with one only the store holds. Run the provisioning statements again after
it without the issuer's `PASSWORD`, or rotate again, since setting the old one breaks every issue. The development store
does not rotate: it is re-seeded from the generated `database-issuer-password` at every start, and the fixture's Job sets
the issuer's password from the same credential. It also keeps its leases in memory, so a replaced development store
forgets them and never revokes the roles they issued: those stay in Postgres, and none logs in past its `VALID UNTIL`.

Each `database-role-<engine role>.json` holds the engine's creation and revocation statements (the chart's
`files/database-credential.json`, its base role filled in), `db_name` (the connection), and `default_ttl` and `max_ttl`
(`postgres.catalog.credentials.ttlSeconds` for the catalog's and maintenance's, the migration Job's deadline, 1800 s,
for the migrator's). The same ConfigMap holds each identity's store role and policy (`role-*.json`, `policy-*.json`),
the database credentials' among them: `<release>-database-catalog` (bound to `<release>-sa-catalog`) reads
`database/creds/<release>-catalog`, and `<release>-database-migrator` (bound to `<release>-sa-catalog-migrate`) reads
`database/creds/<release>-migrator`, and `<release>-database-maintenance` (bound to `<release>-sa-maintenance`) reads
`database/creds/<release>-maintenance`, each nothing else but its token's question about itself; the migrator's token
may also end itself (`update` on `auth/token/revoke-self`). Each of their tokens lives as long as the credential it
reads (`postgres.catalog.credentials.ttlSeconds`; the migrator's, the Job's deadline): the store revokes a lease when
the token that read it expires, so a token shorter than the credential would end it early.

**How a credential reaches a pod.** ESO's `VaultDynamicSecret` generators `<release>-database-catalog` and
`<release>-database-maintenance` log in to the store AS the consumer (Kubernetes auth with a token for that consumer's
own ServiceAccount and `openbao.identity.audience`) and read its `creds` path. The ExternalSecrets of the same names
write the answer's `username` and `password`, and the time of issue (`issued_at`), into Secrets the pods mount as files
at `/var/run/secrets/sjobod/database`, never as environment.

- ESO issues a new credential every `postgres.catalog.credentials.refreshSeconds` (900 s) and never renews or revokes
  one: each lives its lease out, and the engine drops its role then. A consumer holds up to four live credentials at the
  chart's defaults, more for a lease after a refresh off the schedule, and up to eight under ESO before 3.0.0, which can
  issue two at one refresh (external-secrets#7373).
- The kubelet updates the mounted files. A pod reads them at every new connection and replaces a pooled connection after
  `postgres.catalog.pool.recycleSeconds` (900 s), so each connection is used inside its credential's life with no
  restart. The render refuses `recycleSeconds + refreshSeconds + 120 + catalog.requestDeadlineSeconds >= ttlSeconds`.
- `DatabaseCredentialNotRenewed` pages when a pool's credential is older than two refreshes for 5 minutes, about
  twenty-five minutes before its lease ends at the chart's defaults, and `DatabaseCredentialUndated` warns when a pod's
  credential carries no readable time of issue, so its age is unknown ([what to
  do](runbooks/RUNBOOK-oncall.md#the-catalogs-database-unavailable-or-its-pool-exhausted)).
- To end a credential early, revoke its lease (`bao lease revoke -prefix database/creds/<release>-catalog`): its role is
  dropped, its sessions end, and the catalog answers 503 until ESO writes the next one. Its `force-sync` annotation
  issues one at once, which also ends a session that logged in during the revocation.

**The migration Job's credential.** The Job logs in as `<release>-sa-catalog-migrate`, is issued a credential that lives
the Job's deadline, holds it in memory, and revokes its own login when it ends, a run stopped by SIGTERM included. No
migrator credential exists between releases and none is in a Secret. One killed outright (SIGKILL, a lost node) leaves
its credential to live out its lease. The Job asks again, for about two minutes, while the store refuses its login's
end. A store that never grants it leaves each credential to live out its lease, and the Job's log says
`secret_store_login_not_ended`: grant `update` on `auth/token/revoke-self` in its policy.

**What a connection demands of the server.**

- **SCRAM** (`require_auth=scram-sha-256`): the server must authenticate the issued roles with `scram-sha-256`, as the
  engine's `password_authentication=scram-sha-256` stores their verifiers. The client refuses a server that asks for the
  password in clear or admits a login with none.
- **TLS it verifies** (`sslmode=verify-full`): the server must present a certificate valid for `postgres.externalHost`,
  signed by a root in the image's trust store or by the CA the ConfigMap `postgres.tls.ca.configMap` holds (key
  `postgres.tls.ca.key`). A server that offers no TLS, or one whose certificate that root does not sign for the host, is
  refused before any credential is shown.
- **One trust store with the object store's.** An object store under a private CA replaces the image's trust store in
  the catalog and worker containers with the bundle of `objectStore.ca.configMap`, so that bundle carries the public
  roots beside the store's CA.
- **The chart's own OpenFGA and the development store's engine** verify the same server against their images' trust
  stores and cannot mount a private CA. The render refuses a private CA beside them, so it needs the platform's OpenFGA
  and secret store.

The development fixture serves no TLS inside the namespace and is dialled `disable` (ADR 0220); a real deployment
refuses it. Every connection acts as its base role, so what the migrator creates belongs to `sjobod_migrator` and a
dropped credential owns nothing.

**What bounds a session.** `postgres.catalog.pool.idleInTransactionTimeoutSeconds` (300 s) ends a session whose process
stops driving an open transaction, with the locks it held, and its write answers 503 with nothing applied.
`postgres.catalog.pool.statementTimeoutSeconds` (30 s) cancels a statement nothing waits for any more, and its door
answers
503. The migration Job's statements are bounded by its deadline instead, and each revision's change waits at most 10 s
     for a lock another session holds. TCP keepalives free the pool slot of a server lost with no reset in about a
     minute.

**The migration Job**, `<release>-catalog-migrate-<revision>` (component `catalog-migrate`), runs with every release
(an Argo CD `Sync` hook under Argo CD) as the migrator: `python -m catalog.schema migrate`. It applies every pending
revision in one transaction behind an advisory lock, so two runs at once apply each revision once and a failed run
leaves the schema where it was. It logs in to the store before it migrates, asking again while the store has not yet
written its role, and the store issues it no credential while its engine cannot reach the server as the issuer (in
development, until the fixture's provisioning Job has run): that run fails and the Job runs it again within its
deadline. It retries a server that refuses its connection for 600 s. Its log ends in one line:

- `the catalog's database schema is at revision <n>`, the image's newest: done; a run that found the schema there applied nothing.
- `the catalog's database schema is at revision <r>` where `<r>` is newer than the image: a newer release migrated this
  database and its floor is at or below this image's head (a rollback's Job), so the Job applied nothing.
- the "does not know" refusal below: a newer release migrated this database past what this image is right for, and the
  Job applied nothing.
- `the migration was issued no database credential: ...`: the store did not admit the Job's login (its role
  `<release>-database-migrator`, bound to `<release>-sa-catalog-migrate` for `openbao.identity.audience`, or the network
  path `openbao.egress`), or its engine issued nothing (its connection as the issuer, or the engine role
  `<release>-migrator`).
- `stopped (SIGTERM) before it finished: what it had not committed was rolled back`: the Job's deadline, an eviction or
  a drain stopped the run; it applied no revision it had not committed (it commits them all in one transaction) and its
  store login was ended.
- `the catalog's database refused: canceling statement due to lock timeout ...`: another session held what a revision
  changes past the migration's 10 s bound; nothing was applied, and the Job runs the migration again.
- a connection error (`password authentication failed for user "v-..."`, `connection refused`): the issuer, the store's
  engine connection or roles, or the network path (`postgres.egress`) is not in place.

There are no down migrations. **A rollback** is a git revert of the release's image to an image whose head is at or
above the schema's floor (`SELECT serves_from FROM sjobod.schema_floor`): its Job applies nothing and its pods start
against the newer schema. An image below the floor, or one built before revision `0033` (which has no floor code and
refuses every schema ahead of it), refuses to start, as below, until a release at least as new as the floor is applied.

**The previous release's pods serve against the new schema until they are replaced.** The Job and the Deployments are
applied together, a new pod waits in its init step for the schema, and the replicas already running keep serving
(`maxUnavailable: 0`) against the schema the Job applied, since a running pod checks its revision only when it started.

- Every revision keeps the previous image correct for its reads and writes until its pods are gone
  ([ADR 0230](adr/0230-the-catalogs-governance-records-live-in-postgres.md) § 11). A revision that breaks the rule shows
  during the roll as refused writes or 500s from the replicas not yet replaced, not as a failed Job.
- A revision two images cannot share says so in its docstring and is deployed inside a read-only window
  (`readOnlyWindow: true`). Revisions `0039` and `0040` are the two, and every published release that has a schema is at
  `0040` or later.
- Revision `0053` brings locks and raises the floor to itself, so no older image starts on it. A pod of the older release
  that runs already knows no lock and gives the rows beneath one, and nothing stops it: **place the first lock after the
  rollout has ended** (`kubectl rollout status` on both of the catalog's Deployments).
- The upgrade that first brings the rows pods is the exception: until one of them is Ready, the row doors answer 503
  with `Retry-After: 5`, and on a cluster that cannot place them they stay so (`CatalogRowsPodsNotAnswering`).
- A previous-release pod that restarts during the roll starts when its image carries revision `0033` or later and the
  schema's floor is at or below its head.

`make schema-compat` runs the previous release's image against this tree's schema, and `make upgrade-from-previous`
upgrades a whole release to this tree, reading and writing through pods of both, and then places the first lock on a table the
release before made. Both also run in CI on each push to `main`.

**What a catalog or maintenance pod prints when it will not start.** Its init container `schema` (`python -m
catalog.schema wait`, as its own base role) waits up to `postgres.catalog.schemaWaitSeconds` (600 s) for the database
to hold its image's revision, or a newer one whose floor is at or below the image's head, and a catalog checks again
before it serves. Either refuses with one of two lines:

- `the catalog's database schema is at revision none and this image needs <n>: the migration Job has not applied it`
  (or `at revision <older>`): the schema is BEHIND the image. The migration Job has not run, is still running, or
  failed; read its log.
- `the catalog's database schema is at revision <r>, which this image does not know (its newest is <n>), and serves
  images from revision <f> on: a newer release migrated this database past what this image is right for; run a release
  at least as new as that revision`: the schema is AHEAD of the image and its floor `<f>` above it, after a rollback past
  a contract step or a stale image. The init step refuses at once rather than wait, since no migration makes a schema
  older or lowers its floor. An image built before revision `0033` says the older line `... (its newest is <n>): a newer
  release migrated this database; run a release at least as new` for every schema ahead of it.

A pod whose database never answered in that time prints `the catalog's database did not answer`; a request a
running catalog cannot get a connection for is answered 503 (code 17), with one WARN line `database_unavailable` naming
its method, path and error, and readiness reports `database: unavailable` as `degraded`. A commit reads its table's
contract where it is judged, so while the database does not answer every commit is answered 503 too (pylance reports it
as a commit whose outcome it does not know), as is every door that reads or writes a role, a contract or a policy, and
every door on a tenant's warehouse, which routes by that warehouse's row; only a door on the estate's own warehouse
(`lance_catalog`) that commits nothing (a table's describe, a vend, a query) answers as it does with the database up. Each such 503 is
titled `DatabaseUnansweredError`. Maintenance's readiness reports the
database the same way, and a pass whose policy read it does not answer logs `maintenance_policy_unreadable`, decides
nothing and is tried again after `MAINTENANCE_RETRY_SECONDS`.

## 10 · A client's own objects in the secret store: what the store's operator creates for it

A client of the lakehouse (a workload in a repository of its own) may need the platform's secret store for itself: a
Kubernetes login for its pods, a leased login to its own Postgres, a transit key. The store's operator creates those, and
every one of them is the client's own: named after the client, reachable only by the client's identities, and nothing
the lakehouse reads. The lakehouse declares none of them and reads none of them; it states the shape here so a client
can ask for it in the same words in production and in development.

In development, the `openbao` fixture takes the same request from the client's own values file, `clients.<id>`, passed
with `K3S_OPENBAO_EXTRA_VALUES=<the client's file>` on `make k3s-fixtures` / `make k3s-up`; its seed converges the store
onto the map, and an entry the map stops naming is removed by the next seed, its mounts disabled (which revokes every
lease they issued), its roles, policies, connections and keys deleted; a login role an entry stops naming has its issued
logins revoked before it is deleted. One client whose objects cannot be converged is reported and retried each minute
while the others are converged. The client's file declares `clients` and nothing else: `make` refuses one that sets any
other key of the fixture, whose bounds and seed scripts are the lakehouse's. The render refuses an entry that reaches outside
the names below or past the fixture's bounds (`clientBounds`), so a client's file can create nothing the lakehouse holds.

**What the operator creates for client `<id>`, in the client's namespace `<ns>`:**

| Object | Name | What it holds |
| --- | --- | --- |
| Kubernetes auth role, one per declared role | `auth/<kubernetes mount>/role/client.<id>.<role>` | one ServiceAccount of `<ns>` (never the store's own namespace), one token audience, the client's own policies only, `token_no_default_policy`, `token_ttl` and `token_max_ttl` no longer than the store's bound for clients (the fixture's `clientBounds.tokenMaxTtl`, an hour) |
| Policy, one per declared policy | `client.<id>.<policy>` | capabilities from `create read update patch delete list deny` (never `sudo`) on paths under `clients/<id>/` and the token's own `auth/token/lookup-self`, `renew-self`, `revoke-self` |
| Database secrets engine | mount `clients/<id>/database` | one connection per declared database, `clients/<id>/database/config/<conn>`: the client's own Postgres URL with the engine's `{{username}}`/`{{password}}` placeholders, as an issuer role the client's DBA created, `password_authentication=scram-sha-256`; one role per declared login, `clients/<id>/database/roles/<role>`, with the client's creation and revocation statements and a lease no longer than the store's bound (`clientBounds.leaseMaxTtl`, an hour). Its pods read `clients/<id>/database/creds/<role>`. One static role per declared login the client's Postgres already holds, `clients/<id>/database/static-roles/<role>`, whose password the store rotates every `rotationPeriod` (no longer than the same bound, no shorter than 5 s); its pods read `clients/<id>/database/static-creds/<role>`. A connection declared with `caFrom` verifies the client's Postgres with `sslmode=verify-full` against the client's own CA |
| KV v2 engine | mount `clients/<id>/kv` | `clients/<id>/kv/<conn>-issuer`, field `password`: the issuer's password, generated by the store and kept there, which the client's DBA reads once (with a policy granting `read` on `clients/<id>/kv/data/<conn>-issuer`) to create the issuer role; no password is in a values file. The mount is the store's: a client's policy may read and list it and write nothing there, as under every path of the client's but a transit key's operations (`clients/<id>/transit/sign/<key>` and the like), since the store alone writes an engine's config, roles and keys; anything else in the mount is removed |
| Transit engine | mount `clients/<id>/transit` | one key per declared key, of the declared type; a key's type never changes in place. A key rotates every `autoRotatePeriod` (an hour or longer; none when not declared) and decrypts with no version older than `minDecryptionVersion` (1 when not declared) |

A client entry in the fixture's values, written in the client's repository:

```yaml
clients:
  acme:
    namespace: acme
    roles:
      app: {serviceAccount: acme-app, audience: acme-store, policies: [logins], tokenTtl: 15m, tokenMaxTtl: 1h}
    policies:
      logins: {"clients/acme/database/creds/writer": [read]}
    databases:
      main:
        url: "postgresql://{{username}}:{{password}}@acme-postgres.acme:5432/acme?sslmode=verify-full"
        username: acme_issuer
        caFrom: {secretKeyRef: {name: acme-postgres-ca, key: ca.crt}}
        roles:
          writer:
            creationStatements: ["CREATE ROLE \"{{name}}\" LOGIN PASSWORD '{{password}}' VALID UNTIL '{{expiration}}' IN ROLE acme_writer;"]
            revocationStatements: ["DROP ROLE IF EXISTS \"{{name}}\";"]
            defaultTtl: 15m
        staticRoles:
          authz: {username: acme_authz, rotationPeriod: 1h}
    transitKeys:
      sign: {type: ed25519, autoRotatePeriod: 720h}
```

The issuer's password is the store's, so in development the client's own provisioning reads it from
`clients/<id>/kv/<conn>-issuer` (as a role whose policy grants that read) and creates the issuer with it, as the
lakehouse's own fixture creates `sjobod_issuer` with the password its seed holds (§ 9). A connection is written with
`verify_connection=false`, so the store takes it before the issuer exists and the first issue connects.

**The database's CA.** OpenBao 2.7.4's PostgreSQL plugin takes no CA in its configuration: it reads `sslrootcert` from
the connection URL as a file on the store's own server. So after the host and database a client's URL carries only
`key=value` pairs of `sslmode`, `connect_timeout`, `application_name` and `target_session_attrs`, each once, with no
`%`, `#` or second `?` (a percent-encoded `sslrootcert` is still the file the server opens), and a connection with
`caFrom` gets `sslrootcert=<clientCasPath>/<id>.<conn>.pem` appended, a file ESO copies from the client's own namespace.
A namespace is one client's: two entries naming it are refused. Per client that declares a CA, the fixture renders its
own ServiceAccount, SecretStore, ExternalSecret and Secret, each `sjobod-openbao-client-cas-<id>`: the SecretStore reads
the client's namespace (Kubernetes provider, the API server verified against `kube-root-ca.crt`) as that ServiceAccount,
which holds no other grant, and the store's server and its seed mount every client's Secret as one optional source of a
projected volume, so a client whose copy has not arrived holds up no other. A copy that holds a private key is refused.
**The client's own repository grants that read** to its own reader, on its one CA Secret and nothing else:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata: {name: sjobod-openbao-reads-the-postgres-ca, namespace: acme}
rules:
  - {apiGroups: [""], resources: [secrets], resourceNames: [acme-postgres-ca], verbs: [get]}
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata: {name: sjobod-openbao-reads-the-postgres-ca, namespace: acme}
roleRef: {apiGroup: rbac.authorization.k8s.io, kind: Role, name: sjobod-openbao-reads-the-postgres-ca}
subjects:
  - {kind: ServiceAccount, name: sjobod-openbao-client-cas-acme, namespace: default}
```

Until the copy arrives, the connection is written and issues nothing (the engine cannot verify the server), and the
seed reports the pass unconverged and retries each minute. A CA the client rotates reaches the engine within the
copy's refresh (`clientCasRefresh`, 10 minutes) and the kubelet's sync of the mounted Secret; the engine reads the file
on each connection it opens.

**A static role** needs the login to exist and the issuer to administer it
(`GRANT <login> TO <issuer> WITH ADMIN OPTION`), and the client's Postgres reachable: writing it sets the login's
password at once, so until then the seed reports the pass unconverged and retries. Writing it again on each pass keeps
the password; `clients/<id>/database/rotate-role/<role>` rotates it now. A Postgres made anew under a living store does
not hold that password, so its login is refused until the next rotation: once the new server's CA has arrived, rotate it
by hand. A static role declared with another login is deleted and written again (2.7.4 refuses to change a static role's
login in place). A connection's leased and static roles share one set of names, so the seed deletes the roles an entry
stops declaring before it writes any, and a role moved from leased to static, or back, is written on the same pass; the
logins the leased role issued are revoked first. A static role the entry stops declaring is deleted, and the login stays
the client's, with the last password the store set. The store is in memory, so a new store pod sets a new password when
it writes the role; a consumer reads `static-creds` again when a login is refused.

## 11 · Admission policies, network policies and a runtime monitor

Kyverno, Cilium and Tetragon, or tools like them, are the platform's. Sjöbod installs none and
needs none to run. This is what each finds here, and what it must be told.

`.github/workflows/platform-security.yml` runs the development install under all three once a week: on one node, with the
development stand-ins for the platform's services. It checks that Sjöbod works there, that the network policies and the
admission rules below refuse what they should, and that Tetragon reports what starts. Tetragon only reports: nothing is
stopped. It also tries [the settings around a locked table](PLATFORM-SECURITY.md#who-closes-what). Not proven yet is the
signature rule on Sjöbod's own released images, which waits for the next release; until then it
is tried on other projects' images. Nor does it prove Tetragon's runtime hooks (below), which cannot work on its kind cluster.
`deploy/platform-security/` holds the files, to copy. On your cluster, prove the network policies with the probe in step 7 of
[the production install](runbooks/RUNBOOK-prod-install.md).

### Admission (Kyverno)

**Pod rules.** Every pod the product chart and the operator's chart render meets the Pod Security Standards' `restricted`
level: no root, no added privileges, every capability dropped, the runtime's default seccomp profile. Each also runs on a
read-only root filesystem. That includes the OpenFGA the product chart can run (`openfga.enabled`), and the Jobs.

**Signed images.** A release signs its images and charts as the release workflow, with no signing key to hand out
([Releases](architecture/deployment.md#releases)). In an
[`ImageValidatingPolicy`](https://kyverno.io/docs/policy-types/image-validating-policy/) (`policies.kyverno.io/v1`) the
signer is a keyless identity:

```yaml
attestors:
  - name: sjobod
    cosign:
      keyless:
        identities:
          - issuer: https://token.actions.githubusercontent.com
            subjectRegExp: ^https://github\.com/AI-Riksarkivet/sjobod/\.github/workflows/release\.yml@refs/tags/lakehouse-v.+$
```

Match the images of Sjöbod's release alone, since the platform's others are signed by somebody else or not at all. The
released charts name their images by digest already. Images you build yourself carry no such signature.

**Debug containers.** `kubectl debug` adds a container to a running pod through `pods/ephemeralcontainers`, and Kyverno does not
look there for a policy that matches `pods` alone. The image rule in `deploy/platform-security/` names both. Kyverno's own
`kyverno-policies` chart (3.10.0) matches `pods` alone, so its `restricted` level does not judge a debug container: say with
RBAC who may `patch` `pods/ephemeralcontainers`, or enforce the level with Kubernetes' own Pod Security Admission too.

### Network (Cilium)

`networkPolicy.enabled` renders standard Kubernetes NetworkPolicies: everything is denied, and each pod is admitted what it
needs. Cilium [enforces those](https://docs.cilium.io/en/stable/network/kubernetes/policy/), with two things to know:

- An `ipBlock` rule does not match a pod or a node by default. For a platform service inside the cluster, give its `egress`
  value a `namespaceSelector` and a `podSelector`.
- The Kubernetes API server is matched by address only where Cilium's `policyCIDRMatchMode` includes `nodes`. Without it,
  add a `CiliumNetworkPolicy` with `toEntities: [kube-apiserver]`, limited to the port the API server listens on, for the
  pods that call the API.

A client outside the cluster that reads tables with a vended credential opens the store itself, so the platform must admit it
at the store: no rule of Sjöbod's does.

Encryption between pods is the platform's too
([Encryption between pods](architecture/deployment.md#prerequisites-in-production-encryption-between-pods)).

### Runtime (Tetragon)

Tetragon [records every program a pod starts](https://tetragon.io/docs/getting-started/execution/). Sjöbod's services start
few, so another one is worth an alert:

| Pod | Programs |
|---|---|
| The catalog, maintenance, the issuer mirror | `tini`, then Python, the telemetry launcher included. Before a pod stops, `sh -c "sleep …"` |
| The console | `tini`, then `bun`. Before a pod stops, `bun` once more |
| The operator | `/operator` |
| OpenFGA, where the product chart runs it | `/openfga` |

Tetragon's own process events show all of these. A policy limited to a namespace or to labels takes effect a moment after a
container starts, and misses its first programs, unless Tetragon is installed with its
[runtime hooks](https://tetragon.io/docs/concepts/runtime-hooks/) (`rthooks.enabled`, off by default).

**The hooks fail closed.** Once they are on, a container whose hook gets no answer from Tetragon's agent, or an error, does not
start. By default only Tetragon's own namespace is excepted, so an agent that is down or wrongly set up stops every new
container on its node, Sjöbod's and the platform's alike. Name the namespaces that must start regardless in
`rthooks.failAllowNamespaces`; a policy can then miss their first programs again. Try the hooks on a cluster that carries
nothing first.

While it serves, no service starts a shell or any other program. Some of the release's Jobs are shell scripts. Begin with a
policy that reports, limited to Sjöbod's namespace (`TracingPolicyNamespaced`), and let it kill a process (`Sigkill`) only
once it has stayed quiet through an upgrade. A catalog killed in the middle of a write loses no committed data, but the
write's caller gets no answer.

### Who did what: two records that answer different questions

The audit trail (the `lance.audit` scope, [Observability](architecture/deployment.md#observability-observabilityenabled))
says who asked for which table and what was decided, and each record carries the trace of its request. A runtime monitor says
which program ran in which pod. Neither replaces the other: keep both, and match them by pod and time.

## 12 · Locks

[Locks](LOCKS.md) says what a lock is and what people meet. This section is for whoever runs the platform, in the order of the
work: the first lock, locks in git, projects that wait for theirs, pipelines, the alerts, and a restore. What Cilium, Kyverno and
Tetragon add is in [What the platform adds](PLATFORM-SECURITY.md).

A lock takes rights away from whoever it does not let in. What it refuses is decided in OpenFGA, and the catalog's database
holds the record of it: where each lock lies, who manages it and whom it lets in. The catalog compares the two before a pod
serves and every five minutes, and puts OpenFGA back to the record.

### Before the first lock

1. Wait until the rollout of the release that brings locks has ended, on both of the catalog's Deployments (§ 9, revision `0053`):
   a pod of the older release knows no lock and gives out the rows.
2. Decide who manages the locks of the project. The estate's administrator appoints them at
   `PUT /management/v1/projects/{id}/lock-managers`, and each appointment raises an alert. Or git declares them, which raises
   none. A project without a lock manager gets no lock placed.
3. See which pipelines read what is to be locked ([below](#pipelines-that-read-a-locked-table)).

### Locks in git

A `LakehouseLock` declares one lock of a project: where it lies, who manages it, whom it lets in, and which machine accounts
may tend the files.

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseLock
metadata: {name: research-confidential, namespace: lakehouse-locks}
spec:
  projectRef: {id: research}
  name: confidential
  managers: ["<idp-id>~<user id>"]
  places:
    - {warehouse: research, path: [raw, interviews]}
  cleared:
    - {principal: "<idp-id>~<user id>", until: "2027-06-30T00:00:00Z"}
  upkeep: ["kubernetes~system:serviceaccount:jobs:compaction"]
---
# Beside the tenant's other resources.
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseProject
metadata: {name: research, namespace: <a namespace the operator watches>}
spec:
  id: research
  admins: ["<idp-id>~<user id>"]
  expectsLocks: [confidential]
```

It takes two values. `operator.declaresLocks: true` in the lakehouse chart gives the operator's account the estate role
`lock_operator`. `lockNamespaces: {lakehouse-locks: ["research"]}` in the operator's chart says which namespace may declare
locks of which projects. It is empty by default, and neither `watchNamespaces` nor the release's own namespace stands in for it.

**Whoever can change such a file can let themselves in.** The operator applies what the namespace holds, and the catalog sees
the operator, not the author. `managers` is as strong as `cleared`, since a lock manager lets in whom they like at the lock's
doors. So:

- Keep the locks in a namespace of their own, and in a directory or a repository of their own. Only Argo CD (or whatever applies
  it) and the cluster's administrators should be able to write to that namespace.
- Require the review of somebody who decides over the locked data, a lock manager or the security owner, for each change there,
  and not of its author alone. A `CODEOWNERS` entry with a protected branch does that.

**What the operator does with a change.** It judges the whole resource before it calls the catalog, and one that is wrong
changes nothing. Then it goes in this order:

1. the lock, with the names of all its places
2. whoever is no longer let in
3. the managers
4. whoever is let in now
5. the new places
6. the old places, once the lock refuses at every new one

An account the catalog refuses, one of an unknown issuer for example, does not stop it: the others are named and the places are
laid, and the resource then reports every refusal. Until that is corrected no old place is lifted, and after a refused manager
none is dismissed. In a project without any lock manager a refused manager leaves the places open, unless the project names the
lock in `expectsLocks`.

- Managers belong to the project. The project has those of all its `LakehouseLock` resources together, and the operator removes one
  only when none of them names it.
- What a lock manager gave at the doors stays. What git declares can only be changed in git, and comes back if somebody takes it
  off past the doors.
- A clearance whose `until` has passed lets nobody in and is no error. Take it out of the file when it suits.

**What the status says.**

| Status | Meaning |
|---|---|
| `Ready=True` | The lock stands as declared. `status.places` shows each place, and `exists: false` there is a namespace that is not made yet, or a misspelled name |
| `Waiting`, `ProjectMissing` | The catalog has no such project yet |
| `Waiting`, `WarehouseMissing` | The project has no warehouse yet for at least one place, which also shows where that warehouse is another project's. The message names every place and not which one. Places in the project's own warehouses may not be locked yet, and nothing is lifted meanwhile |
| `Waiting`, `ConcurrentChange` | Something else in the project comes first, as the message says: mostly a table that the catalog is ending, which takes a minute, and up to 15 minutes where a catalog pod was stopped meanwhile. Where the release of a table from the trash failed, it takes until maintenance asks for it again, within the hour. The operator sends the change again within a minute. It also shows on a `LakehouseProject` whose `expectsLocks` changed |
| `Conflict`, `NotAllowed` | The namespace may not declare locks of this project: see `lockNamespaces` |
| `Conflict`, `DeclaredElsewhere` | An older resource declares this lock |
| `Conflict`, `NotDeclaredByGit` | The lock stands and was made at the doors. `adopt: true` takes it over |
| `Refused` | The declaration is wrong and nothing was changed, or the catalog refused what the message names and the rest was made. On a `LakehouseProject` also: a name taken off `expectsLocks` stays |
| `OperatorRoleMissing` | The lakehouse chart lacks `operator.declaresLocks: true` |

**How a lock leaves git.** None of these ways unlocks anything. The lock, its managers and its clearances stay.

- **You delete the resource.** The lock managers change the lock at the doors from then on. To unlock a place, take it out of
  `places` while another one remains, or delete the resource and let a lock manager lift it.
- **You set `operator.declaresLocks` back to `false`.** Every lock that git declares goes to its lock managers. Turned on again,
  each resource needs `adopt: true` to take its lock back.
- **You remove the operator.** What git declared stays as it stands, and stays git's until `operator.declaresLocks` is `false`.
- **You take a namespace off `lockNamespaces`.** This releases nothing. For a resource in a namespace that is not listed the
  operator changes nothing, in the catalog or on another resource. If it is deleted, its lock stays git's: no lock manager can
  lift it or change what git gave. The resource itself goes, or waits on its finalizer where `watchNamespaces` does not list the
  namespace either. So delete the resource first, wait until it is gone, and take the namespace off the list after that. Where
  it is too late, declare the lock again from a listed namespace, which takes it over without `adopt`, and delete that
  resource if the lock is to go to its managers.

### A project that waits for its locks

A project can name the locks it expects: `expectsLocks` in git, `expects_locks` when it is made at its door,
`PUT /management/v1/projects/{id}/expected-locks` later. Until every one of them stands, nobody reads or writes a row there, makes a
table or gets a storage credential, the cleared and the estate's administrator included, and no table ends for good. So an
installation made again from git gives out nothing before its locks are there, in whatever order its resources land, also where a
place's warehouse lands last. A project that names none is open until its lock is placed.

A lock stands when it is defined, the project has a lock manager, and it lies settled on a namespace or a table, and on every
namespace that git's definition of it names.

- **In a project that is in use, place the lock first** and name it after that. In git, name it in `expectsLocks` once the
  `LakehouseLock` is `Ready`. The other way round, every pipeline of the project stops until the lock stands.
- **A lock made by hand stands with its first place.** Place it on everything it is to cover, then name it. Otherwise the project
  opens while the other places are still without it.
- **What stays open while a project waits**: names, columns, settings, namespaces, roles, grants, the lock endpoints, dropping a
  table into the trash and restoring it. A storage credential given out before works until it expires.
- **It opens by itself** once every lock stands. It does not wait again when one stops standing later: `LockWithoutManager` speaks of
  that.
- **A 409 that says a table is being ended** passes within a minute, or within 15 where a catalog pod was stopped meanwhile: the
  catalog is finishing that end, and a clone of the table could be missed. Send the request again. Where a release from the trash
  failed, maintenance asks for it again within the hour. Where the delete of a warehouse stopped half way, send the delete again.
- **A 409 that says the trash still needs a namespace** names in `holds` what was dropped from it. The trash releases those first and
  the namespace up to 15 minutes later, with nothing to do by hand.
- **The log line `ended_namespace_put_back_in_the_trash`** names a namespace that had ended before a table dropped from it, so that locks
  did not reach the table. The repair has mended that. Look who could read the clones of its tables until then.

**Taking a name off `expectsLocks`** ends the wait for that lock and can open rows. So the operator does it only for a
`LakehouseProject` in a namespace that `lockNamespaces` lists for that project. From any other, also one that adopts the project,
names are only added: the name stays, the rest of the project is made, and the resource is not `Ready` and says so. To take one
off, list the project's namespace there for the change. That lets it declare locks too, so review the change as one of a lock.

### Pipelines that read a locked table

A pipeline that names its inputs and reads a locked table can write only where the same lock lies. Otherwise its write is
refused with 403, "lies under a lock, and ... does not". Before the first run:

1. Place the lock on the target, or on the namespace its tables are made in. A table made there is locked from the start.
2. Let in whoever reads the target: who is cleared for the source and not for the target's lock sees neither.
3. Clear the pipeline's account for the lock. It does not have to manage it.

Placing a lock on a table that pipelines already read stops those whose targets are open, at their next write. So lock the targets
first and the source last. To publish rows that may be open, a manager of the lock writes them. A pipeline that names no
inputs is not caught: give its target's namespace the run rule (`sjobod.requires_run`), and a write without them is refused. Tables
made from the data before it was locked stay open until they are locked too.

### What each lock alert means

The rules are in `deploy/alerting/rules.yml`, and each step is in the
[runbook](runbooks/RUNBOOK-oncall.md#a-lock-was-changed-past-the-catalog). What git declares raises neither of the two critical
alerts. The others can speak about it too.

| Alert | What it means | What to do |
|---|---|---|
| `LockChangedOutsideItsDoors` (critical) | Somebody changed a lock in OpenFGA past the catalog, or a database was restored. The lock may have let somebody in until it was mended | Read the log for who and what, and rotate the credential that can write to OpenFGA |
| `LockManagerAppointedByHand` (critical) | The estate's administrator appointed a lock manager, perhaps themselves, that git does not declare. The appointment holds | Read the log for who appointed whom, and ask whether it was agreed |
| `LockRepairFailing` (warning), and `LakehouseTimerStopped` for `catalog-lock-repair` | In one project or in all, nobody compares the locks with their record. One changed past the catalog may stand open, unseen | Read the log for what failed: OpenFGA, the catalog's database, or something in one project |
| `LockBucketUnread` (warning) | The same, for the namespaces locked in one warehouse, whose bucket cannot be read | See to the bucket, or to the catalog's access to it |
| `LockStepUnsettled` (warning) | A lock being placed may not refuse yet, or a clearance taken away may still hold, or a clone lies in a chain too long for a lock | See to what does not answer, or end the read-only window; end a clone of the chain |
| `LockWithoutManager` (warning) | A lock lies in a project where nobody can change it | Appoint a lock manager, or declare one in git |
| `ProjectWaitsForItsLocks` (warning) | For 15 minutes a project has given out no row, because a lock it expects is missing | See which one under `expected_locks.missing` of `GET /management/v1/projects/{id}`. Place it, or take its name off |

### Locks after a restore

**After a restore of the catalog's database or of OpenFGA's, restart every pod of the catalog**, the rows pods too. The
[restore procedure](runbooks/RUNBOOK-restore.md) does this by closing the window, which rolls every pod. A pod that ran through the
restore goes on serving what was restored until the next five-minute run. `LockChangedOutsideItsDoors` then fires for each
difference between the two.

**Let nobody in before each starting pod has judged every lock.** A starting pod compares the locks before it serves, and does not
serve while OpenFGA or the catalog's database does not answer. It does serve after 120 seconds at the latest, without what it
could not compare by then: a bucket that it could not read, a project that another change held or that fails for a reason of its
own, or the rest of a large estate. Until those are compared, a lock that OpenFGA lost there lets everybody in who holds a grant.

- Such a pod logs `locks_left_by_the_start`, whose `left` names each project, `the clones`, or `everything`.
- It compares them again every 30 seconds, so the lock refuses again that soon after the cause is gone.
- It logs `locks_left_by_the_start_judged` once nothing is left. Look that each pod which logged the first has logged the second.

**An older database brings clearances back.** Its record is taken as true, so a clearance that was removed after the restore point
lets its holder in again, and a lock manager who was removed manages again. Nothing can tell these from the ones that should
stand, and no alert fires for them where OpenFGA is from the same time. Before the window closes, or at once after it:

1. In the audit trail (the `lance.audit` scope), which a restore does not touch, take the `lock_change` records after the restore point
   whose `change` is `remove_holder`. Each names the `project`, the `role` (`manager`, `cleared` or `upkeep`), the `grantee`
   and, as its resource, the lock (for a manager, the project).
2. Compare them with what stands now: `GET /management/v1/projects/{id}/lock-managers` and
   `GET /management/v1/projects/{id}/locks/{name}`.
3. Remove each again at the same doors with `DELETE`, or let git's next sync do it where git declared it. This needs the
   window closed, since a read-only catalog refuses it. Where nobody may be let in for that time, take the reader's grants
   away first, or keep the Gateway's routes closed.
4. A lock placed after the restore point is gone from the record. Where OpenFGA is newer, it goes on refusing and is reported as
   `kept`. Where both are older, it refuses nobody: find the `place` records the same way, and place it again.
