# Identities, secrets and platform addresses in the chart

## `default` is a shared identity, and a subchart can hand it every Secret

Any pod with no `serviceAccountName` runs as the namespace's `default` SA, and so does every such pod of every subchart.
A grant to `default` is a grant to all of them, and a platform chart can ship exactly that: a `secrets: get` Role bound
to `default` for a built-in secret store of its own. `kubectl auth can-i get secrets --as=system:serviceaccount:default:default`
asks a live namespace.

- **Every first-party pod names its own SA**, and the NATS fixture's server and nats-box run as their own
  (`serviceAccount` values in deploy/fixtures/nats). A shared SA is allowed only where the sharers are one identity
  (`sa-maintenance` for the maintenance service); one-shot Jobs share `sa-jobs`, but the migration Job, whose
  database credential the store issues to its identity, runs as its own `sa-catalog-migrate`.
- **OpenFGA's pod runs as a tokenless account Sjöbod renders**: the subchart's own ServiceAccount mounts an API token
  and binds a Job-status reader with no switch for either, so `openfga.serviceAccount` is `create: false`, `name:
  <release>-openfga`, and `security-sa.yaml` renders that account with `automountServiceAccountToken: false`.
  `openfga-authn.yaml` refuses a render where that name, or the `openfga-config` volume's Secret
  (`<release>-infra-credentials`), names anything but this release's. No subchart pod may mount a token: the identity
  test's `a subchart's pod holding an API token` bucket (the test is named below).
- **A binding names its subject through the helper the pod uses**, never through a free value with a `default` fallback:
  an unset value then puts the grant on the shared identity. Likewise a pod names its SA with the prefix
  `security-sa.yaml` renders it with, `lance.fullname` (the release name). `sjobod.fullname` is pinned to `sjobod` by
  `fullnameOverride`, so under any other release name the two diverge and the pod is refused at admission.
- **An identity is never a hook**: no ServiceAccount, Role, ClusterRole or binding carries `helm.sh/hook`. A hook-shaped
  identity is deleted by `hook-succeeded` while a failed hook's pod still holds its token (every later hook on it 401s),
  and exists only during its own phases. `sjobod-sa-hooks`, the identity of the pre-manifest hooks (`openfga-model`,
  `object-store-provisioning`), is an ordinary SA, so a `pre-upgrade` hook finds it from the previous revision. The one
  upgrade that INTRODUCES an ordinary SA runs its `pre-upgrade` hooks before the manifest creates it (`serviceaccount
  "<release>-sa-jobs" not found`, the release stuck `pending-upgrade`): create it by hand first and let `make k3s-up`'s
  `--take-ownership` adopt it. The gate is the identity test of
  `tests/chart/test_a_first_party_pod_cannot_read_a_secret_through_the_kube_api.py`: the `identities rendered as hooks`
  bucket, and a pre-upgrade hook may run only as an SA in its `_ESTABLISHED` set, so naming a new one is a deliberate
  edit there, which is the reminder to pre-create it.
- **A hook that removes what git no longer declares runs post-upgrade** (ADR 0170). `object-store-provisioning.yaml`
  renders one Job per phase, `range $phase := ternary (list "install" "post-install") (list "pre-upgrade"
  "post-upgrade") .Release.IsInstall`: the provisioning run (a plain object on an install, a `pre-upgrade` hook on an
  upgrade) provisions what the new revision's pods need before they roll and prunes nothing, because the previous
  release's pods still present what a prune would remove; the prune run
  (`<release>-object-store-provisioning-prune-<rev>`, `post-install`/`post-upgrade`) runs once the manifest has replaced
  them and removes every store user and Sjöbod-owned policy the chart does not declare. Under Argo CD, which renders
  every sync as an install, they are a `Sync` and a `PostSync` hook (`lance.reconciledJob`). Helm's `ternary` evaluates
  both arms, so neither may fail on the other's input.
- **Every workload's store identity is a projected token, named by one value** (ADR 0170, ADR 0197):
  `objectStore.identity.audience` (`lance.objectStoreAudience`, `required`) is both the token the catalog and
  maintenance mount through `lance.identityTokens` and the client id the dev store's provider trusts
  (`deploy/fixtures/rustfs` `identityProvider.clientId`). Each signs with sessions it exchanges that token for
  (`lance.objectStoreSessionEnv`: `<PREFIX>_S3_WEB_IDENTITY_TOKEN_FILE`, `_STS_ENDPOINT`, `_ASSUME_ROLE_ARN` from
  `objectStore.identity.roleArns.<component>`, `_SESSION_SECONDS`), and holds no key pair. The policies render in every
  mode in the ConfigMap `<release>-object-store-identities`, one `<release>-sa-<component>.json` per identity
  (`lance.objectStoreIdentities`, `lance.objectStorePolicy`); the hook writes each under its account
  (`lance.saAccount`), the token's `sub`, and binds no user to any, and a platform store's operator creates them.
  `tests/chart/test_a_provisioned_identity_is_one_the_service_uses.py` holds each workload's token, its policy and the
  store's provider equal.

## The database credential

The catalog's database credential is the rule's one exception, by ADR 0230 §8: for a pool it reaches the process as a
FILE, through the ExternalSecret `<release>-database-catalog` (maintenance's `<release>-database-maintenance`; keys
`username`, `password` and `issued_at`, the time ESO issued it, which the ExternalSecret's template stamps and the pool
exports for `DatabaseCredentialNotRenewed`) mounted at `/var/run/secrets/sjobod/database` (`lance.databaseCredential`,
which projects all three), as OpenFGA's datastore password reaches it (`<release>-infra-credentials`); the migration Job
is issued its own in its process, under its own store login (`<release>-database-migrator` as
`<release>-sa-catalog-migrate`), holds it in memory for the one migration and revokes its login when it ends, so no
Secret holds it (`lance.databaseConsumers`' `process` delivery, `lance.storeLogins`).

The credential is short-lived: each ExternalSecret's source is ESO's `VaultDynamicSecret` generator of the same name,
which logs in to the store AS the consumer's own ServiceAccount (`<release>-sa-catalog`, `<release>-sa-maintenance`), to
a store role of its own per consumer (`<release>-database-<consumer>`) whose tokens live as long as the credential
(`lance.databaseLeaseSeconds`; the store revokes a lease when the token that read it expires), and reads
`<postgres.catalog.credentials.mount>/creds/<release>-<catalog|maintenance>`; the store's database engine answers with a
login role of its own that expires (`credentials.ttlSeconds`, never renewed), ESO issues the next every
`credentials.refreshSeconds`, and the render refuses `pool.recycleSeconds + refreshSeconds + 120 +
catalog.requestDeadlineSeconds >= ttlSeconds` (the kubelet's delivery and the longest request). The engine roles render
as `database-role-*.json` in `<release>-secret-store-identities`, from `chart/files/database-credential.json`.

Why a file and not the service's own login: the pool opens connections outside any request and re-reads both files at
every new connection, so the next credential is the next connection's with no restart, and the Dagger lanes that boot a
catalog run no secret store (they issue a credential with the same statements as the issuer).

Only `SJOBOD_DATABASE_HOST`, `_PORT`, `_NAME`, `_CREDENTIALS_DIR` with `_CREDENTIALS_REFRESH_SECONDS` (the migration
Job's `_CREDENTIALS_MOUNT` and `_ENGINE_ROLE` instead), `_SSLMODE` with `_SSLROOTCERT` (`lance.postgresSslMode`:
`verify-full` for the platform's server, against the image's trust store, which the image names in `SSL_CERT_FILE`
because psycopg-binary's bundled OpenSSL looks elsewhere, or the mounted `postgres.tls.ca`; `disable` for the
development fixture; `lance.databaseCa`; OpenFGA's datastore URI and the dev store's engine take the same mode) and
`_ROLE` (the base role every connection acts as) are env (`lance.databaseEnv`).

- **The catalog's migration Job is a bootstrap Job, not a Helm hook** (ADR 0230 §11, `chart/templates/catalog-migrate.yaml`):
  a plain Job named `<release>-catalog-migrate-<sjobod.bootstrapRev>`, applied with the release so `--wait-for-jobs`
  waits for it beside the pods (a post-upgrade hook would deadlock `--wait`: docs/chart/templates/_helpers.tpl.md,
  "BOOTSTRAP JOBS"), and an Argo CD `Sync` hook (`lance.reconciledJob "Sync"`). It runs `python -m catalog.schema
  migrate` in the catalog image as its own `sa-catalog-migrate`, tokenless on the account, the identity the store issues
  the migrator's credential to: it logs in with a token projected for the store's audience and is issued the
  credential for the one migration, in memory. Each catalog pod's init container
  `schema` runs `python -m catalog.schema wait` until the database holds the image's revision
  (`postgres.catalog.schemaWaitSeconds`), and the app checks again before it serves.

## What the platform serves, and who reads which secret

- **The chart renders no secret store; production names the platform's**: `openbao.enabled` means the estate uses the
  dev OpenBao fixture (a real deployment refuses it), and off it the render requires `openbao.externalAddr` (https only:
  every service logs in to it with its pod's ServiceAccount token; a store under a private CA names it in
  `openbao.ca.configMap`, which reaches the services and ESO) and, under `networkPolicy.enabled`, `openbao.egress`, a
  rule admitting exactly the pods `lance.secretScopes` names. Setting both is refused. The dev store's seed stays
  Sjöbod's: only Sjöbod's values know what to seed.
- **Every endpoint the platform serves outside the namespace is one row of `lance.platformEgress`**: its egress value,
  what it reaches, the components that dial it, and when it is required (the API server, a public ServiceAccount issuer
  with `auth.serviceAccountIssuerPublic`, OpenFGA, the secret store, the telemetry backend, the S3 and STS with
  `objectStore.enabled` off, the IdP with `dex.enabled` off, the Postgres with `postgres.enabled` off
  (`postgres.egress`: the catalog, its rows pods, its migration Job, and OpenFGA with its migrate Job while the chart
  runs OpenFGA), and on a real deployment the bus). Under `networkPolicy.enabled` the render refuses every empty row in
  ONE message naming them all, and the same rows render the egress policies, so a new endpoint is a new row, never
  `networkPolicy.extraEgress` (kept for an endpoint no row names). `lance.egressRules` refuses a rule with no `to` peers
  or a `/0` peer. The development stores' ingress admits exactly their callers from the same helpers
  (`lance.objectStoreClients`, `lance.busClients`; the catalog's two Deployments share one identity, so a list by pod
  label takes both from `lance.catalogComponents`), plus each fixture's own Job and, on the bus, the development object
  store's server, which publishes each change on `store.events`.
- **Who reads which secret is one table, `lance.storeReads`** (ADR 0169): per app, its ServiceAccount and the secrets
  its code reads. Each service logs in to the store ITSELF (`lakehouse.governed.secrets`): Kubernetes auth as its role
  `<release>-<app>`, which `lance.secretStoreEnv` names in its environment (`SJOBOD_SECRET_STORE_ADDR`, `_ROLE`,
  `_AUTH_MOUNT`, `_KV_MOUNT`, `_TOKEN_FILE`), with a token projected for `openbao.identity.audience` into its own
  container. Each role's policy reads exactly that app's reads (`lance.storeIdentity` mounts the token); a lakehouse
  app's list holds no bus credential, since its bus connection presents its ServiceAccount token (`lance.busIdentity`).
  The roles and policies render in every mode as `role-*.json`/`policy-*.json` in `<release>-secret-store-identities`,
  which the dev seed applies and a platform store's operator creates. A new secret a service reads is a row there, or
  the store's policy refuses its read.
  - A client reads through the same table from `openbao.externalReaders` (`<app>: {serviceAccount, secrets}`, supplied
    from the client's own repository, empty by default), and it is an allowlist: an external reader `<app>` may hold
    only `nats-user-<app>` (refused when `<app>` is a session user, which has no such secret), names of its own
    (`<app>-<name>`) and `signing-public-<name>`. The render refuses an app id that is no lowercase name, a lakehouse
    app (catalog, maintenance, even disabled), one whose own names would cover a family the store issues per identity
    (`nats-user-<name>` for every static user of the issued table, a client's own included, `signing-key-<name>`,
    `signing-public-<name>`), a name ESO, a lakehouse identity or the dev store's seed holds (`nats-root`,
    `object-store-root`, `postgres`, `*-s3`, …) or another reader's id, or one whose role `<release>-<app>` is ESO's
    (`externalSecrets.role`); a ServiceAccount that is no name, one the lakehouse renders (`lance.serviceAccounts`) or
    `default`; and an empty or non-name secret list. An external reader gets a store role and policy. The gate is
    `tests/chart/test_every_secret_in_the_dev_store_has_exactly_its_readers.py`.
- **OpenFGA is optional, production names the platform's, and the chart runs no Postgres but always names one** (ADR
  0228, ADR 0230): `deploy/values-prod.yaml` sets `openfga.enabled` and `postgres.enabled` off and `auth.fgaApiUrl` (the
  render refuses it empty). The catalog keeps its records in its own database on the platform's Postgres in every mode,
  so every render names one: the development fixture under `postgres.enabled`, else the platform's
  `postgres.externalHost`, which the render refuses empty (and `postgres.egress` empty under `networkPolicy.enabled`).
  Every FGA client dials `lance.openfgaUrl` and every Postgres client `lance.postgresHost`; a template never builds
  either address itself. The OpenFGA subchart's schema refuses unknown keys, so a Sjöbod value about OpenFGA lives under
  `auth`, never under `openfga`.
- **A real deployment is refused what would expose it**: `templates/prod-credentials.yaml`, on
  `sjobod.isRealDeployment`, refuses a published dev credential, `auth.enabled=false` (the chart would write the
  services' `SJOBOD_INSECURE_ALLOW_UNAUTHENTICATED` itself), and every platform HTTP address it names that is not https:
  `auth.fgaApiUrl`, `objectStore.externalEndpoint`, `vending.endpoint`, `observability.export.endpoint`. A new platform
  address joins that list with what would cross it. The secret store's and the IdP's https refusals sit in their own
  helpers.
- **OpenFGA admits only a projected `sjobod-openfga` token from a listed ServiceAccount**: OIDC against the cluster SA
  issuer, keys fetched through the issuer mirror in `templates/issuer-mirror.yaml` (OpenFGA fetches discovery with no
  bearer and k3s answers that 401; the dev object store reads the same mirror; none renders with
  `auth.serviceAccountIssuerPublic`, where every reader fetches from the issuer itself), the subject allow-list from
  `lance.openfgaSubjects` (a ConfigMap OpenFGA reads at start; the pod names the same clients in
  `openfga.podAnnotations."sjobod.dev/openfga-clients"`, which the render holds equal to `lance.openfgaClients`, so a
  change to them rolls OpenFGA at the next reconcile; maintenance is not on it, since it holds no OpenFGA token and asks
  the catalog's grant doors, ADR 0197), playground off, CORS closed. A pod that names OpenFGA renders all three parts of
  `lance.fgaToken` (env, volume, mount) under the condition its URL has, and `lance.openfgaSubjects` must list its
  account under the same condition. A list-valued `OPENFGA_*` env is comma-joined (measured on v1.18.3). An operator
  tool mints a token with `kubectl create token <release>-sa-hooks --audience sjobod-openfga`. The gate is
  `tests/chart/test_openfga_admits_only_a_projected_service_account_token.py`; `openfga-authn.yaml` fails the render
  when OpenFGA's audience, issuer alias or subject source drifts from the clients'.
- **The gate is the render, judged by what each role grants**, so a new subchart that binds a
  secret-reading or token-reviewing role to `default` fails without anyone listing it:
  `tests/chart/test_a_first_party_pod_cannot_read_a_secret_through_the_kube_api.py`. A `User` subject
  named `system:serviceaccount:<ns>:<sa>` counts as that SA. After a change to the gate, prove it still
  fails: render once with a template that binds a `secrets: get` Role to `default`.
