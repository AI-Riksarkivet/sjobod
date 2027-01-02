---
name: sjobod-helm
description: "The Sjöbod Helm chart, its release and the development fixtures: the upgrade flags, the identities and secrets it renders, what may be a subchart, and the 1 MiB ceiling on the release. Use when editing anything under chart/ or deploy/fixtures/, adding or removing a subchart or CRD, running helm upgrade or install, a value does not reach a pod, an upgrade fails with 'Too long: may not be more than 1048576 bytes', or when reaching for a public Helm skill."
---

# Sjöbod × Helm: the chart and its release

This skill is what generic Helm advice does not tell you about this estate; "Overridden", below, is where that advice
contradicts Sjöbod's secrets rule.

## References

Read the one that covers what you are changing, before you change it.

| Working on | Read |
| --- | --- |
| `Too long: may not be more than 1048576 bytes`, a template comment, a `# --` description, a new file under `chart/`, the size of a release | `references/release-size.md` |
| An operator, a CRD, a subchart added or removed, anything in `deploy/fixtures/`, the Dex fixture's sign-in clients, what a client's release hands the lakehouse | `references/fixtures-and-subcharts.md` |
| A ServiceAccount, a Role or a binding, a hook, who reads which secret, a store or OpenFGA token, the database credential, the migration Job, an egress rule, the address of a platform service, what a real deployment is refused | `references/identities-and-secrets.md` |
| The dev OpenBao and its seed, the NATS trust root and bus users, the development Postgres's provisioning | `references/dev-stores.md` |

## Upgrade flags — `--reset-then-reuse-values`, never `--reuse-values`

`--reuse-values` keeps the previous release's values and **ignores this chart's defaults**. A key added after that
release arrives nil, and `{{ .Values.x | quote }}` renders nil as `""`: a typed setting such as
`LANCE_ERASURE_RELEASE_GRACE_DAYS` would reach its pod as `''` and pydantic refuse it at boot (CrashLoopBackOff,
contained only because the rolling update keeps the old pods serving).

- **`make k3s-up` and `make k3s-converge` use `--reset-values`**: the release's values are composed from git each time
  (`deploy/values-local.yaml`, `image.repository` from `K3S_REGISTRY`, the tags in `deploy/values-live-pins.yaml`, and
  the derived `auth.oidc.issuer`, `vending.endpoint` and `auth.bootstrapAdmin`), so a value that exists only in the live
  release does not outlive the next run. Values written outside this repository are named in `K3S_EXTRA_VALUES` (the
  Sjöbod release), `K3S_DEX_EXTRA_VALUES` (the Dex fixture) and `K3S_OPENBAO_EXTRA_VALUES` (the secret store fixture's
  `clients`), lists of values files, empty by default, appended after Sjöbod's own; a `make k3s-up` run without them
  drops what they added. `make k3s-values` prints the composition `helm get values sjobod -o json` equals afterwards. A
  new build reaches it by tag: `make k3s-pins TAGS="<stem>=<tag> ..."` writes the tags into the pins file without
  reading the cluster.
- A hand-run upgrade that must keep the release's values uses `--reset-then-reuse-values` (helm ≥ 3.14;
  `mise.toml` pins the version): chart defaults, then the release's values, then any `--set`.
- A fixture's install takes `--reset-values` (`scripts/fixtures.sh`): its values are its chart's defaults, its files in
  git and the caller's arguments, which every caller passes on each run, so a value set once by hand, or a client's
  `dex-values.yaml` deleted from the tree, does not outlive the next run.
- Guard every value a typed setting depends on with `required`, so absence fails the RENDER with a
  message rather than a pod: see `LANCE_ERASURE_RELEASE_GRACE_DAYS` in `chart/templates/services.yaml`.
- `helm diff upgrade` shows a `''` before it ships.
- Never kill a running upgrade — it leaves the release in `pending-upgrade`, which refuses every later
  one until `make helm-rollback REV=<revision>`.

## The chart is the only path configuration reaches the estate

`kubectl set image` keeps pods on current code and applies **no configuration**. When helm cannot write, config silently
stops arriving while images keep moving . A signer's pair comes from the release: `SJOBOD_SIGNING_IDENTITY` (its
service-account subject) is rendered on its Deployment, and the `signing-key-<key name>` secret (the ServiceAccount's
name, `lance.signingKeys`) is seeded into the dev OpenBao by the seed the chart renders (the platform's store, which the
chart does not mint into, is provisioned by its operator and attested by `signing.provisioned`).

- Before believing a chart commit landed: `make helm-history` — if the top revision predates the
  commit, it did not.
- The release stores image tags. A chart apply after a `kubectl set image` roll **reverts the roll**
  unless the tag is pinned on the command: `--set image.tags.lance-rest-catalog=<tag>`.
- Every helm call goes through `scripts/helm.sh`. Its upgrade sets every field the chart renders again, also one changed
  by hand; a field the chart does not render, such as a variable added with `kubectl set env`, stays.
- **The estate's tenants are NOT chart values** (ADR 0235). Projects, warehouses, roles, their grants and a project's locks are lakehouse
  resources (`sjobod.dev/v1alpha1`) the Sjöbod operator reconciles, its own two releases (`operator/charts/sjobod-operator-crds`,
  `operator/charts/sjobod-operator`; `make k3s-operator`; its `watchNamespaces` maps each watched namespace to the project
  and warehouse ids it may declare, and refuses `true`; its `lockNamespaces`, empty by default, says which namespace may declare locks of which projects), and the development estate's are `deploy/tenants/*.yaml`
  (`make k3s-tenants`, which waits each Ready). The chart declares only the estate itself: `auth.bootstrapAdmin` and
  `lance.fgaEstateRoles` (the operator's `operator` where `operator.enabled` names its ServiceAccount), built by
  `lance.declaration` in `_helpers.tpl` into the ConfigMap `<release>-catalog-declaration` (key `declaration.json`),
  which the catalog mounts as a VOLUME at `/etc/sjobod/declaration` (`LANCE_DECLARATION_FILE`), never through env, so a
  changed declaration reaches the running pod with no roll; the `catalog-declaration-converge` timer
  (`catalog.declarationConverge.periodSeconds`, 60 s) converges the estate's grants onto it. `docs/OPERATORS.md` § 2 is
  the procedure. Pinned by `tests/chart/test_the_chart_declares_the_estate_the_catalog_converges.py`.
- **The first segment of every name is its warehouse**: every namespace is created inside a warehouse.

## Adopted: the generic baseline that fits

- **Security context**, per container and pod: `runAsNonRoot: true`, `runAsUser` explicit, `allowPrivilegeEscalation:
  false`, `readOnlyRootFilesystem: true`, `capabilities.drop: [ALL]`, `seccompProfile.type: RuntimeDefault`.
- **A container passes `args`, never `command`.** A container's `command` replaces its image's ENTRYPOINT, and each
  image's ENTRYPOINT is its tini, so the charts pass uvicorn's command line only as `args`: as PID 1, uvicorn loses its
  closing SIGTERM re-raise and no SIGKILL sent from inside the pod reaches it, which criterion 5's catalog drill needs
  (`tests/chart/test_uvicorn_drains_inside_its_pods_grace_period.py`). Keeping the image's init this way holds whatever
  renders the pod, the chart now and an operator later.
- **`serviceAccount.automount: false`** unless the pod genuinely calls the Kubernetes API. Here it is not a switch:
  every first-party pod runs as its own SA from `templates/security-sa.yaml`, tokenless on the SA object; a first-party
  pod mounts a token only where a binding gives its SA work: the pods whose templates carry their own RBAC
  (`references/identities-and-secrets.md`).
- **`values.schema.json`** validates the merged values at install and upgrade, so a value of the wrong type or under a
  misspelled key fails before any pod starts, at the root and beneath it (`--set catalog.replicass=1`: "additional
  properties 'replicass' not allowed"). A missing key passes, since the schema requires almost none: guard a value a
  typed setting depends on with `required` (Upgrade flags, above). The schema is generated from `values.yaml`'s types
  and `# --` comments by helm-values-schema-json (`make chart-docs`, beside the README; `make chart-docs-check` fails on
  a stale one). `--set` passes a float as a string, which the schema refuses, so set one with `--set-json`.
- **Lint and the empty-cluster install run in Dagger**: `dagger call charts` lints through the helm Dagger module
  (disaster37/dagger-library-go/helm, pinned) on the pinned helm, and `dagger call install-from-empty` installs the
  fixtures, the bus in operator mode, then the chart onto an empty k3s until every workload is Ready.
- **Standard labels** (`app.kubernetes.io/name|instance|version|managed-by`, `helm.sh/chart`) through
  a helper, never hand-built per template.
- **Chart `version` follows semver** and moves when the chart changes. Sjöbod's reads `0.3.0` on every revision, so a
  revision is told apart by its image tags, not by its chart version.
- **Scanners** over the rendered output: `helm lint --strict`, `trivy config` (`make scan-config`).

## Overridden: do not import these from generic Helm advice

The rule: never a secret through env; a credential comes from ESO, the secret store or STS, for zero trust.

| generic advice | here |
|---|---|
| `env: valueFrom: secretKeyRef` marked ✅ "secrets from secretKeyRef" | **No**, an ESO-written Secret included: a working secret never enters process env, and no template holds a `secretKeyRef`. |
| `helm-secrets` / SOPS: encrypted secrets in a values file | **No.** A chart value never carries a secret, encrypted or not. A record NAMES a secret. |
| `templates/secret.yaml` rendering a Secret from `.Values` | **No.** Credentials come from the secret store (the platform's Vault or OpenBao; the dev OpenBao fixture): a service reads its own under its own login, and every other pod gets an ExternalSecret. |
| a database DSN with its password in env | **No.** The password reaches the process as a file, ADR 0230 §8 (`references/identities-and-secrets.md`, "The database credential"). |
| a literal `value:` in a Job's env for a credential | **No** — readable by anyone with `get jobs`; a pod mounts a secret as a file, and a workload's object-store identity is no secret at all but its projected ServiceAccount token. |
| Docker-based chart tooling | **Dagger.** `dagger call charts` runs the chart gate. |
