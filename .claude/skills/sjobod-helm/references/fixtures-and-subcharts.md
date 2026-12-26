# Operators, subcharts and the development fixtures

## Operators do not belong in the app chart

Helm's own CRD guidance gives two methods: a non-templated `crds/` directory (installed once, never
upgraded or deleted), or the CRDs in a **separate chart installed on its own**. Operators are the
second case. Kueue's upstream docs only ever install it as its own release in `kueue-system`.

- **Kueue is the cluster's own**, as BYO compute: neither a Sjöbod release nor a fixture.
- **A vendored Kueue cannot keep its CRDs out of the umbrella.** It templates its 11 CRDs under
  `templates/crd/` with no switch — 0.18.1 and 0.19.6 alike, and the upstream request to move them was
  closed as not-planned. The conversion webhook's service name and namespace are templated, so a
  vendored copy must be pre-rendered with release `sjobod` and namespace `default` baked in.
- **ADR 0153 decides it**: the app chart is the product, and operators, CRDs and compute go in their own releases.

## The fixtures

- **What leaves the chart lands in `deploy/fixtures/`** (ADR 0153): one directory per prerequisite, an upstream chart
  pinned in `fixture.env`, installed as its own release by `scripts/fixtures.sh` before Sjöbod's (`make k3s-fixtures`, a
  prerequisite of `make k3s-up`; `FIXTURES` names which, default `external-secrets nats postgres dex rustfs openbao
  observability`: the NATS JetStream bus `sjobod-nats` in Sjöbod's namespace that `nats.url` names, the development
  Postgres `sjobod-postgres` that `postgres.enabled` names, holding OpenFGA's database and the catalog's (ADR 0228, ADR
  0230; `WAIT=false`, its passwords are the dev store's), the dev OIDC issuer `sjobod-dex`, object store `sjobod-rustfs`
  (ADR 0168), secret store `sjobod-openbao` (both stores' fixtures are `WAIT=false`: the object store's root credential
  and the secret store's seed scripts are Sjöbod's), and the telemetry chain whose Collector every service exports to as
  itself (ADR 0215)).
  - **The Dex fixture** (`deploy/fixtures/dex/chart`) enforces PKCE for every authorization code (`oauth2.pkce.enforce:
    true`, `codeChallengeMethodsSupported: [S256]`; the password, client-credentials and token-exchange grants never
    pass `/auth`), serves no device grant (its `/auth` leg carries no challenge, so under enforced PKCE it could not
    complete), and answers CORS only for the origins its `allowedOrigins` value lists (empty by default, rendering no
    `web.allowedOrigins`). Its own sign-in client `sjobod-web` is confidential: no `public`, no redirect URI, its secret
    `required`, signed in as only by the live lanes' password grant.
  - **The console's sign-in client is the fixture's own `console` value** (ADR 0193): `sjobod-console`, public (PKCE
    S256, no secret), redirecting to `/auth/callback` on `:8080` and the Vite dev server's `:5173`, a trusted peer of
    the audience client, its `allowedOrigins` answered for CORS. It is a key of its own so that a client's `clients` or
    `allowedOrigins` values cannot drop it by replacing a list; `clients` stays the empty seam a client's own repository
    fills with `-f`: a map keyed by client id, each entry `{public, secret, redirectURIs, allowedOrigins,
    postLogoutRedirectURIs, trustedPeers}`, so several repositories' files merge; a list is refused at the render, and
    so is a `trustedPeers` id no client of this Dex declares. A peer may ask for the entry's id as an audience, so one
    sign-in yields a token both that client's doors and the lakehouse accept.
  - **The console is the product's, not a client** (ADR 0193): the product chart renders it (`templates/console.yaml`,
    `console.enabled`: Deployment, Service and HTTPRoute `sjobod-console`, ServiceAccount `sjobod-sa-console` with no
    token mounted, ConfigMap `sjobod-console-config`), and `make k3s-up` installs it with the lakehouse.
  - **No client is a prerequisite**, and this repository deploys none: a client's release reaches Sjöbod by reference,
    and what the lakehouse must admit for it (a bus user in `nats.auth.users`, with a `serviceAccount` to be a session
    user; store reads in `openbao.externalReaders`, a store peer in `networkPolicy.objectStoreExtraFrom`) comes from the
    client's own repository with `-f`. A client's OWN objects in the dev secret store (its Kubernetes logins, policies,
    a database engine for its own Postgres with leased and static logins, verified against the client's own CA that ESO
    copies from its namespace, kv, rotating transit keys, all `client.<id>.*` and `clients/<id>/`) are the `openbao`
    fixture's `clients` map, which its seed converges and prunes (docs/OPERATORS.md § 10). A client's roles on the
    catalog are grants to its own identity: made at the catalog's access doors, or declared as a `LakehouseGrant` beside
    its own `LakehouseProject` and `LakehouseWarehouse`, resources in the client's own repository the Sjöbod operator
    reconciles (`SKILL.md`, "The chart is the only path"). Every client lives outside this repository.
  - A fixture's `SET_FILES` passes an artefact from outside its chart with `--set-file` (the alert rules), and a local
    fixture chart with upstream `dependencies:` is vendored from its own `Chart.lock` (`scripts/fixtures.sh --vendor`,
    run by `make k3s-deps`, so a test can render it through `chart_render.render_fixture`). The e2e lanes install ESO
    and NATS through the same script.
  - The handover of "Removing a subchart" below is automatic for a fixture: every object the fixture renders that
    another release (or none) already owns is annotated keep and the install takes `--take-ownership`, so run the
    fixture BEFORE the Sjöbod upgrade that stops rendering the object. A workload whose selector names the old release
    (immutable) is re-created instead: a StatefulSet is deleted with `--cascade=orphan` and its pods relabelled, so the
    new one adopts them and rolls them onto the same claims (keep the fixture's `fullnameOverride` equal to the old
    names, as NATS's `sjobod-nats`, or the claims do not match).
  - Fixtures are not for production: namespace label `sjobod.dev/fixture=not-for-production`, release description the
    same.

## Removing a subchart that owns CRDs deletes the CRDs AND every object of that kind

A CRD rendered from a template is an ordinary resource owned by release `sjobod`. Drop the subchart (its `enabled` off,
or deleted from `Chart.yaml`) and the next upgrade **deletes all its CRDs, and with them every custom resource in the
cluster**.

Before ANY change that removes a CRD-owning subchart:

```bash
kubectl annotate crd <each crd> helm.sh/resource-policy=keep
```

then hand them to the new owner (`helm install … --take-ownership`).
