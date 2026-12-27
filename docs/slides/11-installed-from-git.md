---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Installed from git"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 11 of 13" -->

# Installed from git

## What git says is what runs

<!--
How Sjöbod is put on a cluster, who declares what, and how each program proves who it is. For whoever runs the platform.
It assumes deck 1, and from deck 6 that a grant is a relationship OpenFGA keeps.

Sources: `docs/architecture/deployment.md`, `docs/OPERATORS.md`, `chart/README.md`, `docs/runbooks/RUNBOOK-prod-install.md`

The refusals at render and the counts of objects are from the chart itself, rendered on 2026-12-27 with
`deploy/values-prod.yaml` and made-up addresses. The OpenFGA subchart, which that file turns off, was left out of the copy
rendered. The catalog's answers were captured the same day from the catalog, with a real Postgres and a real OpenFGA behind
it. No cluster was running, so what Argo CD and the operator do is quoted from their files.
-->

---

# One rule: git is the estate

![w:1040](assets/11-rule.svg)

**What runs is what git says, and it is compared again and again.** A change is a commit. So is undoing it.

<!--
Four words. The estate is one whole installation of Sjöbod. Argo CD is a program in the cluster that reads a git repository
and applies what is in it. A tenant is a project with its people and its storage. The operator is Sjöbod's own program that
turns the tenant resources into projects and grants in the catalog; it has slides of its own further on.

Argo CD applies both halves: the chart with its values, and the tenant files. It compares the cluster with git, and the
operator compares the catalog with the tenant resources.

Without this, an installation is the sum of the commands somebody typed. Nobody can build it again, and nobody notices when
it changes.

Argo CD is the way the production runbook describes. The chart is an ordinary Helm chart, and `helm install` works too: the
comparing is then yours to do.

Sources: `docs/OPERATORS.md`, `docs/runbooks/RUNBOOK-prod-install.md`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

# Who brings what

![w:1040](assets/11-who-brings.svg)

**The chart brings Sjöbod's own programs and names the rest by address.** A chart is a set of templates for Kubernetes, filled in with your values.

<!--
Not drawn: the External Secrets Operator, which fetches passwords from the secret store into the cluster, is also the
platform's. So are Argo CD and whatever evaluates the alert rules.

A production render holds 55 objects, and none of them is a database, a store, a bus or a Secret. 17 of the 55 are network
rules. The operator that keeps projects and grants is a release of its own and is not counted.

Sources: `deploy/values-prod.yaml`, `docs/adr/0153-the-app-chart-is-the-product.md`
-->

---

# Why the chart has no database in it

<table class="plain">
<tr><td></td><td></td><td><strong>bundled in the chart</strong></td><td><strong>named by address</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>backups</td><td>a second, weaker copy of a job somebody already does</td><td>your database team's, as for any other database</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>its operator</td><td>comes and goes with Sjöbod, and takes others' databases with it</td><td>is not Sjöbod's to touch</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>size of the release</td><td>close to what Helm can store</td><td>Sjöbod alone</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-brush-cleaning.svg" alt=""></td><td>upkeep</td><td>one more server for Sjöbod to look after</td><td>stays with those who run the others</td></tr>
</table>

**A database you already run is safer than one we would bring.** The price is a longer list of things to have ready first.

<!--
The second row: an operator serves a whole cluster, and its subchart owns the definitions of its resources. Uninstalling the
chart deletes them, and with them every object of that kind, another team's among them.

Helm keeps a release in one Kubernetes Secret, which may be no larger than 1 MiB. The bundled definitions once filled 98%
of it. Argo CD stores no such Secret, so the limit is for those who use `helm install`.

Sources: `docs/adr/0153-the-app-chart-is-the-product.md`, `docs/adr/0228-the-chart-runs-no-postgres.md`
-->

---

# The pods

![w:1040](assets/11-pods.svg)

**One image runs as three of the workloads.** Two more, the console and the operator, have images of their own.

<!--
Production starts two of each. The catalog's two workloads grow to three when they are busy, and at least one of each stays
up while a node is emptied.

The catalog for rows answers the requests that read or rewrite rows. They can use a lot of memory, so they have pods of
their own and cannot starve the rest.

"One at work, one spare" is a lease in Kubernetes: only the operator that holds it acts.

Sources: `chart/templates/services.yaml`, `chart/templates/console.yaml`, `operator/charts/sjobod-operator/values.yaml`, `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`
-->

---

# The way in

![w:1040](assets/11-routes.svg)

**Two things are public, and Sjöbod adds no program in front of them.** The Gateway passes the request on; the catalog itself checks who sent it.

<!--
A route is a Kubernetes object that says which address goes to which program. The chart renders two: `sjobod-api`, with
`/api/catalog/v1` and `/api/catalog/management/v1`, and `sjobod-console`, with `/`. The longer address wins.

The Gateway changes nothing in the address, and the catalog takes `/api/catalog` off itself. A signature or a link in an
answer is then right without anybody rewriting it.

Because both lie on one host, the browser needs no permission to call from one site to another.

The certificate, a limit on requests a second and protection against floods are the Gateway's, and so yours.

Sources: `chart/templates/route.yaml`, `docs/adr/0165-the-edge-is-the-platforms-gateway-api.md`
-->

---

# The Jobs, and who waits for them

![w:1040](assets/11-jobs.svg)

**The catalog's pods wait until their tables are ready.** So nobody has to start things in the right order.

<!--
A Job is a program Kubernetes runs until it has finished once. Under Argo CD the first three start together with the pods,
and each tries again, for at most half an hour, while the service it needs does not answer.

On an OpenFGA that is still empty the Model Job has nothing to do: the catalog makes the store and writes the rules when it
starts.

The pod waits in a small program that runs before it, `python -m catalog.schema wait`, for at most ten minutes.
Maintenance's pods wait the same way.

The Retire Job is the one that is truly last: Argo CD runs it after the rest is healthy, when no old pod still reads.

Sources: `chart/templates/catalog-migrate.yaml`, `chart/templates/openfga-model.yaml`, `chart/templates/nats-stream-job.yaml`, `services/catalog/src/catalog/schema.py`
-->

---

# The values, on one page

<div class="cols">
<div>

<p class="filename">what the services are called</p>

```yaml
auth:
  bootstrapAdmin: corp~alice
  fgaApiUrl: https://fga.internal
  oidc:
    issuer: https://login.internal
    idpId: corp
postgres:
  externalHost: pg.internal
objectStore:
  externalEndpoint: https://s3.internal
nats:
  url: tls://nats.internal:4222
openbao:
  externalAddr: https://vault.internal:8200
```

</div>
<div>

<p class="filename">the way in, and what is installed</p>

```yaml
route:
  hostnames: [lakehouse.example.com]
  parentRefs:
    - { name: edge, namespace: gateway }
operator:
  enabled: true
signing:
  provisioned: true
image:
  repository: ghcr.io/example
  tags:
    lance-rest-catalog: 1.2.3
    web-console: 1.2.3
```

</div>
</div>

**Addresses, one name and no password.** The name is the first administrator: a person, as the sign-in service knows them.

<!--
This is the file the render on the next slide used, shortened: left out are the network rules, one per service, which name
the address and port again, the telemetry address, the operator's account name and two more switches, which say that the platform
has prepared the bus and the store's events. The rest comes from `deploy/values-prod.yaml`.

`signing.provisioned` is you telling the chart that the signing keys are in the secret store. The chart cannot look.

Sources: `deploy/values-prod.yaml`, `chart/values.yaml`
-->

---

# Refused before anything is installed

<p class="filename">helm template, with three mistakes in the values</p>

<div class="dense">

```text
Error: execution error at (sjobod/templates/prod-credentials.yaml:56:4): Refused on a real deployment (…).
Each of these would expose the estate or leave it with no administrator:
  - auth.bootstrapAdmin is empty: the estate would have no administrator, so nobody could make
    a project, read the estate's events or grant anything on its root; …
  - objectStore.externalEndpoint=http://s3.internal is not https: the catalog sends its STS its
    ServiceAccount token …; name its https address
  - nats.url names nats://nats.internal:4222, which is not tls://: every service and the stream Job
    present their ServiceAccount token to the bus in CONNECT, …
```

</div>

**A value that would open a hole stops the install, with the reason.** It lists every such mistake at once, so you fix them in one go.

<!--
Captured, and shortened with …; the line breaks are ours.

Others we tried, and each was refused: a key that is misspelt ("additional properties 'objectstore' not allowed"), a
network rule missing for a service, a cluster without the External Secrets Operator, the development sign-in service in
production, sign-in turned off, an administrator named without a sign-in service, and an image tagged `dev`.

What it cannot see is whether an address is right, or whether what stands there is set up as it should be.

Sources: `chart/templates/prod-credentials.yaml`, `chart/values.schema.json`, `chart/templates/network-policy.yaml`
-->

---

# The estate's own grants

![w:1040](assets/11-grants.svg)

**The first administrator is a line in git, and so are the programs' own roles.** Change the line, and the grant follows within a minute or two.

<!--
We ran this change against the catalog. Its log line for the round reads `declaration_converged`, with `grants_written` 2
and `grants_revoked` 2: an administrator holds two grants, one on the estate and one on its own warehouse. A round that
finds nothing to do writes nothing.

The minute is `catalog.declarationConverge.periodSeconds`. Kubernetes takes a little longer to bring a changed file into a
running pod, and no pod restarts for it.

The catalog writes down each grant it makes from the file, and takes back those. It also takes two things it did not give: a
machine's role that one of Sjöbod's own accounts holds and git does not name, and the operator's role from anybody else. If a
grant to the successor fails, nothing is taken on that object.

Sources: `services/catalog/src/catalog/api/declaration_converge.py`, `chart/templates/catalog-declaration.yaml`, `docs/OPERATORS.md`
-->

---

# Why projects are not in the chart

<table class="plain">
<tr><td></td><td></td><td><strong>in the chart</strong></td><td><strong>as resources of their own</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-users.svg" alt=""></td><td>who may change one</td><td>whoever may change the lakehouse</td><td>the team, in its own namespace</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>did it work?</td><td>a line in a log</td><td>a status on each one</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>access for a person</td><td>could not be written down</td><td>a file like any other</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-text.svg" alt=""></td><td>a new project</td><td>a change to the lakehouse's own values</td><td>two small files beside it</td></tr>
</table>

**The estate is one thing with one owner. Projects are many, with many owners.** So the two are declared in two places.

<!--
The left column is how it once was. A resource is an object in Kubernetes with a shape of its own. Sjöbod defines four, and any tool that can apply a file can
apply them.

A namespace, here, is Kubernetes' own word: a part of the cluster with its own access rules. It is not a namespace of
tables.

Sources: `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

# The operator

![w:1040](assets/11-operator.svg)

**It turns four kinds of file into requests to the catalog.** An operator is a program that keeps the world as its files say. This one has no way round the catalog.

<!--
It is written in Go, with controller-runtime, the library most operators use. It shows the catalog its pod's token like any
other program, and holds one role there, `operator`, which the chart declares.

That role makes and changes what git declares, and reads no table's data. It cannot give itself a grant.

In Kubernetes it may read its own four kinds, in the namespaces it was told to watch. It may read no Secret, and holds no
right over the whole cluster.

Tables, namespaces of tables and everyday grants are not among the four: people and pipelines make those at the doors.

Sources: `operator/api/v1alpha1/lakehouseproject_types.go`, `operator/charts/sjobod-operator/values.yaml`, `services/catalog/tests/test_the_operator_declares_tenants_and_reads_no_data.py`
-->

---

# A tenant in two files

<div class="cols">
<div>

<p class="filename">research, the project</p>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseProject
metadata: { name: research }
spec:
  id: research
  admins: ["dex~alice"]
  maintenancePolicy:
    retentionDays: 30
```

</div>
<div>

<p class="filename">research, its warehouse</p>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseWarehouse
metadata: { name: research }
spec:
  projectRef: { name: research }
  id: research
  bucket: research
  active: true
  managedAccess: true
  deleteProfile: { mode: soft, graceDays: 7 }
```

</div>
</div>

**These two files are a team's place in the lakehouse.** They say who runs it, where its data lies, and how long a dropped table can be brought back.

<!--
The files are the example of `docs/OPERATORS.md`, with our names in it.

`managedAccess: true` means that owning a table does not give the right to hand out access to it; the project's
administrators do that.

The warehouse waits until the project is ready, so the order you apply them in does not matter. The policy is in place
before the first table can be made.

Sources: `docs/OPERATORS.md`, `operator/api/v1alpha1/lakehousewarehouse_types.go`
-->

---

# What the operator does with one file

![w:1040](assets/11-reconcile.svg)

**It asks what stands, corrects what differs, and comes back to look again.** Nothing has to have changed for it to look.

<!--
The interval is `recheckSeconds`, 300, with up to a fifth added at random so that all files are not checked at once.

A file the catalog refuses is tried again at the next check. If the catalog does not answer, the operator tries again after a
wait that doubles, up to the same interval, says so, and keeps the last known answer: a silent catalog is no proof that anything is wrong.

An administrator somebody added at a door is not a difference, and stays. An administrator who is in the file and missing
from the catalog is.

Sources: `operator/internal/controller/lakehouseproject_controller.go`, `operator/internal/controller/readiness.go`
-->

---

# A status you can read

<table class="plain">
<tr><td><strong>condition</strong></td><td><strong>it answers</strong></td><td><strong>what it says</strong></td></tr>
<tr><td>Ready</td><td>Is it as the file says?</td><td><code>the catalog holds project "research" as declared, managed by git</code></td></tr>
<tr><td>Ready, false</td><td>Why not?</td><td><code>project "research" stands and git does not declare it; set adopt: true to take it over</code></td></tr>
<tr><td>Drifted</td><td>Did somebody change it behind git's back?</td><td><code>admins missing: dex~alice</code></td></tr>
<tr><td>CatalogAnswered</td><td>Is this fresh?</td><td><code>the catalog answered when it was last asked</code></td></tr>
</table>

**Each file says itself whether it took effect.** `kubectl wait --for=condition=Ready -f research.yaml` returns when it has.

<!--
The sentences are the operator's own, quoted from its code; no cluster was running for this deck.

Drifted is true only while a difference is being put right, and an event in Kubernetes records it, so that a drift
somebody corrected is not lost.

An alert fires when a resource has not been ready for 15 minutes, `LakehouseResourcesNotReady`.

Sources: `operator/internal/controller/declaration.go`, `operator/internal/controller/readiness.go`, `deploy/alerting/rules.yml`
-->

---

# Git owns it, and the doors say so

<p class="filename">Alice, the project's administrator, turns off the warehouse at the door</p>

```text
POST /management/v1/warehouses/research/deactivate      403
```

```json
{ "title": "PermissionDeniedError", "code": 15,
  "detail": "warehouse:research is declared in git, which owns its status, deletion protection,
             delete profile, managed access and existence. Change its declaration in git; a door
             admits only the identity that reconciles it." }
```

**What git declares about a warehouse is changed in git.** Everything else about it, its tables and its grants, is still Alice's to change.

<!--
Captured, and shortened: the answer also has a type, a status and an id for the request.

The administrators in the file are different. One can be removed at a door, and the operator puts them back at its next check.

Without this, a change at a door would hold for five minutes and then be undone, and nobody would know why.

The console shows such a project or warehouse as declared in git, from the field `managed_by` in the catalog's answer.

Sources: `services/catalog/src/catalog/services/registries.py`, `docs/OPERATORS.md`
-->

---

# Taking over, and letting go

<table class="plain">
<tr><td></td><td><strong>what happens</strong></td><td><strong>what the file says</strong></td></tr>
<tr><td>the project already exists</td><td>refused, and left as it stood</td><td>nothing about it</td></tr>
<tr><td>the project already exists</td><td>taken over, with its tables and people</td><td><code>adopt: true</code></td></tr>
<tr><td>the file is deleted</td><td>the project stays, and its doors work again</td><td>nothing about it</td></tr>
<tr><td>the file is deleted</td><td>the project is deleted, if it is empty</td><td><code>deletionPolicy: Delete</code></td></tr>
</table>

**A mistake in git does not cost anybody a table.** Taking over and deleting are both something you have to write.

<!--
The refusal of the first row, captured from the catalog: "project:harbour exists and git does not declare it; nothing was
changed. Declare it with `adopt: true` to take it over", 409.

The operator never forces a delete. A warehouse with a table in it, or in its trash, is refused, and the file stays with
that reason on it.

A deleted project's file waits until the files that name it are gone too, so a whole folder can be removed in one commit.

Take the tenants down before the operator, and the operator before the lakehouse. In the other order the files hang, and
nobody is left to let go of them.

Sources: `operator/api/v1alpha1/lakehouseproject_types.go`, `docs/OPERATORS.md`
-->

---

# Which team may declare what

<p class="filename">the operator's values</p>

```yaml
watchNamespaces:
  audio-team:
    projects: ["research"]
    warehouses: ["research", "research-*"]
  survey-team:
    projects: ["survey"]
    warehouses: ["survey"]
```

<p class="filename">survey-team applies a file for research: Ready is false</p>

```text
namespace survey-team is not allowed to declare project "research" (the operator's
watchNamespaces list); this resource changes nothing
```

**A team can only declare names it was given.** For any other name the operator does not even ask the catalog.

<!--
The names are made up; the sentence is the operator's, quoted from its code.

Without the list, whoever may create a file in any watched namespace could take over another team's project with
`adopt: true`.

The operator's own namespace may declare any name, unless it is listed too. Who may create files there is for Kubernetes'
own access rules.

Sources: `operator/internal/controller/scope.go`, `operator/charts/sjobod-operator/values.yaml`
-->

---

# A pod has a name, and no password

![w:1040](assets/11-identity.svg)

**Kubernetes signs a small token that says which pod this is, and for whom the token is meant.** One made for the bus is worth nothing at the store.

<!--
Under each service is the audience its token names. Kubernetes replaces the tokens in the running pod; they are valid for
ten minutes. There are two more: one for the telemetry service, and one maintenance shows the catalog.

One token lasts an hour and is for the cluster's own API: the catalog fetches the public keys with it that it checks other
pods' tokens against.

The console's pod holds no token at all. It only hands out files.

What a stolen token is worth: one service, for at most ten minutes. A session bought with it lives on by itself, at the
object store for up to an hour. Between Sjöbod's own pods the traffic is not encrypted
by Sjöbod; that is for the cluster's network.

Sources: `chart/templates/services.yaml`, `docs/adr/0207-the-lakehouse-runs-no-dapr-and-each-pod-asks-the-bus-for-a-session.md`, `docs/adr/0220-pod-to-pod-transport-encryption-is-the-platforms.md`
-->

---

# From a name to a key that ends

![w:1040](assets/11-services.svg)

**No password is written in the chart, in git or in a pod's settings.** Each login and session ends by itself, and the pod gets a new one.

<!--
The database login is the one that lies in a Kubernetes Secret for a while: Postgres takes a password, and the pod reads it
from a file. It is a new one every 15 minutes and gone after an hour.

Two things do not end by themselves. The signing keys for events are replaced when somebody replaces them, and
`commit-id-key`, from which the catalog derives the ids of its events, is never replaced. Both stay in the secret store and
in the memory of the pods that may read them.

The secret store itself holds one lasting password to the database: that of the account that makes the logins.

Settings: `objectStore.identity.sessionSeconds` 3600, `postgres.catalog.credentials.ttlSeconds` 3600 and `refreshSeconds`
900.

Sources: `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`, `chart/values.yaml`
-->

---

# A session on the bus

![w:1040](assets/11-bus.svg)

**The bus knows each program by its pod, and gives it a few minutes at a time.** NATS, the bus, keeps the list of what each may send and read.

<!--
The session is `nats.auth.sessionSeconds`, 300. When it ends the program connects again. An event the catalog
owes waits as a row in Postgres until the bus has confirmed it.

The bus and its signer are the platform's. The chart writes out the list of what each program may do for the platform to
use, in a ConfigMap.

What is not tried: whether a platform's own signer answers again for a connection that is open when the bus loads new
settings.

Sources: `docs/adr/0207-the-lakehouse-runs-no-dapr-and-each-pod-asks-the-bus-for-a-session.md`, `chart/values.yaml`
-->

---

# The network says no by default

![w:1040](assets/11-network.svg)

**A pod reaches only what the chart lists for it.** A program somebody broke into cannot send data to an address of its own.

<!--
It is drawn in groups. Not drawn: the secret store and the telemetry service, which both may reach, and the cluster's own API,
which is the catalog's alone. In the chart there is one rule for each service: the sign-in service, for example, is open to the
catalog's pods and to nobody else.

Each address is yours to state, and the render is refused where one is missing. "Refused before anything is installed" was
the same check.

Inside Sjöbod's own namespace the pods may call each other, and maintenance calls the catalog. Two are stricter: the catalog
for rows takes calls from the catalog's pods only, and the console may call nobody.

This works only when the cluster's network enforces such rules. Some do not, and then they are ignored without a word.
Test it: from a pod, call an address that is not in the list.

Sources: `chart/templates/network-policy.yaml`, `docs/architecture/deployment.md`
-->

---

# An upgrade

![w:1040](assets/11-upgrade.svg)

**Old and new run side by side, and an image that does not fit the database refuses to start.** While the new pods cannot start, the old ones go on serving.

<!--
The refusals, from `services/catalog/src/catalog/core/schema.py` and the operators' guide: tables that are too old ("the
migration Job has not applied it"), and tables that are too new for this image ("run a release at least as new as that
revision"). For the second the database records the oldest image it still serves.

Going back is a commit too, and works as long as the older image is not older than that. Tables are never changed back.

Two past changes could not be shared by two images, and needed a window in which nobody writes. Every published release
is past them.

Whether the tables of this version still suit the previous image is tried on every push to main, `make schema-compat`.

Sources: `docs/OPERATORS.md`, `services/catalog/src/catalog/core/schema.py`
-->

---

# What Argo CD is told

<div class="cols">
<div>

<p class="filename">the Application</p>

```yaml
kind: Application
metadata: { name: sjobod, namespace: argocd }
spec:
  sources:
    - repoURL: <registry>/charts
      chart: sjobod
      targetRevision: X.Y.Z
      helm:
        valueFiles:
          - $values/<path>/values-prod.yaml
          - $values/<path>/<env>.yaml
    - repoURL: <your git>
      ref: values
  syncPolicy:
    automated: { prune: true, selfHeal: true }
```

</div>
<div>

**The chart comes from a registry, the values from your git.**

- `prune`: what git no longer names is removed
- `selfHeal`: what somebody changed by hand is put back

A project that is refused shows as **Degraded**, with the catalog's reason. One that is still working shows as **Progressing**.

</div>
</div>

<!--
The Application is the production runbook's, shortened: left out are the project, the destination and the release's name.

Argo CD calls every resource it does not know healthy, so it has to be taught the four kinds.
`deploy/argocd/lakehouse-health.yaml` does that, and somebody has to add it to Argo CD's own settings once.

The operator and the tenants are Applications of their own.

Sources: `docs/runbooks/RUNBOOK-prod-install.md`, `deploy/argocd/lakehouse-health.yaml`
-->

---

# The same on your machine

![w:1040](assets/11-laptop.svg)

**You develop against the chart that ships.** Only what stands around it is smaller, and a production render refuses the stand-ins.

<!--
Not drawn: NATS, a telemetry store with dashboards, the External Secrets Operator and an image registry are stand-ins as
well, one folder each under `deploy/fixtures`. OpenFGA comes from the chart itself on a developer's machine.

Once per machine: `make k3s-install`, `make dev-registry`, `make dagger-engine`. Then `make k3s-build`, `make k3s-up`,
`make k3s-operator` and `make k3s-tenants`.

Here Helm applies the chart, and there is no Argo CD. The values are still all in git: each run starts from those and
forgets anything set by hand.

Sources: `docs/architecture/deployment.md`, `deploy/fixtures/README.md`, `deploy/values-local.yaml`
-->

---

# Follow one install, from an empty cluster

![w:1000](assets/11-follow.svg)

**Before a release, a script installs Sjöbod from nothing and changes it, through Argo CD alone.** This is `scripts/gitops_from_empty.sh`.

<!--
Quoted from the script; it was not run for this deck. It is one of the gates of every push to main, with Argo CD 3.6.7 in a
cluster made for the occasion.

The three values are how long the stream keeps events, how often the catalog looks for commits nobody announced, and
whether maintenance may ask for keys that write. Each lands in a different place: the bus, the pods' settings, and OpenFGA.

The script then reads each of them back from where it should have landed. That Argo CD reports Synced is not taken as
proof.

Sources: `scripts/gitops_from_empty.sh`, `.dagger/gitops.go`, `.github/workflows/ci.yml`
-->

---

# What git does not do for you

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-server.svg" alt=""></td><td>The platform's part</td><td>Accounts, keys and policies in the store, the secret store, the bus and the database are made by those who run them. The runbook lists each.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>Data</td><td>Git can rebuild the installation. It cannot bring back a table, a grant made at a door or a record. That is what backups are for.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>Encryption between pods</td><td>Your cluster's network does that, or nobody does.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-list-checks.svg" alt=""></td><td>The install test</td><td>It uses the stand-ins, and runs neither the operator nor a Gateway. The operator has a test of its own.</td></tr>
</table>

**Installed is when you have seen it work.** The runbook ends with a list of eleven things to read back, and "Synced" is only the first.

<!--
How many requests a second the catalog may be asked, how large a warehouse may grow and how many machines to give it are
not decided by the chart either, apart from the size of its own pods.

Replacing a signing key in a platform's secret store has no written procedure beyond the shape the key must have.

Sources: `docs/runbooks/RUNBOOK-prod-install.md`, `docs/runbooks/RUNBOOK-restore.md`, `docs/architecture/deployment.md`
-->

---

<!-- _class: lead -->

# Any questions?
