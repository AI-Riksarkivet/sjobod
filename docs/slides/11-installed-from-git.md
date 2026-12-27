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

## One chart, one operator, and no password in either

<!--
Assumes deck 6: a grant is a tuple in OpenFGA, and `managed_by: git` marks what git declares.

The chart was rendered on 2026-12-27 with Helm 3.22, from deploy/values-prod.yaml and an example environment file; the chart's one
subchart, OpenFGA, is off there and was left out of the copy that was rendered. Refusals are that command's output.

The operator slides were captured the same day: the real operator binary, a real Kubernetes API server 1.34 with its etcd, the catalog on
real Postgres 19 and a real OpenFGA. No kubelet and no node ran, so no pod did. The object store and the bus were the test suite's
stand-ins, and vending was off. No OpenBao, no External Secrets Operator, no Argo CD and no Gateway ran either: the slides that show
them are drawn from the chart and the code, and say so.

The operator's recheck was set to 5 s; the default is 300 s. Times show order on one machine, not production latency.

Excerpts are shortened where … stands.
-->

---

# One render: 55 objects

![w:980](assets/11-kinds.svg)

```text
helm template sjobod chart -n lakehouse -f deploy/values-prod.yaml -f env.yaml
```

**No Secret among them, and no operator, database, store or bus.** The largest group is network rules. A Kubernetes API server accepted the 48 objects of its own kinds as rendered.

<p class="src">captured: helm template, counted by kind · chart/templates</p>

<!--
The 48 are the 55 less the five External Secrets objects and the two HTTPRoutes, whose definitions that API server did not hold.

Helm needs three --api-versions flags for a render without a cluster, left out on the slide: the chart asks whether the cluster serves
External Secrets and refuses where it does not.

Sources: `chart/Chart.yaml`, `deploy/values-prod.yaml`, `chart/templates/external-secrets.yaml`, `docs/adr/0153-the-app-chart-is-the-product.md`
-->

---

# What a production install leaves to the platform

<table class="plain tight">
<tr><td><strong>the platform's</strong></td><td><strong>the value that names it</strong></td><td><strong>what a pod shows it</strong></td></tr>
<tr><td>Postgres</td><td><code>postgres.externalHost</code></td><td>a login that lives one hour</td></tr>
<tr><td>object store (S3)</td><td><code>objectStore.externalEndpoint</code></td><td>the pod's token, exchanged for a session</td></tr>
<tr><td>OpenFGA</td><td><code>auth.fgaApiUrl</code></td><td>the pod's token</td></tr>
<tr><td>NATS JetStream, the bus</td><td><code>nats.url</code></td><td>the pod's token</td></tr>
<tr><td>OpenBao or Vault, the secret store</td><td><code>openbao.externalAddr</code></td><td>the pod's token</td></tr>
<tr><td>identity provider</td><td><code>auth.oidc.issuer</code></td><td>nothing: its public keys are read</td></tr>
<tr><td>telemetry gateway</td><td><code>observability.export.endpoint</code></td><td>the pod's token</td></tr>
<tr><td>Gateway</td><td><code>route.parentRefs</code></td><td>nothing: it calls the pods</td></tr>
<tr><td>External Secrets Operator</td><td>asked of the cluster at render</td><td>nothing: it writes the login's Secret</td></tr>
</table>

**Turned down: a bundled Postgres called "not production ready".** The platform already runs one, with backups. Development gets stand-ins from `deploy/fixtures`, each its own release. The engine that runs a user's jobs is named nowhere: it is a client.

<p class="src">deploy/values-prod.yaml · docs/adr/0228-the-chart-runs-no-postgres.md</p>

<!--
OpenFGA is the one exception among them: the chart carries it as a subchart that is on by default and off in the production overlay.

Sources: `deploy/values-prod.yaml`, `docs/adr/0228-the-chart-runs-no-postgres.md`, `docs/adr/0153-the-app-chart-is-the-product.md`, `chart/Chart.yaml`, `deploy/fixtures/README.md`
-->

---

# A wrong value stops the render, not the pod

<div class="cols wide-left">
<div>

<pre><code>$ helm template … --set replicaCount=2<i>1</i>
Error: values don't meet the specifications of the schema…
- at '': additional properties 'replicaCount' not allowed

$ helm template … --set vending.ttlSeconds=600<i>1</i>
- at '/vending/ttlSeconds': minimum: got 600, want 900

$ helm template … --set nats.url=nats://nats.internal:4222<i>2</i>
Error: … Refused on a real deployment …
  - nats.url names nats://nats.internal:4222, which is not
    tls://: every service and the stream Job present their
    ServiceAccount token to the bus in CONNECT …

$ helm template … --set postgres.egress=null<i>3</i>
Error: … networkPolicy.enabled denies every egress the chart
does not state, and these platform endpoints have none …
  - postgres.egress: the platform's Postgres at
    postgres.externalHost, dialed by catalog, catalog-rows,
    catalog-migrate, maintenance-worker</code></pre>

</div>
<div>

<ol class="marks">
<li>The values schema: a misspelt name is refused, not ignored.</li>
<li>A development setting on a real deployment. All of them are listed in one answer.</li>
<li>Two values that do not agree. In the cluster this would be a timeout with no reason given.</li>
</ol>

**Real** means the images come from a registry off the node, or the secret store is the platform's. The same list refuses sign-in switched off, a missing first administrator and an image tagged `dev`.

</div>
</div>

<p class="src">captured: helm template · chart/values.schema.json, chart/templates/prod-credentials.yaml, network-policy.yaml</p>

<!--
Argo CD renders the same way, so a refusal shows as a failed sync and the running release stays as it was.

`image.localImages=true` or a registry on localhost makes a deployment a local one, together with the development store.

Sources: `chart/values.schema.json`, `chart/templates/prod-credentials.yaml`, `chart/templates/network-policy.yaml`, `chart/templates/_helpers.tpl`
-->

---

# A new commit reaches the pods

![w:1100](assets/11-roll.svg)

**`maxUnavailable: 0`.** An old pod goes only when a new one is ready, so old code meets the new schema. CI therefore runs the previous release's image on it.

<p class="src">drawn from the chart and the code, not captured · chart/templates/catalog-migrate.yaml, services.yaml</p>

<!--
Drawn from the chart and the code. No rolling update was captured. 0050 is an example of a next revision, the newest today is 0049.

The Job is an Argo CD Sync hook with no ordering against the Deployments. Its own wait orders it: the pod's init container asks the
database. No sync wave is used, because a Job may need a secret that the same sync brings.

Two past revisions, 0039 and 0040, could not be shared by two images and were deployed inside a read-only window. Deck 10 has the
migrations themselves.

Sources: `chart/templates/catalog-migrate.yaml`, `chart/templates/services.yaml`, `services/catalog/src/catalog/core/schema.py`, `docs/adr/0196-an-install-from-git-converges-under-argo-cd.md`, `docs/OPERATORS.md`
-->

---

# Rolling back is a git revert, down to a floor

<div class="cols wide-left">
<div>

<pre><code>-- today: newest revision 0049, serves images from 0032 on

schema 0050, floor 0032<i>1</i>
$ python -m catalog.schema migrate
the catalog's database schema is at revision 0050
exit 0

schema 0050, floor 0050<i>2</i>
$ python -m catalog.schema migrate
the catalog's database schema is at revision 0050, which this
image does not know (its newest is 0049), and serves images
from revision 0050 on: a newer release migrated this database
past what this image is right for; run a release at least as
new as that revision
exit 1</code></pre>

</div>
<div>

<ol class="marks">
<li>The older image finds a newer schema that still serves it. The Job applies nothing and the pods start.</li>
<li>The newer release raised the floor. The Job fails, and a pod of the older image refuses to start.</li>
</ol>

**There are no down migrations.** The floor is one row in `sjobod.schema_floor`, and it only rises. A revision raises it when it breaks older images.

**Images are pinned in git.** A released chart names each image by digest; the development estate by commit:

```yaml
image:
  tags:
    lance-rest-catalog: "8529cd876"
```

</div>
</div>

<p class="src">captured: the command against Postgres 19, with 0050 written by hand · deploy/values-live-pins.yaml</p>

<!--
The two cases were made by setting the recorded revision and floor in the database, since no revision 0050 exists.

A running pod does not look again: it judged the schema when it started. That is why the old pods keep serving in a rolling update.

An image built before revision 0033 has no notion of a floor and refuses every schema newer than its own.

Sources: `services/catalog/src/catalog/core/schema.py`, `services/catalog/src/catalog/schema.py`, `services/catalog/src/catalog/migrations/versions/r0033_the_schema_records_the_oldest_image_it_serves.py`, `deploy/values-live-pins.yaml`, `docs/OPERATORS.md`
-->

---

# One token for each service a pod calls

<table class="plain tight">
<tr><td><strong>the token's audience</strong></td><td><strong>catalog</strong></td><td><strong>maintenance</strong></td><td><strong>migration Job</strong></td><td><strong>stream Jobs</strong></td><td><strong>model Job</strong></td><td><strong>console</strong></td></tr>
<tr><td><code>sjobod-openbao</code></td><td>yes</td><td>yes</td><td>yes</td><td></td><td></td><td></td></tr>
<tr><td><code>sjobod-object-store</code></td><td>yes</td><td>yes</td><td></td><td></td><td></td><td></td></tr>
<tr><td><code>sjobod-bus</code></td><td>yes</td><td>yes</td><td></td><td>yes</td><td></td><td></td></tr>
<tr><td><code>sjobod-otlp</code></td><td>yes</td><td>yes</td><td></td><td></td><td></td><td></td></tr>
<tr><td><code>sjobod-openfga</code></td><td>yes</td><td></td><td></td><td></td><td>yes</td><td></td></tr>
<tr><td><code>sjobod-catalog</code></td><td></td><td>yes</td><td></td><td></td><td></td><td></td></tr>
<tr><td>the Kubernetes API's own</td><td>yes</td><td></td><td></td><td></td><td></td><td></td></tr>
</table>

<div class="cols">
<div>

**A token shown to one is worthless at the others.** Each service is set up to accept its own audience only. If the bus leaked every token it is shown, none would open a table.

</div>
<div>

**No default token.** Every ServiceAccount has `automountServiceAccountToken: false`. The catalog's own Kubernetes token serves one purpose: to fetch the keys that service account tokens are checked with.

</div>
</div>

<p class="src">measured on the render: the projected volumes of every pod · chart/templates/security-sa.yaml</p>

<!--
The table is the chart's side. That OpenBao, the object store, the bus and OpenFGA refuse another audience is their own configuration, which
the platform applies, and it was not captured here. The catalog's own refusal is in deck 6.

The catalog column holds for catalog and catalog-rows, which run as the same ServiceAccount.

The Kubernetes token reads the issuer's discovery document through a ClusterRoleBinding to system:service-account-issuer-discovery.
Where the platform serves that document in public, `auth.serviceAccountIssuerPublic` removes the need.

The maintenance worker asks the catalog, never OpenFGA: deck 8.

Sources: `chart/templates/security-sa.yaml`, `chart/templates/services.yaml`, `chart/templates/maintenance.yaml`, `chart/templates/_helpers.tpl`
-->

---

# What such a token says

<div class="cols">
<div>

<p class="filename">the volume in the catalog's pod, as rendered</p>

<pre><code>- name: openbao-identity
  projected:
    sources:
    - serviceAccountToken:
        path: token
        audience: sjobod-openbao<i>1</i>
        expirationSeconds: 600<i>2</i></code></pre>

**Read again for each use.** The kubelet, the node's agent, writes a new token into the file before the old one ends. No code keeps a copy to renew.

**Nothing to leak from git, a value or the environment.** No container in the render takes a variable from a Secret.

</div>
<div>

<p class="filename">the claims of one, issued by a real API server</p>

<pre><code>{
  "iss": "https://127.0.0.1:52869",
  "sub": "system:serviceaccount:lakehouse:sjobod-sa-catalog",<i>3</i>
  "aud": ["sjobod-openbao"],<i>1</i>
  "iat": 1798370202,
  "exp": 1798370802,<i>2</i>
  "kubernetes.io": {
    "namespace": "lakehouse",
    "pod": { "name": "sjobod-catalog-7d9f8", … },<i>4</i>
    "serviceaccount": { "name": "sjobod-sa-catalog", … }
  }, …
}</code></pre>

<ol class="marks">
<li>Good at one service.</li>
<li>For ten minutes.</li>
<li>Who it is. In the catalog this account is <code>kubernetes~system:serviceaccount:…</code></li>
<li>Bound to one pod.</li>
</ol>

</div>
</div>

<p class="src">rendered: Deployment sjobod-catalog · captured: kubectl create token, bound to a pod of that spec</p>

<!--
The issuer in the capture is the test's API server. The pod was created from the rendered Deployment's template, under a made-up name.

A token bound to a pod stops counting as valid at Kubernetes when the pod is deleted. A service that only checks the signature and the
expiry, as the catalog does, accepts it until it expires.

Sources: `chart/templates/_helpers.tpl`, `packages/lakehouse/src/lakehouse/governed/projected_token.py`, `docs/adr/0170-the-catalogs-store-identity-is-its-serviceaccount.md`
-->

---

# Four services, four tokens, no stored password

![w:1110](assets/11-tokens.svg)

**Each answer ends too.** A login at OpenBao is made again at half its lease. So is the session at the object store. The one at the bus is replaced shortly before the server ends it.

<p class="src">drawn from the code, not captured · packages/lakehouse/src/lakehouse/governed/secrets.py · storage/store_session.py · events/bus.py</p>

<!--
Drawn from the code, with the lengths the production render sets. None of these logins was captured: no OpenBao ran, and the object store and
the bus were stand-ins. The bus session is replaced 30 s before its end.

The fifth audience, sjobod-otlp, works as OpenFGA's does: the token is the bearer of every telemetry export.

A login with a lease under 60 s or over one hour is refused by the catalog itself, so a store role written without a limit fails the
start instead of giving a token that lives for weeks.

At the bus the platform's signer checks the token and grants the session.

Between the release's own pods the token travels over plain http. Encrypting that hop is the platform's, through its network layer or a
service mesh. ADR 0220 records what is accepted where nothing encrypts it: a token read there can be replayed at its one service until it
ends.

Sources: `packages/lakehouse/src/lakehouse/governed/secrets.py`, `packages/lakehouse/src/lakehouse/storage/store_session.py`, `packages/lakehouse/src/lakehouse/events/bus.py`, `packages/lakehouse/src/lakehouse/governed/otlp_identity.py`, `docs/adr/0207-the-lakehouse-runs-no-dapr-and-each-pod-asks-the-bus-for-a-session.md`, `docs/adr/0220-pod-to-pod-transport-encryption-is-the-platforms.md`
-->

---

# Whom the secret store lets in, and to what

<div class="cols wide-left">
<div>

<p class="filename">ConfigMap sjobod-secret-store-identities, as rendered</p>

<pre><code>role-sjobod-catalog.json
{ "bound_service_account_names": ["sjobod-sa-catalog"],<i>1</i>
  "bound_service_account_namespaces": ["lakehouse"],
  "audience": "sjobod-openbao",
  "token_policies": ["sjobod-catalog"],
  "token_no_default_policy": true,
  "token_ttl": "15m", "token_max_ttl": "1h" }

policy-sjobod-catalog.json
{ "path": {
  "secret/data/signing-key-sjobod-sa-catalog": read,<i>2</i>
  "secret/data/signing-public-sjobod-sa-catalog": read,
  "secret/data/signing-public-sjobod-sa-maintenance": read,<i>3</i>
  "secret/data/commit-id-key": read,
  "auth/token/lookup-self": read } }

policy-sjobod-maintenance.json
{ "path": {
  "secret/data/signing-key-sjobod-sa-maintenance": read,<i>4</i>
  "secret/data/signing-public-sjobod-sa-catalog": read, … } }</code></pre>

</div>
<div>

<ol class="marks">
<li>One account in one namespace may take this role.</li>
<li>The catalog reads its own private signing key.</li>
<li>Of maintenance it reads the public key alone, to check a signature. Deck 7 uses both.</li>
<li>Maintenance has the mirror image. Neither can sign as the other.</li>
</ol>

**The chart writes this down and applies none of it.** Whoever applied it would hold the store's administrator credential. The platform's operator applies it, and the render waits for their word:

```yaml
signing: { provisioned: true }
```

</div>
</div>

<p class="src">rendered · chart/templates/secret-store-identities.yaml, signing-provisioned.yaml</p>

<!--
In the rendered policy each path holds {"capabilities": ["read"]}, written as `read` on the slide, and the order is changed.

The object store's policies and the bus's permissions are rendered the same way, as sjobod-object-store-identities and
sjobod-nats-permissions, for the platform to apply. The chart does not check that they were applied. `provisioned: true` is somebody's
statement.

In development the fixture's own Job seeds the store.

Sources: `chart/templates/secret-store-identities.yaml`, `chart/templates/signing-provisioned.yaml`, `chart/templates/object-store-identities.yaml`, `chart/templates/nats-permissions.yaml`, `docs/adr/0196-an-install-from-git-converges-under-argo-cd.md`
-->

---

# A database login that lives one hour

![w:1080](assets/11-database-login.svg)

<div class="cols">
<div>

Every 900 s the External Secrets Operator asks OpenBao for a new login and writes it to a Secret, which the pod mounts as a file. OpenBao runs:

```sql
CREATE ROLE "{{name}}" LOGIN PASSWORD '{{password}}'
  VALID UNTIL '{{expiration}}' IN ROLE sjobod_catalog; …
```

</div>
<div>

**The render does this sum.** With `refreshSeconds=3500`:

```text
pool.recycleSeconds (900) + credentials.refreshSeconds (3500)
+ 120 + catalog.requestDeadlineSeconds (300) is not under
credentials.ttlSeconds (3600): a … connection … could serve
a request past the credential's end
```

</div>
</div>

<p class="src">the message: captured from helm template · the times: from the rendered values, no login was captured · chart/templates/external-secrets.yaml</p>

<!--
Not captured: no External Secrets Operator, OpenBao or kubelet ran. The axis is the worst case the render allows for, with the rendered
values. The statement is the rendered one; … is a second statement, which ends the sessions of roles already dropped. OpenBao drops the
login's role when its lease ends.

This is the one credential of the catalog that is a Kubernetes Secret, made in the cluster by the External Secrets Operator and never in
git or in the chart. 120 s is what the chart allows for the kubelet to update the mounted file.

VaultDynamicSecret logs in as the pod's own ServiceAccount, sjobod-sa-catalog, not as the operator's. Maintenance has a login of its own
in the same way. The migration Job takes its login straight from the store and ends it when it is done.

What each role may do in the database is in deck 10.

Sources: `chart/templates/external-secrets.yaml`, `chart/templates/secret-store-identities.yaml`, `chart/values.yaml`, `packages/lakehouse/src/lakehouse/database.py`
-->

---

# Every connection is written down

<div class="cols">
<div>

<pre><code>kind: NetworkPolicy
metadata: { name: sjobod-default-deny }
spec:
  podSelector: {}<i>1</i>
  policyTypes: [Ingress, Egress]
---
metadata: { name: sjobod-allow-postgres-egress }
spec:
  podSelector:
    matchExpressions:
    - key: app.kubernetes.io/component
      operator: In
      values: [catalog, catalog-rows,
               catalog-migrate, maintenance-worker]<i>2</i>
  policyTypes: [Egress]
  egress:
  - to: [{ ipBlock: { cidr: 10.0.1.40/32 } }]<i>3</i>
    ports: [{ port: 5432, protocol: TCP }]</code></pre>

</div>
<div>

<ol class="marks">
<li>Every pod of the namespace, in both directions: nothing.</li>
<li>Then one rule for each platform service a pod calls, naming the pods.</li>
<li>The address is the environment's to state.</li>
</ol>

**The console may open no connection at all.** It serves files. The browser makes the calls.

**`catalog-rows` takes calls from `catalog` alone.** Port 2333 of `catalog` is open to any source, because the Gateway stands outside the namespace. There the token decides.

**Kubernetes does not say when a policy has no effect.** A network plugin without support for them ignores all 17 in silence. The runbook has a probe to run after an install.

</div>
</div>

<p class="src">rendered, not seen enforced: no network plugin ran · chart/templates/network-policy.yaml</p>

<!--
An API server accepted the 17 policies. That they stop a connection was not captured, since no pod and no network plugin ran.

The two manifests are written shorter than rendered: apiVersion and labels are left out and lists are on one line.

Pods may also call each other inside the namespace, except into catalog-rows and out of the console. All but the console may ask the cluster's DNS.

Sources: `chart/templates/network-policy.yaml`, `deploy/values-prod.yaml`, `docs/runbooks/RUNBOOK-prod-install.md`
-->

---

# One hostname, and no proxy of our own

![w:1060](assets/11-route.svg)

<div class="cols">
<div>

```yaml
kind: HTTPRoute
metadata: { name: sjobod-api }
spec:
  parentRefs: [{ name: edge, namespace: gateway }]
  hostnames: [lakehouse.example.com]
  rules:
  - matches:
    - path: { value: /api/catalog/v1, … }
    - path: { value: /api/catalog/management/v1, … }
    backendRefs: [{ name: sjobod-catalog, port: 2333 }]
```

</div>
<div>

**The longer path wins**, so `/` can go to the console on the same name. The browser then calls the API at its own origin, and no cross-origin rule is needed.

**The Gateway authenticates nobody for us.** Every 401 and 403 comes from the catalog.

**Turned down: Ingress with annotations.** They tie the chart to one controller.

</div>
</div>

<p class="src">rendered, no Gateway ran · chart/templates/route.yaml, console.yaml · docs/adr/0165-the-edge-is-the-platforms-gateway-api.md</p>

<!--
The route is the rendered one. No request through a Gateway was captured.

The catalog strips /api/catalog itself, so the same path works behind any Gateway. In the full manifest each path has type PathPrefix.

A route with no hostname would claim every name the Gateway's listener accepts, so a real deployment without `route.hostnames` is refused
at render.

Sources: `chart/templates/route.yaml`, `chart/templates/console.yaml`, `chart/templates/_helpers.tpl`, `docs/adr/0165-the-edge-is-the-platforms-gateway-api.md`
-->

---

# What a catalog pod may do on its node

<div class="cols">
<div>

<pre><code>spec:
  serviceAccountName: sjobod-sa-catalog
  securityContext:
    runAsNonRoot: true<i>1</i>
    seccompProfile: { type: RuntimeDefault }<i>2</i>
    fsGroup: 10001
  containers:
  - name: catalog
    securityContext:
      allowPrivilegeEscalation: false
      readOnlyRootFilesystem: true<i>3</i>
      capabilities: { drop: [ALL] }<i>2</i>
    volumeMounts:
    - { name: tmp, mountPath: /tmp }<i>3</i>
    resources:
      requests: { cpu: 200m, memory: 512Mi }
      limits: { cpu: "2", memory: 960Mi }<i>4</i>
  topologySpreadConstraints:
  - { topologyKey: kubernetes.io/hostname,
      maxSkew: 1, … }<i>5</i></code></pre>

</div>
<div>

<ol class="marks">
<li>A container that would run as root is not started.</li>
<li>No Linux capability, and the runtime's filter on system calls.</li>
<li>Code cannot be changed on disk. <code>/tmp</code> is an empty volume of at most 2 GiB.</li>
<li>Past this limit the kernel ends the process. The doors that read whole rows run in <code>catalog-rows</code>, with 3 GiB, so a large read there leaves describe and commit standing.</li>
<li>Two replicas at least, spread evenly over the nodes.</li>
</ol>

**Every container of the release** drops its capabilities and has a read-only file system. All pods but those of the two stream Jobs also refuse root.

**No replica count is written here.** The autoscaler keeps two or three pods, at 70 percent CPU, and Argo CD would fight it over a number. A disruption budget keeps one pod up while a node is drained.

</div>
</div>

<p class="src">rendered with values-prod.yaml: Deployment sjobod-catalog, shortened · chart/templates/services.yaml</p>

<!--
The manifest is rendered and an API server accepted it. No pod ran, so a refusal by the kubelet or the kernel was not captured.

The pod shown fits Kubernetes' "restricted" pod security standard. The two stream Jobs (nats-stream and nats-stream-retire) do not: they
set every other field here, and no runAsNonRoot. The model Job sets it on the pod, the rest on pod and container.

ADR 0239 records why the row doors have pods of their own; deck 4 has the split.

Sources: `chart/templates/services.yaml`, `chart/templates/_helpers.tpl`, `chart/templates/ha.yaml`, `deploy/values-prod.yaml`, `docs/adr/0239-the-doors-that-read-or-rewrite-rows-run-in-pods-of-their-own.md`
-->

---

# Stopping a pod without losing a request

![w:1080](assets/11-stopping.svg)

<div class="cols">
<div>

```yaml
terminationGracePeriodSeconds: 315
lifecycle: { preStop: { exec: { command:
  [sh, -c, sleep 5] } } }
args: […, uvicorn, …, --timeout-graceful-shutdown=300]
```

</div>
<div>

**315 = 5 + 300 + 10.** 5 s for the Services to stop sending here, 300 s because no request may run longer, 10 s to close. The chart adds them up from `requestDeadlineSeconds`, so raising the deadline raises the grace.

</div>
</div>

<p class="src">the numbers: rendered · the course: drawn, not captured · chart/templates/_helpers.tpl, lance.deadlineGrace · packages/lakehouse/src/lakehouse/process/draining.py</p>

<!--
Not captured: no pod was stopped. The picture is drawn from the rendered numbers and the code.

Kubernetes sends SIGTERM when preStop has ended, 5 s in. At SIGTERM the process marks itself draining at once, so /readyz answers not ready during the whole drain.

Not on the slide: the startup probe gives a catalog 30 tries 10 s apart. The liveness probe asks /livez every 20 s and restarts the pod
after three misses. Probes have a port of their own, 2334. What readiness asks, and what an outage does to it, is in deck 12.

Sources: `chart/templates/_helpers.tpl`, `chart/templates/services.yaml`, `chart/values.yaml`, `packages/lakehouse/src/lakehouse/process/draining.py`
-->

---

# A grant, written in git

<div class="cols">
<div>

<p class="filename">what a person commits</p>

```yaml
apiVersion: sjobod.dev/v1alpha1
kind: LakehouseGrant
metadata:
  name: split-writes-silver
  namespace: sjobod-operator
spec:
  target:
    namespace:
      warehouseRef: { name: research }
      path: [silver]
  relation: writer
  principal: kubernetes~system:serviceaccount:
    audio-pipeline:split-recordings
```

**Four kinds:** `LakehouseProject`, `LakehouseWarehouse`, `LakehouseRole`, `LakehouseGrant`. Tables are not declared: a job makes them.

</div>
<div>

<p class="filename">what the operator writes back</p>

<pre><code>metadata:
  finalizers: [sjobod.dev/grant]
status:
  observedGeneration: 1<i>1</i>
  conditions:
  - type: Ready
    status: "True"
    reason: Declared
    message: the catalog holds the grant of writer
      to … as declared, managed by git
  - { type: Drifted, status: "False", … }
  - { type: CatalogAnswered, status: "True", … }
  …
  granted:<i>2</i>
    id: research$silver
    object: namespace:4c7966e6-dd87-…
    user: user:kubernetes~system%3A…</code></pre>

<ol class="marks">
<li>The version of the spec this is about.</li>
<li>The tuple it made, so a delete can take back that one.</li>
</ol>

</div>
</div>

<p class="src">captured: kubectl get lakehousegrant split-writes-silver -o yaml · operator/api/v1alpha1/lakehousegrant_types.go</p>

<!--
The principal is one string, broken here over two lines to fit. The status is shortened: Waiting and Conflict are the two conditions left
out.

The grant's spec is fixed after creation. Another grant is another resource.

The estate's own grants, the first administrator and the services' roles, are not here: the chart declares them and the catalog itself
makes them so (deck 6). The operator's own role is one of those, so the operator cannot raise itself.

Sources: `operator/api/v1alpha1/lakehousegrant_types.go`, `operator/api/v1alpha1/declaration_types.go`, `chart/templates/catalog-declaration.yaml`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

# The loop that makes it so

<div class="cols wide-left">
<div>

<pre><code>func (r *LakehouseGrantReconciler) Reconcile(ctx, req) … {
    var grant sjobodv1alpha1.LakehouseGrant
    if err := r.Get(ctx, req.NamespacedName, &amp;grant); err != nil { … }<i>1</i>
    …
    if holder := holderOf(&amp;grant, others, GrantFinalizer); holder != nil {
        return r.declarations().yield(…)<i>2</i>
    }
    if !grant.DeletionTimestamp.IsZero() {
        return r.declarations().finish(…)<i>3</i>
    }
    resolved, waiting, err := r.resolve(ctx, &amp;grant, …)
    …
    if !waiting.none() {
        return ctrl.Result{RequeueAfter: r.declarations().next()}, …<i>4</i>
    }
    if err := r.declarations().hold(ctx, &amp;grant, GrantFinalizer); … <i>5</i>
    return r.converge(ctx, &amp;grant, resolved.access)<i>6</i>
}</code></pre>

</div>
<div>

<ol class="marks">
<li>Read what git says now. The event that woke the loop carries a name and nothing else.</li>
<li>Another resource already holds this grant, or is older: change nothing.</li>
<li>Being deleted: revoke, then let go.</li>
<li>Its warehouse is not ready yet: come back later.</li>
<li>Take hold before the first change, so a delete cannot slip past.</li>
<li>Ask the catalog, write what is missing.</li>
</ol>

**It keeps no list of its own.** Killed at any line, it starts again from line 1. If the catalog does not answer, it tries again after 5 ms, then waits twice as long each time, up to 300 s.

</div>
</div>

<p class="src">operator/internal/controller/lakehousegrant_controller.go · Reconcile</p>

<!--
A refusal is an answer. It is tried again at the next recheck, after 300 to 360 s.

The error branches are left out where … stands, and the types of the parameters.

The operator's whole reach: its Kubernetes Role names its own four kinds, events and its leader lease, in the namespaces it watches. It may
read no Secret. At the catalog it presents its pod's token, and its role `operator` may create projects, warehouses and roles and grant on
them, and read no data. Two replicas run, and the holder of the lease is the one that works.

Sources: `operator/internal/controller/lakehousegrant_controller.go`, `operator/internal/controller/declaration.go`, `operator/charts/sjobod-operator/templates/rbac.yaml`, `operator/charts/sjobod-operator/values.yaml`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# What a resource can report

![w:1100](assets/11-conditions.svg)

**An outage does not turn Ready off.** Resources that wait for this one would all stop at one dropped connection. `CatalogAnswered` says it instead, and `Ready` keeps what the catalog last said.

**Argo CD shows the same.** Its health check reads `Ready`: Refused and Conflict are *Degraded*, and every other wait is *Progressing*.

<p class="src">drawn from the code · operator/internal/controller/declaration.go · answered, awaiting, drifted, yield, finish</p>

<!--
Drawn from the code. Each box was also seen in the capture, Drifted with Found only as its
Warning event. The dashed arrows were not. These are conditions, so several can stand at once; the picture shows the one
that matters to a reader.

Ready stays through an outage only when it was already true for this version of the spec. A resource that was not Ready reports
CatalogUnreachable.

The health check is an artefact for the platform to merge into Argo CD's configuration. Without it Argo CD calls each of these resources
Healthy. A missing role of the operator is Degraded too.

Sources: `operator/internal/controller/declaration.go`, `deploy/argocd/lakehouse-health.yaml`
-->

---

# Alice revokes what git declares

![w:1060](assets/11-drift.svg)

<div class="cols">
<div>

```text
POST …/namespace/research$silver/access/revoke   (Alice)
200 { "relation": "writer", "changed": true, … }

Warning  Drifted  the catalog differed from the
declaration: the grant had been revoked and was made again
```

</div>
<div>

**The door lets Alice through.** They administer the project, and the grant is gone at once, without a commit. **It holds until the next recheck**, at most 6 minutes away by default. To end the grant, take it out of git.

**A warehouse's own settings are locked.** Alice's `deactivate` got 403: *declared in git, which owns its status, deletion protection…*

</div>
</div>

<p class="src">captured, with a recheck of 5 s in place of 300 s · operator/internal/controller/lakehousegrant_controller.go, converge</p>

<!--
The seconds are the capture's clock. The recheck is spread by up to a fifth, so that all resources are not read at the same moment.

At a recheck the operator reads the declared grants first and writes only what is missing, because the catalog keeps an audit record of every write.

Sources: `operator/internal/controller/lakehousegrant_controller.go`, `operator/internal/controller/declaration.go`, `services/catalog/src/catalog/api/authz/object_grants.py`, `docs/OPERATORS.md`
-->

---

# Five declarations that change nothing

<table class="plain tight">
<tr><td><strong>what was applied</strong></td><td><strong>reason</strong></td><td><strong>what the status, or kubectl, said</strong></td></tr>
<tr><td>a grant on a namespace nobody has made</td><td><code>NamespaceMissing</code></td><td>the catalog holds no namespace "research$silver"; the grant is made once it does</td></tr>
<tr><td>project <code>stations</code>, which Alice made by hand</td><td><code>NotDeclaredByGit</code></td><td>project "stations" stands and git does not declare it; set adopt: true to take it over</td></tr>
<tr><td>project <code>research</code>, from namespace <code>team-audio</code></td><td><code>NotAllowed</code></td><td>namespace team-audio is not allowed to declare project "research" …; this resource changes nothing</td></tr>
<tr><td>a grant of the relation <code>sing</code></td><td><code>Refused</code></td><td>…: 'sing' is not a grantable rung on project</td></tr>
<tr><td>a grant with two targets</td><td></td><td>is invalid: spec.target: … a target is exactly one of projectRef, warehouseRef and namespace</td></tr>
</table>

**The third one matters most.** The catalog sees one operator, whoever wrote the resource. So the operator's chart lists the ids each Kubernetes namespace may declare, here `audio-*` for `team-audio`, and no request is sent for any other.

<p class="src">captured: status.conditions, and kubectl's answer for the last · operator/internal/controller/scope.go</p>

<!--
The last is refused by the Kubernetes API server, from a rule in the resource definition, before the operator sees it.

A sixth was captured too. The test's object store does not enforce the scope of a credential, and with vending on the catalog refused to
register a warehouse on it: "its object store failed the storage probe (write_outside_refused, …)". The warehouse resource reported Refused
with that text.

Sources: `operator/internal/controller/scope.go`, `operator/internal/controller/declaration.go`, `operator/api/v1alpha1/lakehousegrant_types.go`, `operator/charts/sjobod-operator/values.yaml`, `services/catalog/src/catalog/api/v1/endpoints/warehouses.py`
-->

---

# Deleting the resource, and what stays

![w:1010](assets/11-delete.svg)

<div class="cols">
<div>

**A grant the operator made goes.** Captured: 0.3 s from the delete to the tuple's end. If the catalog is away, the resource stays, marked, until the revoke is answered. A grant somebody had already made at a door is left to them.

</div>
<div>

**A project or warehouse stays**, with its tables, and becomes editable by hand. `deletionPolicy: Delete` must be written out, and the catalog still refuses to delete what is protected or not empty.

</div>
</div>

<p class="src">traced: the revoke · operator/internal/controller/declaration.go, finish, hold, letGo</p>

<!--
A project resource also waits for what names it. Captured: "waits for the resources that name it to be deleted first: warehouse research,
grant refused".

ADR 0235 turned down deleting data when a declaration goes: a mistaken delete, or a pruning sync, would take the tables with it.

An answer of "not found" is not trusted alone. The operator first proves that it still holds its role, because a caller without it gets the
same answer.

Sources: `operator/internal/controller/declaration.go`, `operator/internal/controller/lakehousegrant_controller.go`, `operator/api/v1alpha1/lakehousewarehouse_types.go`, `docs/adr/0235-the-sjobod-operator-declares-projects-warehouses-roles-and-grants-as-kubernetes-resources.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
