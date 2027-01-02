# Production install runbook

The ordered first install of the Sjöbod lakehouse into a production cluster. Each step names what to do, the exact value
or command, how to check it before the next step, and the guard that refuses the render when the step is skipped.

The install is GitOps: the estate is the released chart plus a values file in the platform's git, applied by Argo CD.
No step edits live state by hand. The chart takes no credential as a value, renders no platform service, and refuses
a production render until every platform endpoint is named and every out-of-chart provisioning is attested
([architecture/deployment.md](../architecture/deployment.md) § Prerequisites, [ADR 0153](../adr/0153-the-app-chart-is-the-product.md)).

**Conventions.** The release is `sjobod` (every name below, `sjobod-sa-catalog` and so on, is `<release>-…`; the repo's own
checks render release `sjobod`). `<ns>` is the namespace the release installs into; it is part of every ServiceAccount
subject (`system:serviceaccount:<ns>:sjobod-sa-<component>`), so every offline render below passes `-n <ns>`. `X.Y.Z` is
the lakehouse release (tag `lakehouse-vX.Y.Z`). `<owner>/<name>` is the GitHub repository whose release workflow cut it,
and `<registry>` the registry path it published to, `ghcr.io/<owner>` (deployment.md § Releases). `<env>.yaml` is the
environment's own values file, layered over `deploy/values-prod.yaml`.

Where the repository states no procedure for a platform service (how the platform installs its NATS, writes into its
Vault, configures its S3), this runbook says **the platform's procedure** and names only what Sjöbod requires of the
result.

## 0 · Cluster capabilities

| Capability | Sjöbod's requirement | Check | If missing |
|---|---|---|---|
| Gateway API Gateway | A conformant implementation serving Core matches; a Gateway Sjöbod's routes attach to (`route.parentRefs`), allowing request bodies of 256 MiB (`catalog.maxBodyBytes`; Gateway policy, ADR 0165) | `kubectl get gateway -A` lists the Gateway you will name | `route.yaml`: `route.parentRefs must name the Gateway …` |
| A NetworkPolicy-enforcing CNI | `deploy/values-prod.yaml` sets `networkPolicy.enabled: true` (default-deny); a CNI that ignores NetworkPolicy leaves the estate open with no error | The negative probe in step 7 | Nothing refuses: the policies render and are silently not enforced |
| The cluster's ServiceAccount issuer | Its `iss` is what `auth.serviceAccountIssuer` names (default `https://kubernetes.default.svc.cluster.local`); OpenFGA, the S3 STS, the bus signer and the OTLP gateway verify pod tokens against it | `kubectl get --raw /.well-known/openid-configuration` and compare `issuer` | Every FGA, store, bus and telemetry login is refused at runtime |
| Whether that issuer is public | A managed cluster's (EKS, GKE, AKS) answers anyone over a publicly trusted certificate: set `auth.serviceAccountIssuerPublic: true`. k3s's and kubeadm's answers only a token over the cluster's own CA: leave it `false` | `curl -fsS <issuer>/.well-known/openid-configuration` from outside the cluster, with no token, answers the document | Set wrongly, the catalog cannot fetch the issuer's keys and refuses every service's token |

## 1 · Platform services

Install each on its own release, by the platform's procedure. Sjöbod names each by reference; development installs the
tested version of each from `deploy/fixtures/<name>` (each fixture's `fixture.env` or chart pins it).

| Service | What Sjöbod requires of it | Sjöbod value that names it | Tested version / reference |
|---|---|---|---|
| **External Secrets Operator** | Serves `external-secrets.io/v1` and `generators.external-secrets.io/v1alpha1` (`VaultDynamicSecret`); its ServiceAccount is the one `externalSecrets.serviceAccount` / `externalSecrets.namespace` name (default `external-secrets` / `external-secrets`) | — | `deploy/fixtures/external-secrets/fixture.env` |
| **Vault or OpenBao** | https; KV v2 at `externalSecrets.kvMount` (`secret`); Kubernetes auth at `externalSecrets.kubernetesAuthPath` (`kubernetes`) against this cluster; a database secrets engine at `postgres.catalog.credentials.mount` (`database`) that reaches the Postgres | `openbao.externalAddr`, `openbao.ca.configMap` for a private CA, `openbao.egress` | deployment.md § the secret store |
| **NATS JetStream** | NATS 2.15.4; JetStream on a file store; a cluster of at least `nats.streamReplicas` (3) nodes; TLS on the client port, `tls { handshake_first: true }` or `auto`; operator mode with one APP account holding JetStream and every Sjöbod user and an AUTH account whose auth callout is the platform's **signer**; the signer checks a pod's token by TokenReview for `nats.auth.audience` (`sjobod-bus`) and answers with a session of at most `nats.auth.sessionSeconds` signed by a key scoped to the user's row of ConfigMap `sjobod-nats-permissions` | `nats.url` (`tls://`), `nats.ca.configMap`, `nats.egress` | `deploy/fixtures/nats`; [OPERATORS.md § 7](../OPERATORS.md) |
| **Postgres** | Version 19 (16 is the floor); TLS with a certificate valid for `postgres.externalHost`, which every client verifies in full; connections for the catalog's pools (OPERATORS.md § 9 sizes them); backups | `postgres.externalHost`, `postgres.egress`, `postgres.tls.ca.configMap` for a private CA | `deploy/fixtures/postgres`; [OPERATORS.md § 9](../OPERATORS.md) |
| **OpenFGA** | OpenFGA HA, https, OIDC authn against the cluster's ServiceAccount issuer for audience `sjobod-openfga`, admitting the two subjects step 2 lists; its own datastore is the platform's, and Sjöbod does not name it | `auth.fgaApiUrl`, `auth.fgaEgress` | deployment.md § Prerequisites in production: the platform's Postgres, and OpenFGA |
| **S3 + STS** | Trusts the cluster's ServiceAccount issuer for `objectStore.identity.audience` (`sjobod-object-store`; `sts.amazonaws.com` on AWS) and grants each workload's subject the policy step 2 renders; answers STS `AssumeRoleWithWebIdentity` at the same address (the chart sets `*_S3_STS_ENDPOINT` to `objectStore.externalEndpoint`); delivers every object write of every Sjöbod bucket (`s3:ObjectCreated:*`) to the bus subject `store.events`, kept through a bus outage | `objectStore.externalEndpoint` (https), `objectStore.egress`, `objectStore.identity.roleArns.*` on AWS | `.claude/skills/sjobod-rustfs` (what Sjöbod demands of a store) |
| **The IdP** | An https OIDC issuer; issues tokens with audience `auth.oidc.audience` (`sjobod-lakehouse`) to the clients it trusts, through `auth.oidc.audienceScope`; registers the console's public client (`console.oidc.clientId`, `sjobod-console`: PKCE, no secret, redirect `https://<host>/auth/callback`) | `auth.oidc.issuer`, `auth.oidc.idpId`, `auth.oidc.egress` (and `connectors`/`subjectClaims`/`providers` as its shape needs) | deployment.md § Development stand-ins, Dex fixture |
| **OTLP gateway** | OTLP/HTTP, https; admits a token of `observability.identity.audience` (`sjobod-otlp`) signed by the cluster's issuer; routes the `lance.audit` instrumentation scope to a store that refuses unauthenticated writes and deletes, admits that scope only from the two lakehouse ServiceAccounts, and counts what it admits | `observability.export.endpoint`, `observability.export.egress` | deployment.md § Prerequisite: an OTLP gateway; `deploy/fixtures/observability` |
| **Alert evaluator** | Loads `deploy/alerting/rules.yml` (Prometheus rule-file format) | — | Prove the file with `make alert-rules-check` before loading |
| **Argo CD** | Can read the chart registry and the platform's git | — | the `gitops-from-empty` lane installs v3.6.7 (`.dagger/gitops.go`) |

Verify each by its own procedure before step 2. Sjöbod's own reading of each comes in step 7.

## 2 · Render the provisioning documents (offline)

The chart renders, in every mode, the documents the platform provisions from. Render them offline from the release's
chart with the namespace you will install into. The attestation flags are set here only so the render completes;
they are attested in git in step 3, after the provisioning they stand for.

```bash
bash scripts/helm.sh template sjobod oci://<registry>/charts/sjobod --version X.Y.Z -n <ns> \
  -f deploy/values-prod.yaml -f <env>.yaml \
  --api-versions external-secrets.io/v1/ExternalSecret --api-versions generators.external-secrets.io/v1alpha1/VaultDynamicSecret \
  --set signing.provisioned=true --set nats.auth.provisioned=true --set objectStore.events.provisioned=true \
  --show-only templates/secret-store-identities.yaml \
  --show-only templates/object-store-identities.yaml \
  --show-only templates/nats-permissions.yaml \
  --show-only templates/catalog-declaration.yaml > provisioning.yaml
```

`<env>.yaml` needs the step 4 values filled for this render to pass. The platform's OpenFGA admits two subjects, the
catalog and the hook that publishes the model (`lance.openfgaSubjects`): `system:serviceaccount:<ns>:sjobod-sa-catalog`
and `system:serviceaccount:<ns>:sjobod-sa-hooks`.

| Document | Keys | Who provisions from it |
|---|---|---|
| `sjobod-secret-store-identities` | `role-<name>.json`, `policy-<name>.json` for `sjobod-catalog`, `sjobod-maintenance`, ESO's `lance-infra` (`externalSecrets.role`) and the database credentials' `sjobod-database-catalog`, `sjobod-database-maintenance` and `sjobod-database-migrator`; `database-role-<name>.json` for the engine roles `sjobod-catalog`, `sjobod-maintenance` and `sjobod-migrator` | The secret store's operator |
| `sjobod-object-store-identities` | `sjobod-sa-catalog.json`, `sjobod-sa-maintenance.json` (one canned policy per workload) | The object store's operator |
| `sjobod-nats-permissions` | `permissions.json`: the audience, `sessionSeconds`, each session user's ServiceAccount, publish and subscribe lists | The bus signer's operator |
| `sjobod-catalog-declaration` | `declaration.json`: the estate's administrator and its services' roles | Nobody: the catalog converges it; read it to see who administers the estate |

## 3 · Provision identities and secrets, then attest

Every row is the platform's procedure; the "Applied as" column gives the form the development seed uses
(`chart/templates/openbao-seed.yaml`) where one exists. Nothing here is a chart value.

| # | Provision | Applied as | Check | Guard if absent |
|---|---|---|---|---|
| 3.1 | Each store role and policy from `sjobod-secret-store-identities`: every app role bound to its ServiceAccount in `<ns>`, audience `sjobod-openbao`, `token_ttl` 15m / `token_max_ttl` 1h (a database role's tokens live as long as the credential they read); ESO's role bound to ESO's ServiceAccount | `bao policy write <name> policy-<name>.json`; `bao write auth/kubernetes/role/<name> @role-<name>.json` | `kubectl create token sjobod-sa-catalog -n <ns> --audience sjobod-openbao`, logged in at `auth/kubernetes/login` as `sjobod-catalog`, reads `signing-key-sjobod-sa-catalog` and is refused `signing-key-sjobod-sa-maintenance` (OPERATORS.md § 6 "Reading it back"); possible only once the ServiceAccount exists, so repeat it in step 7 | None at render; each service fails its start closed after about two minutes, naming its role |
| 3.2 | For each signing identity (`sjobod-sa-catalog`, `sjobod-sa-maintenance`): `signing-public-<key>` (field `keys`: its public NKEY) **before** `signing-key-<key>` (field `seed`: its NKEY user seed). `nk -gen user -pubout` prints a pair | `bao kv put secret/signing-public-<key> keys=<public>`, then `bao kv put secret/signing-key-<key> seed=<seed>` | Both read back under the store's admin login | `signing-provisioned.yaml`: `The event signing keys are not provisioned: …` (lists the names) |
| 3.3 | `commit-id-key` (field `key`): the catalog's key for deriving each announcement's run id; the dev seed writes 32 random bytes as 64 hex characters | `bao kv put secret/commit-id-key key=<64 hex>` | It reads back; the catalog's policy in 3.1 names `secret/data/commit-id-key` | None at render; the catalog's read fails at runtime |
| 3.4 | The catalog's database: the DBA creates `postgres.catalog.database` (`catalog`), its three base roles, the issuer `sjobod_issuer` and the session ender; the store's operator then writes the engine's connection as the issuer and each `database-role-<name>.json`, and rotates the issuer's password so that only the store holds it | `deploy/fixtures/postgres/chart/files/provision.sql`, then the `bao write database/…` lines of OPERATORS.md § 9 | `bao read database/creds/sjobod-migrator` issues a login; after step 6 the Job `sjobod-catalog-migrate-r<rev>` succeeds and the ExternalSecrets `sjobod-database-catalog` and `sjobod-database-maintenance` are Ready | None at render; the migration Job fails, and no catalog pod starts without its schema |
| 3.5 | `nats-user-monitor` and `nats-user-object-store` (fields `jwt`, `seed`), each issued by the bus's operator with its row of `nats.auth.users`; the signer admits each session user (`admin`, `catalog`, `maintenance-worker`) by `sjobod-nats-permissions` | The platform's procedure (OPERATORS.md § 7 "Production") | The bus's `/connz?auth=true` in step 7 | `nats-provisioned.yaml`: `The bus users are not provisioned: …` (lists the users) |
| 3.6 | The object store: the root bucket `objectStore.bucket` (`lance-catalog`) and any `objectStore.buckets`; the issuer trust for `objectStore.identity.audience`; each `sjobod-sa-<component>.json` as the policy for subject `system:serviceaccount:<ns>:sjobod-sa-<component>` (on AWS: an IAM OIDC provider and one role per account, named in `objectStore.identity.roleArns.<component>`) | The platform's procedure | After step 6, the catalog's log has `store_session_issued` | None at render; every store session is refused |
| 3.7 | Store events: every Sjöbod bucket delivers `s3:ObjectCreated:*` to `store.events` as the bus user `object-store`. Warehouse buckets the catalog creates later need the same (step 7 reads it) | The platform's procedure | Maintenance's hourly audit (step 7) | `object-store-events-provisioned.yaml`: `The object store's events are not provisioned: …` |
| 3.8 | OpenFGA admits the subjects from step 2, audience `sjobod-openfga`, issuer `auth.serviceAccountIssuer` | The platform's procedure | The `sjobod-openfga-model` Job's log in step 7 | None at render; the Job exits 1 on a 401/403 |

No secret holds an object-store key, a telemetry credential, an IdP client secret or a store root (deployment.md).

**Attest** in `<env>.yaml`, committed to the platform's git once 3.2, 3.5 and 3.7 hold:

```yaml
signing: {provisioned: true}
nats: {auth: {provisioned: true}}
objectStore: {events: {provisioned: true}}
```

## 4 · The values file

Copy `deploy/values-prod.yaml` from the tag `lakehouse-vX.Y.Z` into the platform's git and layer `<env>.yaml` over it.
values-prod already sets auth on, OpenFGA, Postgres, the dev store, Dex and the dev OpenBao off, NetworkPolicy on,
two replicas and PDBs, the memory of the catalog's pods, and `observability.enabled`.

**Every value the production render refuses empty:**

| Value | Example shape | Guard |
|---|---|---|
| `openbao.externalAddr` | `https://vault.internal:8200` | `_helpers.tpl` `lance.platformStoreAddr` (required, https only) |
| `nats.url` | `tls://nats.internal:4222` | `lance.natsUrl` (required); `prod-credentials.yaml` (`tls://` only) |
| `objectStore.externalEndpoint` | `https://s3.<region>.amazonaws.com` | `lance.s3Endpoint`; `prod-credentials.yaml` (https only) |
| `auth.fgaApiUrl` | `https://fga.internal` | `lance.openfgaUrl`; `prod-credentials.yaml` (https only) |
| `auth.oidc.issuer` | the IdP, https | `_helpers.tpl` (required; https without Dex) |
| `auth.oidc.idpId` | `corp` | `auth.oidc.idpId must name the idp id …` |
| `auth.bootstrapAdmin` | The first estate admin, `<idp-id>~<subject>` (deployment.md § The first estate admin) | `prod-credentials.yaml` |
| `postgres.externalHost` | `pg.internal` | `lance.postgresHost` |
| `observability.export.endpoint` | the gateway, https | `lance.otlpEndpoint`; `prod-credentials.yaml` |
| `observability.identity.audience` | default `sjobod-otlp`; match the gateway | `lance.otlpAudience` (required) |
| `route.parentRefs` | `[{name: edge, namespace: kgateway-system, sectionName: https}]` | `route.yaml` |
| `route.hostnames` | `[lance.example.com]` | `route.yaml` (real deployment) |
| The egress of each platform endpoint (`lance.platformEgress`): `networkPolicy.apiServerEgress`, `auth.fgaEgress`, `openbao.egress`, `observability.export.egress`, `objectStore.egress`, `auth.oidc.egress`, `postgres.egress` and `nats.egress`. With `auth.serviceAccountIssuerPublic`, `auth.serviceAccountIssuerEgress` takes the place of `networkPolicy.apiServerEgress`, which no pod then needs | `[{to: [{ipBlock: {cidr: <addr>/32}}], ports: [{protocol: TCP, port: <port>}]}]`, at the port a policy sees; the API server's endpoints from `kubectl get endpointslice -n default -l kubernetes.io/service-name=kubernetes` | `network-policy.yaml`: one message naming every empty one; `_helpers.tpl` refuses a rule with no `to` peers or a peer that admits everything |
| The three attestations | step 3 | `signing-provisioned.yaml`, `nats-provisioned.yaml`, `object-store-events-provisioned.yaml` |
| Images | none: the released chart pins `image.repository` and each image's digest (`scripts/pin_chart_release.py`); set `image.tags`/`image.digests` only to run another build, never `dev` | `_helpers.tpl` (`image.repository must be set`); `prod-credentials.yaml` refuses a `:dev` first-party image |

**Values to set for this estate, not refused when left:**

| Value | Set to |
|---|---|
| `nats.ca.configMap`, `openbao.ca.configMap`, `postgres.tls.ca.configMap` | ConfigMaps in `<ns>` holding a private CA, when the bus, the store or the Postgres uses one |
| `operator.enabled`, `operator.serviceAccount.name`, `operator.serviceAccount.namespace` | `true`, `sjobod-operator`, `sjobod-operator`: the account step 6 installs the operator as, which the catalog then grants the estate role `operator` |
| `operator.declaresLocks` | `true` only where locks are kept in git (OPERATORS.md § 12), which lets the operator declare locks and lock managers |
| `vending.endpoint` | The store's address as clients outside the cluster reach it, https, when it differs from `objectStore.externalEndpoint` |
| `forwardedAllowIps` | The Gateway data plane's pod CIDR (`*` is refused) |
| `auth.serviceAccountIssuer` | The cluster's issuer from step 0, when not the default; with it, `auth.serviceAccountIssuerPublic` |
| `console.oidc.clientId` | The console's public client at the IdP |
| `externalSecrets.role` | ESO's role name, if the store's operator names it other than `lance-infra` |

## 5 · Render and gate offline

1. Render the environment's values exactly as Argo CD will:

   ```bash
   bash scripts/helm.sh template sjobod oci://<registry>/charts/sjobod --version X.Y.Z -n <ns> \
     -f deploy/values-prod.yaml -f <env>.yaml \
     --api-versions external-secrets.io/v1/ExternalSecret --api-versions generators.external-secrets.io/v1alpha1/VaultDynamicSecret > render.yaml
   ```

   It exits 0 only with every guard in the table at the end satisfied.
2. Read the render: no `sjobod-openbao`, `sjobod-postgres`, `sjobod-openfga` or `sjobod-rustfs` object, and no `sjobod-infra-credentials` ExternalSecret; four Deployments
   (`sjobod-catalog`, `sjobod-catalog-rows`, `sjobod-maintenance-worker`, `sjobod-console`); the ExternalSecrets `sjobod-database-catalog` and
   `sjobod-database-maintenance`, and the Job `sjobod-catalog-migrate-r1`; the SecretStore `sjobod-vault` at your
   `openbao.externalAddr`; `deployment.environment.name=prod` on every service; a `sjobod-allow-*-egress` policy per
   platform endpoint carrying your addresses.
3. `make prod-render-check` (`scripts/prod_render_check.sh`) asserts the overlay's posture (NetworkPolicy, PDBs,
   spread, memory tier, externalized stores, ServiceAccounts). It overrides every address with its own `--set`
   dummies, so it proves `deploy/values-prod.yaml` against the chart, not `<env>.yaml`; step 1's render is what proves
   yours.
4. Verify the release's signatures before trusting it (deployment.md § Releases):

   ```bash
   cosign verify --certificate-identity \
     https://github.com/<owner>/<name>/.github/workflows/release.yml@refs/tags/lakehouse-vX.Y.Z \
     --certificate-oidc-issuer https://token.actions.githubusercontent.com <image or chart>@<digest>
   ```

5. Release size: Argo CD applies the render and stores no Helm release object, so Helm's 1 MiB release ceiling
   (`.claude/skills/sjobod-helm/references/release-size.md`) binds only an install made with `helm install`; on that path measure the packed
   release as that page describes before applying.

## 6 · Install through Argo CD

Commit `<env>.yaml` and the copied `deploy/values-prod.yaml` to the platform's git, then the Application (the shape
`scripts/gitops_from_empty.sh` proves, with the chart from the release registry and the values from git):

```yaml
apiVersion: argoproj.io/v1alpha1
kind: Application
metadata: {name: sjobod, namespace: argocd}
spec:
  project: <project>
  destination: {server: https://kubernetes.default.svc, namespace: <ns>}
  sources:
    - repoURL: <registry>/charts
      chart: sjobod
      targetRevision: X.Y.Z
      helm:
        releaseName: sjobod
        valueFiles: [$values/<path>/values-prod.yaml, $values/<path>/<env>.yaml]
    - repoURL: <the platform's git repository>
      targetRevision: <branch>
      ref: values
  syncPolicy: {automated: {prune: true, selfHeal: true}}
```

Registering the OCI registry and the git repository with Argo CD is the platform's procedure.

**What runs, and in what order.** Each of these chart Jobs is an Argo CD hook (`lance.reconciledJob`), and two are Helm hooks too:

| Job | Argo CD | Helm | What it does |
|---|---|---|---|
| `sjobod-catalog-migrate-r<rev>` | `Sync` | none (ordinary) | Logs in to the secret store as `sjobod-sa-catalog-migrate`, is issued the migrator's credential and applies every pending schema revision; each catalog pod waits for it before it starts |
| `sjobod-openfga-model` | `Sync` | `post-install,pre-upgrade` | Writes the image's authorization model into the newest store named `lance-catalog` (or `auth.fgaStoreId`); with no store yet it exits 0 and the catalog creates the store and writes the model at boot, one store however many replicas boot at once (the create is ordered by a lock on the catalog's database); the hook itself never creates a store; a 401/403 exits 1 |
| `sjobod-nats-stream-r<rev>` | `Sync` | none (ordinary) | As bus user `admin`, declares the streams (`LINEAGE`, `DLQ`, `CATALOG_CONTROL`, `MAINTENANCE_TASKS`, `MAINTENANCE_SCHEDULES`, `STORE_EVENTS`, `KV_MAINTENANCE_CLAIMS`) and durable consumers, converging each to its declared config |
| `sjobod-nats-stream-retire-r<rev>` | `PostSync` | `post-install,post-upgrade` | Removes the consumers of this release git no longer declares |

No object-store provisioning Job renders in production (`objectStore.enabled: false`): the buckets and policies are
step 3's. No OpenFGA migrate Job renders (`openfga.enabled: false`): the schema is the platform OpenFGA's.

**The operator, then the tenants.** The lakehouse holds no project until something declares one. The Sjöbod operator is two
releases of its own from the same registry and version (OPERATORS.md § 2), each its own Application: first
`charts/sjobod-operator-crds`, its resource definitions, then `charts/sjobod-operator`, pinned to its image's digest. Both go
in a namespace of their own, `sjobod-operator`, because the lakehouse's NetworkPolicies deny every pod in `<ns>` the
Kubernetes API unless they name it. The operator's values:

```yaml
catalog: {url: http://sjobod-catalog.<ns>.svc:2333}
# The namespaces tenant resources are applied to, each with the ids it may declare.
watchNamespaces:
  <tenant namespace>: {projects: ["research"], warehouses: ["research"]}
# Only where locks are kept in git (OPERATORS.md § 12): the namespace that holds them, which few may write to.
lockNamespaces: {}
# The gateway step 4 names for the services, and the environment they report.
observability: {endpoint: <observability.export.endpoint>, environment: prod}
```

Where that namespace denies egress by default, set `networkPolicy.enabled` with the operator chart's own rules, stated as
the lakehouse's are in step 4: `networkPolicy.apiServerEgress`, `catalog.egress` (the catalog's pods, port 2333) and,
with a telemetry endpoint, `observability.egress`. Its ServiceAccount is `serviceAccount.name` (`sjobod-operator`), the
account step 4's `operator` values name. Then commit the tenant resources, a `LakehouseProject` and its
`LakehouseWarehouse` at least (OPERATORS.md § 2 has a first tenant), as a third Application into that namespace.

## 7 · Read back

The install is done when each row is observed, not when Argo CD reports Synced.

| # | Read | Expect |
|---|---|---|
| 7.1 | The Application | `Synced` and `Healthy`; `kubectl -n <ns> get deploy` shows `sjobod-catalog` 2/2, `sjobod-catalog-rows` 2/2, `sjobod-console` 2/2, `sjobod-maintenance-worker` Ready; `kubectl -n <ns> get externalsecret` Ready |
| 7.2 | Secret store logins | Each service's log has `secret_store_logged_in`; repeat 3.1's per-role read-back now that the ServiceAccounts exist. A signer (catalog, maintenance) is Ready only while its own key is in its public list |
| 7.3 | The bus | On the bus's monitoring port, `/connz?auth=true` lists each Sjöbod connection named by its bus user and none anonymous; the stream Job succeeded; the signer's own log names each decision |
| 7.4 | OpenFGA | `sjobod-openfga-model`'s log says `openfga_model_hook_model_written` or `openfga_model_hook_model_already_held` (or, on an empty OpenFGA, `openfga_model_hook_no_store`: the catalog writes it at boot) |
| 7.5 | The declaration converged | The estate's: `catalog.declaration_converge.failed` stays at 0, and `GET /api/catalog/management/v1/access/tuples?object=estate:sjobod` lists `auth.bootstrapAdmin` as `admin` and each service its declared role. The tenants': `kubectl -n sjobod-operator get deploy sjobod-operator` is Ready, `kubectl wait --for=condition=Ready -f <tenant files>` returns, and `GET /api/catalog/management/v1/projects/<id>` and `GET /api/catalog/management/v1/warehouses/<id>` answer `managed_by: "git"` for each |
| 7.6 | A governed write end to end | Signed in as `auth.bootstrapAdmin` with a token for `auth.oidc.audience`: create a namespace in a declared warehouse (`POST /api/catalog/v1/namespace/<warehouse>$<ns>/create`) and a table in it (`POST /api/catalog/v1/table/<warehouse>$<ns>$<table>/create`, Arrow IPC body; `docs/catalog-openapi.json`); `GET /api/catalog/management/v1/commit-events?table=<warehouse>$<ns>$<table>` then serves its announcement. The same create with no bearer is refused 401. Drop the scratch table and namespace afterwards |
| 7.7 | Telemetry at the gateway | The gateway's store holds traces and metrics with `service.namespace=sjobod` and `deployment.environment.name=prod` from `catalog`, `maintenance` and `sjobod-operator`, each with its image's tag or digest as `service.version`; no export refused at the gateway |
| 7.8 | The audit trail | The audit store holds `lance.audit` records for the declaration's grants (`access_tuple_write`, subject `system:declaration`); an unauthenticated write to that store is refused |
| 7.9 | Store events | After maintenance's first hourly audit, `MaintenanceBucketWithoutStoreEvents` and `MaintenanceBucketStoreEventsUnknown` stay quiet; a declared warehouse's bucket that fires one is configured by 3.7's procedure |
| 7.10 | Network isolation | From a pod in `<ns>` outside the secret store's client list, a request to the store's address times out; from `sjobod-catalog` the same request answers |
| 7.11 | Alerts | The evaluator has loaded `deploy/alerting/rules.yml` and none fires |

## 8 · After the install

- **Backups.** The Postgres (the catalog's database and OpenFGA's) and the S3 data are the platform's to back up
  (Sjöbod ships no database backup); restore is [RUNBOOK-restore.md](RUNBOOK-restore.md).
- **Signing-key rotation** on the platform's store has no procedure in the repository yet (OPERATORS.md § 6); the rule
  stands: the public list before the seed, at most once per 7 days, one previous key kept.
- **On call:** [RUNBOOK-oncall.md](RUNBOOK-oncall.md); its "The estate is not what git declares" covers the estate's grants in 7.5, and a tenant resource that is not Ready names its reason in its status (OPERATORS.md § 2).
- **Every later change** is a commit to `<env>.yaml`, to the tenant resources, or a new `targetRevision`; Argo CD applies
  it, the catalog converges the estate's own grants within a tick (`catalog.declarationConverge.periodSeconds`, 60 s),
  and the Sjöbod operator reconciles each tenant resource (OPERATORS.md § 2).

## The refusals at a glance

A production render (`sjobod.isRealDeployment`: `openbao.enabled=false`, or images from a registry off the node)
refuses each of these, in the order a fresh `<env>.yaml` meets them:

| Template | Refuses | Fixed in |
|---|---|---|
| `external-secrets.yaml` | A cluster that does not serve `external-secrets.io/v1`, or `generators.external-secrets.io/v1alpha1` | Step 1 (offline: `--api-versions`) |
| `signing-provisioned.yaml` | `signing.provisioned` false with the platform's store | Step 3.2 |
| `nats-provisioned.yaml` | `nats.auth.provisioned` false with the platform's store | Step 3.5 |
| `object-store-events-provisioned.yaml` | `objectStore.events.provisioned` false with the platform's S3 | Step 3.7 |
| `_helpers.tpl` | Empty `observability.export.endpoint`, `observability.identity.audience`, `objectStore.externalEndpoint`, `openbao.externalAddr` (or http), `nats.url`, `auth.fgaApiUrl`, `auth.oidc.issuer` (or http), `auth.oidc.idpId`, `postgres.externalHost`, `image.repository` | Step 4 |
| `route.yaml` | Empty `route.parentRefs`; empty `route.hostnames` | Step 4 |
| `prod-credentials.yaml` | The dev store, dev S3, dev Postgres or Dex on; auth off; an empty `auth.bootstrapAdmin`; a `:dev` first-party image; an http FGA, S3, vending or OTLP address; a `nats.url` that is not `tls://` | Steps 4 and 5 |
| `network-policy.yaml` | Any `lance.platformEgress` value left empty under `networkPolicy.enabled` | Step 4 |
