---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 11 of 13" -->

# Installed from git

## Git says what runs, and a pod signs in with its name

<!--
Assumes decks 1 and 6: what the parts are, and that a grant is a tuple in OpenFGA.

The chart was rendered on 2026-12-29 with Helm 3.22 from deploy/values-prod.yaml and an example environment file. Its one subchart, OpenFGA, is
off there and was left out. Refusals are that command's words. What the operator did was captured on 2026-12-27, before the merge of December: the
real operator, a real Kubernetes API server, the catalog on real Postgres 19 and a real OpenFGA.

No pod ran, no node, no Argo CD, no OpenBao and no network plugin. The slides about them are drawn from the chart and the code.
-->

---

# Git declares the estate, and two loops make it so

![](assets/11-overview.svg)

<!--
Two things lie in git. The chart's version with its values says which pods run and how. The tenant resources say which projects, warehouses, roles and
grants exist.

Argo CD is the first loop: it renders the chart, applies both, and compares again and again. The Sjöbod operator is the second: it reads the tenant resources
and asks the catalog for what they say.

This is an installation as we recommend it. The development estate has no Argo CD: there a person runs make k3s-up, which is a helm upgrade with
the values git holds.

A third, small one is inside the catalog. The chart also declares the estate's own grants, such as the first administrator, and the catalog
writes those itself every 60 seconds. So the operator, whose role is one of them, cannot raise itself.

What nobody declares: tables. A job makes them.

Sources: `docs/OPERATORS.md`, `docs/runbooks/RUNBOOK-prod-install.md`, `Makefile`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`, `docs/adr/0196-an-install-from-git-converges-under-argo-cd.md`, `services/catalog/src/catalog/api/declaration_converge.py`
-->

---

# The chart brings four programs, and names everything else

![](assets/11-areas.svg)

<!--
On the left, the four Deployments of a production render. In all it is 55 objects, 17 of them network policies, and there is no Secret among them.

On the right, what the platform has already. The chart names each by a value: postgres.externalHost, objectStore.externalEndpoint, auth.fgaApiUrl, nats.url,
openbao.externalAddr, auth.oidc.issuer, route.parentRefs. The External Secrets Operator has no value; the chart asks the cluster for it. A
telemetry gateway is optional.

One exception: OpenFGA can come along as a subchart. It is on by default and off in the production values.

Turned down: a bundled Postgres marked "not for production". The platform runs one with backups already. Development gets stand-ins from deploy/fixtures.
The operator is a release of its own.

Sources: `chart/Chart.yaml`, `deploy/values-prod.yaml`, `docs/adr/0153-the-app-chart-is-the-product.md`, `docs/adr/0228-the-chart-runs-no-postgres.md`, `deploy/fixtures/README.md`
-->

---

# An unencrypted bus is refused before anything runs

![](assets/11-refused.svg)

<!--
Each pod presents its token to the bus. Without TLS, whoever reads the network could copy it. So the render fails, and names the value.

This check is for a real deployment, one with images from a registry off the node or with the platform's secret store. The same list refuses sign-in switched
off, a missing first administrator and an image tagged dev, all in one answer.

Two other kinds of refusal. The schema of the values: "additional properties 'replicaCount' not allowed", so a misspelt name is not silently
ignored. And values that do not fit each other: network policies on, and no rule for Postgres. In the cluster that would be a timeout that gives no reason.

Argo CD renders the same way, so the sync fails and what runs stays as it is.

Sources: `chart/templates/prod-credentials.yaml`, `chart/values.schema.json`, `chart/templates/network-policy.yaml`
-->

---

# One commit names the new image

![](assets/11-roll-1.svg)

<!--
A real commit from December, on the development estate: one line in deploy/values-live-pins.yaml. A tag is the commit the image was built from. In a released chart it is
the digest instead.

There make k3s-up applies the chart. In production Argo CD does. What the pods and the Job do next is the same.

This image needs a newer database schema: revision 0050, where the old one was built for 0049. Watch what that does.

The film shows one pod of each. In production there are at least two. It is drawn from the chart and the code; the roll itself was not recorded.

Sources: `deploy/values-live-pins.yaml`, `services/catalog/src/catalog/migrations/versions/r0050_the_project_of_a_table_provenance_names.py`
-->

---

# The new pod waits, and the old one still serves

![](assets/11-roll-2.svg)

<!--
The Deployment and the migration Job are applied together, with no order between them, by Helm as by Argo CD. Order comes from the pod: its first container runs
"python -m catalog.schema wait", which asks the database every 2 seconds, for 600 at most.

Why no fixed order, which Argo CD could give? A Job may need a secret that arrives with the same sync, and would hold the sync for ever.

Sources: `chart/templates/services.yaml`, `services/catalog/src/catalog/core/schema.py`, `docs/adr/0196-an-install-from-git-converges-under-argo-cd.md`
-->

---

# A Job moves the schema while the old pod serves

![](assets/11-roll-3.svg)

<!--
One transaction, behind one lock, so a Job that dies halfway leaves the schema at 0049 and is run again.

Note who is still serving: the old code, on the new schema. It judged the schema when it started and does not look again. So each revision has to
keep the previous image right until its pods are gone, and CI runs the previous release's image against the new schema.

Two old revisions, 0039 and 0040, could not do that. They were deployed with writes closed.

Deck 10 has the migrations themselves.

Sources: `chart/templates/catalog-migrate.yaml`, `services/catalog/src/catalog/core/schema.py`, `docs/OPERATORS.md`, `.dagger/schema_compat.go`
-->

---

# Once the new pod is ready, the old one goes

![](assets/11-roll-4.svg)

<!--
maxUnavailable is 0: Kubernetes takes an old pod away only when a new one answers that it is ready. If the new image never becomes ready, the old
pods go on serving. On the development estate the helm upgrade then fails after 20 minutes. Argo CD would show the release as not healthy.

Sources: `chart/templates/services.yaml`, `chart/templates/_helpers.tpl`, `Makefile`
-->

---

# The old image starts again if the schema still serves it

![](assets/11-rollback.svg)

<!--
There are no down migrations. Rolling back is a git revert, and the old image meets the newer schema.

The database holds one more row, the floor: the oldest image it still serves. Today the schema is at 0050 and the floor at 0032. An image whose
newest revision is 0049 finds itself above the floor. Its Job applies nothing, and its pods start.

The second row is made up, since no revision 0051 exists yet. A revision that breaks older images raises the floor. Then the old image refuses:
"serves images from revision 0051 on: a newer release migrated this database past what this image is right for". The floor never goes down.

An image from before revision 0033 knows no floor, and refuses every schema newer than its own.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/migrations/versions/r0033_the_schema_records_the_oldest_image_it_serves.py`, `docs/OPERATORS.md`
-->

---

# Bob changes the live object by hand

![](assets/11-by-hand-1.svg)

<!--
The catalog runs out of memory at night, and Bob gives it more with kubectl. It helps. It is also the change that nobody finds again: the next install
from git would not have it.

960Mi is the limit of the catalog's own pods in the production values. The chart's default is 640Mi.

Sources: `deploy/values-prod.yaml`, `chart/values.yaml`, `chart/templates/services.yaml`
-->

---

# Argo CD puts back what git says

![](assets/11-by-hand-2.svg)

<!--
This needs selfHeal: true in the Argo CD application, which is the platform's to set. The install runbook has it. Without it Argo CD only reports
the difference.

It holds for what git names. A field the chart leaves out is left alone: the number of replicas is the autoscaler's, so the chart renders none. An
object somebody adds beside the release also stays.

To keep the 4Gi, Bob commits it.

Sources: `docs/runbooks/RUNBOOK-prod-install.md`, `docs/adr/0196-an-install-from-git-converges-under-argo-cd.md`, `tests/chart/test_an_autoscaled_service_leaves_its_replica_count_to_the_autoscaler.py`
-->

---

# A grant is a file in git too

![](assets/11-grant-1.svg)

<!--
This is a Kubernetes resource like any other. The whole principal is kubernetes~system:serviceaccount:audio-pipeline:split-recordings, the account of
the job that writes research$silver.

There are four kinds: LakehouseProject, LakehouseWarehouse, LakehouseRole and LakehouseGrant. A grant's spec cannot be changed; another grant is
another resource.

Sources: `operator/api/v1alpha1/lakehousegrant_types.go`, `operator/api/v1alpha1/declaration_types.go`
-->

---

# The operator asks the catalog, and the tuple stands

![](assets/11-grant-2.svg)

<!--
The operator has no access to OpenFGA. It is a client of the catalog, with its pod's token and one role that may declare things and read no data.

It keeps no list of its own. Each round starts from the resource and ends with a question to the catalog, so a restart loses nothing.

The namespace may not exist yet. Then the resource says Waiting, NamespaceMissing, and the grant is made at a later round. In the capture that took 5
seconds, with a round every 5 instead of every 300.

If the catalog is silent, the operator tries again after 5 ms and waits twice as long each time, up to 300 s. A grant that was Ready stays Ready,
and CatalogAnswered turns False: otherwise one lost connection would stop everything that waits for it.

Sources: `operator/internal/controller/lakehousegrant_controller.go`, `operator/internal/controller/declaration.go`, `operator/charts/sjobod-operator/values.yaml`, `operator/charts/sjobod-operator/templates/rbac.yaml`
-->

---

# Taken out of git, the tuple goes before the resource

![](assets/11-grant-3.svg)

<!--
What if the operator were down when the file goes? If the resource simply vanished, nobody would know that a tuple is left.

So the operator put a mark on the resource before it made the grant: the finalizer sjobod.dev/grant. Kubernetes keeps a marked resource until the mark is
gone. First the revoke, then the mark. If the catalog is away, the resource stands there as being deleted, and the revoke comes later.

Captured: 0.3 seconds from the delete to the end of the tuple.

The exception: a grant that somebody had made at a door before git declared it is theirs. It stays.

Argo CD deletes a resource that left git only with prune: true.

Sources: `operator/internal/controller/declaration.go`, `operator/internal/controller/lakehousegrant_controller.go`, `docs/OPERATORS.md`
-->

---

# Alice's revoke lasts until the next recheck

![](assets/11-recheck.svg)

<!--
Alice administers the project, so the door lets them revoke. The answer is 200, and the grant is gone at once. That is right: in an emergency nobody should wait
for a commit.

But git still says otherwise. Every 300 seconds, and up to a fifth more, the operator compares, and makes the grant again. It leaves a warning on the resource:
"the grant had been revoked and was made again". To end it for good, take it out of git.

Captured with a recheck of 5 seconds. The distances here are not to scale.

A warehouse's own settings are stricter: Alice's deactivate got 403, "is declared in git, which owns its status, deletion protection…".

Sources: `operator/internal/controller/lakehousegrant_controller.go`, `operator/internal/controller/declaration.go`, `docs/OPERATORS.md`
-->

---

# A warehouse taken out of git keeps its tables

![](assets/11-kept.svg)

<!--
Somebody deletes the wrong file, or a sync prunes too much. For a grant that costs some minutes. For a warehouse it would cost the data. So the operator
hands the warehouse back instead: it stands, with its tables, and its own doors may change it again. The same goes for a project.

deletionPolicy: Delete has to be written out. Even then the catalog refuses to delete what is protected or not empty.

Sources: `operator/api/v1alpha1/lakehousewarehouse_types.go`, `operator/internal/controller/declaration.go`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

# A namespace declares only the ids it is listed for

![](assets/11-scope.svg)

<!--
The catalog sees one caller, the operator, whoever wrote the resource. Without a list, a team that may write in any watched namespace could declare
somebody else's project.

So the operator's chart has watchNamespaces: which ids each Kubernetes namespace may declare. Here team-audio has audio-*. The resource for research got this
status: "namespace team-audio is not allowed to declare project "research" (the operator's watchNamespaces list); this resource changes nothing".

The operator's own namespace may declare any id, unless it is listed.

Sources: `operator/internal/controller/scope.go`, `operator/charts/sjobod-operator/values.yaml`
-->

---

# A pod is born with a name, and no password

![](assets/11-token.svg)

<!--
Now the second story. How does a pod show who it is, when git holds no secret and no container takes a password from the environment?

Kubernetes signs a small statement and puts it into the pod as a file: this is the account sjobod-sa-catalog in the namespace lakehouse, for the service
named sjobod-openbao, until ten minutes from now. The file is replaced before that. The code reads it again for each use and keeps no copy.

The catalog's pod has one such file for each service it calls. The default token, which would open the Kubernetes API, is switched off for every account.
The catalog has one of that kind on purpose, to fetch the keys that such tokens are checked with.

Sources: `chart/templates/_helpers.tpl`, `chart/templates/security-sa.yaml`, `packages/lakehouse/src/lakehouse/governed/projected_token.py`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# OpenBao gives it a login for 15 minutes

![](assets/11-doors-1.svg)

<!--
The pod shows the token whose audience is sjobod-openbao. OpenBao asks: is this the account the role is for, in the right namespace, with my audience?

With the login the catalog reads its signing key, and no other service's. Of maintenance it may read the public key alone. So neither can sign as the other.

A login that would live longer than an hour, or shorter than a minute, is refused by the catalog itself. A role written with no limit then shows at the
start, and not as a token that lives for weeks.

The chart writes these roles and policies into a ConfigMap, for the platform to apply.

Sources: `packages/lakehouse/src/lakehouse/governed/secrets.py`, `chart/templates/secret-store-identities.yaml`
-->

---

# The object store trades the token for a one-hour session

![](assets/11-doors-2.svg)

<!--
AssumeRoleWithWebIdentity: a token in, an S3 key pair with a session token out. There is no permanent key. The length is 3600 seconds in the chart.

The catalog's account may read and write every table's bucket. Maintenance may list buckets and read a table's history, and no data file.

Clients get a narrower one, for one table, from the catalog. Deck 4 has that.

Sources: `packages/lakehouse/src/lakehouse/storage/store_session.py`, `packages/lakehouse/src/lakehouse/storage/sts.py`, `chart/templates/object-store-identities.yaml`
-->

---

# OpenFGA takes the token itself, every time

![](assets/11-doors-3.svg)

<!--
Here there is nothing to trade and nothing to renew. The token is the bearer of each request, read from its file each time.

The telemetry gateway works the same way, with the audience sjobod-otlp.

Only the catalog has a token for OpenFGA, and the Job that publishes the authorization model. Maintenance asks the catalog instead. That matters, because OpenFGA
does not tell its callers apart: whoever gets in may write any tuple.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_provision.py`, `packages/lakehouse/src/lakehouse/governed/otlp_identity.py`, `chart/templates/network-policy.yaml`
-->

---

# The bus gives it a session of five minutes

![](assets/11-doors-4.svg)

<!--
NATS cannot check a Kubernetes token by itself. The platform's signer does it: it checks the token when the pod connects, and answers with a session that may use the
subjects listed for this account.

The bus ends the session after 300 seconds. The pod connects again 30 seconds before that, and a publish waits up to 2 seconds for it.

Four services, four tokens, and not one stored password. The fifth is Postgres, and it is different. It comes in a moment.

Sources: `packages/lakehouse/src/lakehouse/events/bus.py`, `docs/adr/0207-the-lakehouse-runs-no-dapr-and-each-pod-asks-the-bus-for-a-session.md`, `chart/templates/nats-permissions.yaml`
-->

---

# A token stolen at one door opens no other

![](assets/11-stolen.svg)

<!--
Suppose the bus leaks what it is shown. Every other service expects its own audience and refuses this token.

At the bus itself it works until it ends, 10 minutes at most, and a session opened with it lasts up to 5 more. Between the release's own pods the token travels over
plain http, so the same holds for somebody who can read that network. ADR 0220 says so, and leaves encryption there to the platform.

That each service checks the audience is its own configuration, which the platform applies. The chart writes the one for OpenBao. No service was tried with a wrong token for
this deck.

Sources: `docs/adr/0220-pod-to-pod-transport-encryption-is-the-platforms.md`, `chart/templates/secret-store-identities.yaml`, `chart/templates/nats-permissions.yaml`
-->

---

# Every login ends within the hour, and is replaced in time

![](assets/11-ends.svg)

<!--
The lengths are to scale and are the chart's own values. The dot is the moment the next one is made.

The bus: at 270 of 300 seconds. OpenBao: at half of 900. The object store: at half of 3600. Postgres: a new login every 900 seconds, though each would live
for 3600. The pod's token has no dot, because Kubernetes replaces that file and no code of ours decides when.

Why half? The other half is time to try again in. An OpenBao that is away for six minutes is not noticed by this login.

A deployment can set other lengths. An object store session may last up to 12 hours.

Sources: `packages/lakehouse/src/lakehouse/governed/secrets.py`, `packages/lakehouse/src/lakehouse/storage/store_session.py`, `packages/lakehouse/src/lakehouse/events/bus.py`, `chart/values.yaml`
-->

---

# Postgres wants a password, so OpenBao makes one up

![](assets/11-database.svg)

<!--
Postgres takes a user name and a password. So OpenBao creates a user for the occasion: CREATE ROLE, LOGIN, PASSWORD, VALID UNTIL, IN ROLE sjobod_catalog. The External Secrets
Operator asks for it as the pod's own account and writes it into a Secret, which the pod sees as a file. It is the one credential here that is a Kubernetes Secret, and it is
made in the cluster, never in git.

No connection may outlive its login, and the render does the sum: 900 seconds until the next file, 120 for it to arrive, 900 that a connection is kept, 300 for
its last request. That is 2220 of 3600. With a refresh of 3500 the chart refuses.

The migration Job asks OpenBao directly, and ends its login when it is done.

Sources: `chart/templates/external-secrets.yaml`, `chart/templates/secret-store-identities.yaml`, `packages/lakehouse/src/lakehouse/database.py`
-->

---

# With default-deny, no pod reaches another

![](assets/11-network-1.svg)

<!--
Tokens say who somebody is. The network says who may even try.

The production values turn networkPolicy.enabled on; the chart's own default is off. The first of the 17 policies names every pod of the namespace, in both
directions, and allows nothing.

Sources: `chart/templates/network-policy.yaml`, `deploy/values-prod.yaml`
-->

---

# Each line is allowed by a rule, and the console gets none out

![](assets/11-network-2.svg)

<!--
Look at the lines that are missing. The console opens no connection at all: it serves files, and the browser makes the calls. Nobody reaches catalog-rows but the catalog. Maintenance has no
line to OpenFGA.

Drawn are the calls that are made. Inside the release the rules are a little wider: maintenance and the catalog may reach each other both ways, and the console's port.

The Gateway sends /api/catalog/v1 and /api/catalog/management/v1 to the catalog, and all else on the same host name to the console. It stands outside the release, so those two
ports accept any sender. There the token decides.

The rules name addresses, which only the platform knows. If one is missing, the render fails.

Kubernetes does not say when nothing enforces a policy. The runbook has a test for it, to run after the install.

Sources: `chart/templates/network-policy.yaml`, `chart/templates/route.yaml`, `docs/runbooks/RUNBOOK-prod-install.md`
-->

---

# A pod that is stopped finishes what it has begun

![](assets/11-stop.svg)

<!--
Each roll and each node that is emptied stops pods, so this happens daily.

First it does nothing for 5 seconds. Kubernetes takes it off the list while the Gateway may still be sending, and those requests are served too. Then comes SIGTERM. From that moment
/readyz says it is shutting down, and the server takes no new connection.

No request may run longer than 300 seconds, so waiting 300 is enough for all of them. Then 10 seconds to close. The chart adds the three up, 315, and gives Kubernetes that number. If somebody raises
the deadline, the grace grows along.

After 315 seconds Kubernetes kills it. What a killed write leaves is in deck 5. The widths are not to scale, and no pod was stopped for this picture.

Sources: `chart/templates/_helpers.tpl`, `chart/templates/services.yaml`, `packages/lakehouse/src/lakehouse/process/draining.py`, `packages/lakehouse/src/lakehouse/process/probes.py`
-->

---

# Four things stay with the platform

![](assets/11-limits.svg)

<!--
The rules: the chart writes down who may do what in OpenBao, the object store and the bus, and applies none of it. Whoever applied it would hold the administrator's key to all three. So the
values ask for somebody's word: signing.provisioned, nats.auth.provisioned. The chart cannot check that word.

Network policies need a network plugin that enforces them.

Between the release's own pods the traffic is plain http. The platform's network layer or a service mesh encrypts it.

And backups: the lakehouse makes none.

Sources: `chart/templates/signing-provisioned.yaml`, `chart/templates/nats-provisioned.yaml`, `docs/adr/0220-pod-to-pod-transport-encryption-is-the-platforms.md`, `docs/runbooks/RUNBOOK-prod-install.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
