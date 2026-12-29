---
name: sjobod-rustfs
description: "RustFS as Sjöbod's object store: the development and CI fixture (production S3 is the platform's), the zero-trust model Sjöbod depends on, the S3 behaviours Lance and the catalog need and their measured status, provisioning, and the traps. Use whenever you deploy, configure, secure, test, upgrade or debug RustFS; touch deploy/fixtures/<store>, the provisioning hook, .dagger/storage.go or the kind lane's store; write a vending or CAS test against a real store; state what Sjöbod demands of a platform S3 store; or reach for a RustFS docs page or the official RustFS Helm chart."
---

# Sjöbod × RustFS: the store fixture, its trust model, and what the docs get wrong

RustFS is an Apache-2.0, S3-compatible object store written in Rust (`rustfs@1.0.7:LICENSE:1-3`). For Sjöbod it is
**the bundled development and CI store** (ADR 0168): the k3s fixture, the kind lane and the Dagger lanes all run
`rustfs/rustfs:1.0.7` by its index digest (`.dagger/storage.go`, `deploy/fixtures/rustfs/chart/values.yaml`). In
production, S3 is a platform service: Sjöbod names the endpoint and mints no trust root for it (CLAUDE.md, "Platform
services are external in production"). So this skill has two audiences: the fixture Sjöbod runs, and the requirement
list Sjöbod hands any platform store (§8).

Every factual line cites RustFS source as `rustfs@1.0.7:<path>:<line>` (tag `1.0.7`, commit
`03c8a1733d57a6ffc3095f63f765d396f5d04a3a`: the server the fixture and the lanes run), a docs page as `docs:<path under
content/en>`, or a Sjöbod file by its repo path. **Where the docs and the source disagree, the source wins**, and the
contradiction is listed in the reference that covers it. The evidence for Sjöbod's own requirements (R1-R20) (called
"the audit" in this skill) is `docs/audits/2026-10-18/rustfs-zero-trust.md`, in git history at `64ef118a9`, which also
holds the first live measurement, on 1.0.1 and 1.0.3. §2 says which of it a
lane proves again.

## 1. Read the source, not the integration pages

- The integration pages say they were verified against `rustfs/rustfs-x86-musl:v2.3.1`. No such image or version
  exists in the source: the workspace is 1.0.7 (`rustfs@1.0.7:Cargo.toml:78`), the in-tree chart 1.0.4
  (`rustfs@1.0.7:helm/rustfs/Chart.yaml:5-6`), and CI publishes only `rustfs/rustfs`, `ghcr.io/rustfs/rustfs` and
  `quay.io/rustfs/rustfs` (`rustfs@1.0.7:.github/workflows/docker.yml:67-70`). Treat every "verified with" claim on
  those pages as unverified.
- No docs page covers Lance with STS-vended credentials, session tokens, conditional commits or concurrent writers
  (`docs:developer/integration/database/lancedb.md` uses the root pair and says it is for local testing). Sjöbod's own
  live measurement and its e2e lanes are the only evidence for the Lance path.
- RustFS is S3-compatible, not S3-identical. Its own compatibility gate is the Ceph s3-tests lists under
  `rustfs@1.0.7:scripts/s3-tests/`; cite those files at the pinned tag, not the docs snapshot
  (`docs:reference/s3-compatibility.md` counts 455/17/270; the source has 459/21/275).

## 2. What Sjöbod relies on, and its measured status

Measured live on `rustfs/rustfs:1.0.7` (the pin), a fresh single node. A row that names a lane or a test is proven again by
it; "measured" alone was seen once and nothing repeats it. Details in `references/s3-compat.md`.

| Need | Status |
|---|---|
| A non-root, policy-scoped user calls STS `AssumeRole` with an inline session policy (R1; no Sjöbod caller since ADR 0170) | measured |
| The session policy is intersected with the parent's on every request; a session cannot widen its parent (R2) | the `rustfs-provisioning` lane (`tests/e2e-py/test_the_store_grants_a_session_only_to_a_token_it_was_told_to_trust.py`) |
| An explicit Deny on `sts:AssumeRole` refuses the user's AssumeRole; `s3:prefix` `StringLike` gates ListBucket (R4) | measured |
| A session policy's explicit Deny beats an Allow (R3, Sjöbod's `NeverAFinalManifest`) | measured on 1.0.7 by the `rustfs-provisioning` lane (`tests/e2e-py/test_the_storage_probe_finds_rustfs_refusing_a_writer_the_final_manifest.py`), and asked of every warehouse's store by the storage probe (§7); source `rustfs@1.0.7:crates/policy/src/policy/policy.rs:70-76` |
| `DurationSeconds=900` honoured (R6) | the `rustfs-provisioning` lane (`tests/e2e-py/test_the_store_grants_a_session_only_to_a_token_it_was_told_to_trust.py`) |
| `If-None-Match: *` → 412 for the loser; one winner among racing writers (R9) | the storage probe in the `rustfs-provisioning` lane refuses the second put; the race is `make e2e-cas` (8 writers × 5 rounds, on a deployed store); 16 × 20 measured once |
| `If-Match` with a stale ETag → 412 (R10) | measured |
| Lance creates and appends through a web-identity session; a vended session is refused a write outside its prefix (R15) | the `rustfs-lifecycle` and `rustfs-provisioning` lanes |
| pyarrow multipart (a service's own pyarrow writes, on its own session) (R12) | measured with pyarrow 25 on 1.0.1 and 1.0.3; refused by 1.0.0-alpha.60 |
| A prefix-scoped session is refused `HeadBucket` (an unprefixed `s3:ListBucket`) | measured (`rustfs@1.0.7:rustfs/src/storage/access.rs:3363-3368`) |
| Conditional CompleteMultipartUpload (R11) | source only (`rustfs@1.0.7:crates/ecstore/src/set_disk/ops/multipart.rs:3484-3524`) |
| Warehouse purge: ListObjectVersions, DeleteObjects by version, then DeleteBucket (R13) | not measured |
| Session policy at the 2,048-byte boundary (R5) | source only (`rustfs@1.0.7:rustfs/src/admin/service/session_policy.rs:53-58`) |
| AssumeRoleWithWebIdentity for a Kubernetes-shaped token, granted the canned policy its `sub` names; another account's, another audience's, an expired, forged or other-issuer token refused (R18) | the `rustfs-provisioning` lane, whose store trusts a stand-in issuer (`tests/e2e-py/test_the_store_grants_a_session_only_to_a_token_it_was_told_to_trust.py`) |
| `GetBucketNotificationConfiguration` answers a bucket's event configuration as it was put (empty for none), checked as `s3:GetBucketNotification` on the bucket; a rule naming a target the store lacks is taken and answered back, and no rule is taken while the store has no notify target (maintenance's hourly audit, ADR 0198) | measured on 1.0.7; the `rustfs-provisioning` lane reads it under maintenance's rendered policy |
| Conditional writes exclusive across nodes (multi-node) | source only: the precondition is re-checked under a namespace write lock that, on a distributed store, needs a majority of the set's lockers (`rustfs@1.0.7:crates/ecstore/src/set_disk/ops/locking.rs:66-81`); not measured |

## 3. The zero-trust model Sjöbod relies on

- **Every workload's store identity is its ServiceAccount token, and none holds a key** (ADR 0170): the catalog and
  maintenance, each with the env `lance.objectStoreSessionEnv` renders. The catalog's pod projects a token for
  `objectStore.identity.audience` (`sjobod-object-store`), and unsigned STS `AssumeRoleWithWebIdentity` exchanges it for
  every session the catalog signs with: its own IO's (an hour, renewed at half life, `lakehouse.storage.store_session`)
  and each vend's (900 s, narrowed by the per-table session policy, named for the caller). The fixture's provider (§5)
  sets `CLAIM_NAME=sub` and no role policy, so a verified token is granted the canned policy its `sub` names
  (`rustfs@1.0.7:crates/iam/src/federation/mapper.rs:267-308`), and the hook writes each identity's under
  `system:serviceaccount:<ns>:<release>-sa-<component>` with no user bound to it. Maintenance exchanges the same way;
  the policies render in every mode in the ConfigMap `<release>-object-store-identities` (`lance.objectStorePolicy`). A
  `sub` naming no policy is refused 400 `InvalidRequest`
  (`rustfs@1.0.7:rustfs/src/admin/service/federated_identity.rs:325-460`), so another pod's token for the same audience
  gets nothing; a token failing verification is refused 403. A session is allowed only where its session policy and the
  claim-named policy both allow (`rustfs@1.0.7:crates/iam/src/sys.rs:1951-2084`), and the policy is resolved again on
  every request: deleting it cuts every live session off at once.
- **Never vend from root.** A credential whose parent is root counts as owner and can bypass a bucket-policy Deny on
  Get/Put/DeleteBucketPolicy (`rustfs@1.0.7:rustfs/src/storage/access.rs:1405-1416`), and owner semantics bypass
  identity policy (`rustfs@1.0.7:crates/policy/src/policy/policy.rs:57-96`). The session policy still bounds a root
  session (`sys.rs:1869-1877`), but Sjöbod keeps root in the provisioning hook only (R17).
- **STS tokens are signed with the ROOT secret.** Advisory GHSA-m77q-r63m-pj89 is intentionally unfixed: anyone holding
  the root secret can forge any session token, and rotating root invalidates every outstanding STS credential
  (`rustfs@1.0.7:crates/iam/src/root_credentials.rs:25-36`). The root pair is a trust root, not just an admin
  login: only the store pod, the dev secret store that seeds it, the provisioning hook and the fixture's bucket-events
  job (the dev store's operator stand-in for its change events, `deploy/fixtures/rustfs`) read it. It sits at
  `secret/object-store-root`, which only ESO's store policy reads, and in a Secret of its own,
  `<release>-object-store-root`; `tests/chart/test_every_secret_in_the_dev_store_has_exactly_its_readers.py` follows every
  path the chart hands a secret through. Every plane presents its ServiceAccount token instead. The dev OpenBao publishes no token: each service logs in as
  its own ServiceAccount and reads only its own secrets, and the store's administrator token is generated in-cluster and held by its seed (ADR 0169).
- **An SSE-KMS vend names its key and grants its use**: `vending.encryption.kmsKeyId` is the key ARN under web_identity
  vending (refused at boot otherwise), and each session policy grants `kms:Decrypt` on it at every tier and
  `kms:GenerateDataKey` at write and maintain, only through S3 (`kms:ViaService`); the key policy trusting the catalog's
  role is the platform's. A vended policy, sent as compact JSON, over 2,048 characters is refused before the exchange:
  500 code 18 titled `SessionPolicyTooLongError`, its length and the limit as extension members (a 5xx's detail is
  redacted).
- **Session duration is 900–43,200 s**, default 3,600; a shorter request is clamped UP to 900
  (`sts.rs:65-84`). Sjöbod vends at 900 (`vending.ttlSeconds`, `chart/values.yaml`). Sjöbod cannot vend a credential shorter than 15 minutes.
- **Session policies**: `Version` must be present and `2012-10-17` (`session_policy.rs:49-51`;
  `rustfs@1.0.7:crates/policy/src/policy/policy.rs:25,170`), at most 2,048 bytes after re-serialisation
  (`session_policy.rs:53-58`). A canned policy needs `Version` too: the admin API refuses one without it
  (`policies.rs:229-231`), so `catalog.object_store` parses every policy before its first write.
- **A session cannot mint an escape hatch.** Creating a service account needs an explicit Allow on
  `admin:CreateServiceAccount`, never deny-only, and a temporary credential also needs its session policy to allow it
  (`rustfs@1.0.7:rustfs/src/admin/handlers/service_account.rs:401-423`). This closes the shape of MinIO's
  GHSA-jjjj-jwhf-8rgr. Keep every `admin:*` action out of every Sjöbod policy.
- **`s3:*` does not grant force-delete.** `s3:ForceDeleteBucket`/`s3:ForceDeleteObject` must be named explicitly
  (`rustfs@1.0.7:crates/policy/src/policy/action.rs:202-216`). The catalog's purge works with `s3:DeleteBucket`
  alone; never name the force actions in a Sjöbod policy.
- **No store identity needs rotating**: none is a key pair, and a session lasts at most its exchange's length. A
  multibase data base holds none either: it is its tables' storage, reached under the catalog's own identity. Narrowing
  an identity is a policy change in git, which the next provisioning run converges on.
- **Maintenance reads history, never data, and writes nothing under its own session**. Its canned policy lists every
  bucket and gets each table's manifests, refs and transactions and each root's `__manifest/` index, and no data,
  deletion or index file (measured on the estate's 1.0.3: a data file of a tenant table and of a control-bucket table
  refused `AccessDenied`, their manifests and transactions answered). It writes nothing: its due list, cadence stamps
  and the committed-file rows it forgets are rows of the catalog's database (ADR 0230, revision 0038), because a
  compromised maintenance pod must not be able to defeat an erasure or a hold. A cleanup's deletes sign with the table's
  `maintain`-tier vend, which gets and deletes and puts nothing of the table (a pass's two commits are the catalog's,
  ADR 0204), and the trash purge deletes a due record's bytes with a reclaim session the catalog vends for that one
  record (`POST /management/v1/trash/{kind}/{uuid}/credentials`, `catalog.core.vending.ReclaimScope`: list and delete
  over its location and data directories, nothing on the control root); both are session policies under the catalog's
  own identity. The trash records themselves, their release stamp and their end are the catalog's own writes (ADR 0197).
  A write credential can still overwrite an object in place: no Sjöbod policy requires a conditional write. RustFS 1.0.7
  enforces `s3:if-none-match` in one (`rustfs@1.0.7:crates/policy/src/policy/function/key_name.rs:242-243`; measured), but
  1.0.3 loads no identity at all from a volume holding such a canned policy, so one stored ends the way back.
- **Never set `RUSTFS_IDENTITY_OPENID_ROLE_POLICY`.** With it, **every** valid token for the audience gets the whole
  role policy, and any pod may project a token for any audience as its own ServiceAccount
  (`rustfs@1.0.7:crates/iam/src/federation/mapper.rs:267-308`). Without it the token's `groups` claim is mapped to
  policies too (`OIDC_DEFAULT_GROUPS_CLAIM`, `rustfs@1.0.7:crates/config/src/constants/oidc.rs:102`); a ServiceAccount
  token carries none. `tests/chart/test_a_provisioned_identity_is_one_the_service_uses.py` fails a fixture render that
  sets a role policy. See `references/security.md` § Web identity.
- **There is one listener for S3, admin and internode RPC** (`:9000`): the admin API (`/rustfs/admin`, alias
  `/minio/admin`), the Iceberg REST catalog (`/iceberg/v1`, `/_iceberg/v1`) and peer RPC share it
  (`rustfs@1.0.7:rustfs/src/server/prefix.rs:51-73`; `rustfs@1.0.7:rustfs/src/server/hybrid.rs:35`). A
  NetworkPolicy cannot split them by port, so the admin plane is protected by IAM alone: no `admin:*` on any Sjöbod
  identity, root out of every service.

## 4. Provisioning buckets and policies

Sjöbod's runtime makes no admin call (R17). Buckets and canned policies are made by a hook (`chart/templates/object-store-provisioning.yaml`, `catalog.object_store`) with the root pair, and it makes no
user. Each policy is passed inline (`--policy NAME=JSON`): a pre-upgrade hook runs before the manifest applies, so a mounted
`<release>-object-store-identities` would be the previous revision's or absent.

Before you change the hook, a policy it writes, a client's buckets or the backup, read `references/provisioning.md`:
the admin calls, what a run prunes and when, how a client declares its buckets, and how the estate is copied and
restored.

## 5. The fixture's shape

The fixture is **a local chart** (`deploy/fixtures/rustfs/chart`, `CHART=chart`, `WAIT=false`,
`SHARED_NAMESPACE=true`), Sjöbod's own, not the official chart. Why, and every value it sets, is in
`references/deployment.md`. The short form:

- One StatefulSet replica, one PVC at `/data`, `RUSTFS_VOLUMES=/data` (single drive, EC:0, no redundancy:
  `rustfs@1.0.7:crates/ecstore/src/config/storageclass.rs:24-32`). A fixture's durability is not Sjöbod's to engineer.
- Root pair from Sjöbod's ESO-written Secret `<release>-object-store-root`, **mounted as files**: `RUSTFS_ACCESS_KEY_FILE` /
  `RUSTFS_SECRET_KEY_FILE` (`rustfs@1.0.7:rustfs/src/config/cli.rs:1551-1564`), never env. A non-optional secret
  volume, so a missing Secret blocks the pod instead of booting on defaults.
- Pod: `runAsUser`/`runAsGroup`/`fsGroup` 10001, `runAsNonRoot`, `readOnlyRootFilesystem`, drop ALL,
  `automountServiceAccountToken: false` (`rustfs@1.0.7:Dockerfile:115-133`).
- Probes on `:9000`: liveness `/health/live`, readiness `/health/ready`
  (`rustfs@1.0.7:rustfs/src/server/prefix.rs:30-49`).
- Env: `RUSTFS_CONSOLE_ENABLE=false`, `RUSTFS_CHECK_UPDATE=false`, `RUSTFS_HEALTH_MINIMAL_RESPONSE_ENABLE=true`,
  `RUSTFS_OBS_LOG_DIRECTORY=""`, `RUSTFS_OBS_PROFILING_EXPORT_ENABLED=false`; `RUSTFS_DURABILITY_MODE` unset (strict).
  Each with its source line in `references/config.md`.
- Service exposes S3 only (no console port), NodePort 30900 for the vended endpoint.
- The identity provider, from `identityProvider` (ADR 0170): `RUSTFS_IDENTITY_OPENID_CONFIG_URL` at Sjöbod's issuer
  mirror (`http://sjobod-issuer-mirror:8080/.well-known/openid-configuration`; k3s answers discovery only to a bearer),
  `RUSTFS_IDENTITY_OPENID_ISSUER` the cluster's issuer, which the discovered `issuer` must equal
  (`rustfs@1.0.7:crates/iam/src/oidc/provider.rs:573-663`), `CLIENT_ID` the catalog's store audience, `CLAIM_NAME=sub`,
  `HIDE_FROM_UI=true` (a discovery document with no `authorization_endpoint` is a workload provider only then,
  `provider.rs:135-160`), and `RUSTFS_OUTBOUND_ALLOW_ORIGINS` the mirror's origin, the one private origin the store's
  egress guard admits (`rustfs@1.0.7:crates/utils/src/egress.rs:25-29`). No role policy (§3). The settings live in the
  pod template, so a change rolls the store.

## 6. Traps (each measured or read in source)

- **Default root credentials boot silently.** With no root pair, the server falls back to `rustfsadmin`/`rustfsadmin`
  and only warns (`rustfs@1.0.7:crates/credentials/src/constants.rs:21,28`;
  `rustfs@1.0.7:rustfs/src/startup_server.rs:100-109`). RustFS will not refuse; the fixture must (non-optional
  secret volume, and a render-time `required`).
- **A volume the image's user cannot write stops the server**: `Permission denied (os error 13)` on a root-owned mount
  (measured; `rustfsUser` in `.dagger/storage.go`). uid/gid 10001, `fsGroup: 10001`.
- **Path-style only.** Without `RUSTFS_SERVER_DOMAINS` only path-style addressing works
  (`rustfs@1.0.7:rustfs/src/config/cli.rs:1535-1548`). Sjöbod's clients are path-style by default
  (`packages/lakehouse/src/lakehouse/storage/objectfs.py`, `lance_storage_options`); keep vended options path-style too.
- **A pre-GA image refused pyarrow 25's multipart.** 1.0.0-alpha.60 answered `UploadPart` with
  `XAmzContentSHA256Mismatch`; 1.0.1 and 1.0.3 take it (`docs/agents/lessons.md`, "A pinned pre-release store"). Pin a
  GA tag, by digest, and re-run every RustFS lane on every bump.
- **1.1.0 refuses every Lance client a path with a space**, 403 `SignatureDoesNotMatch` on the list request, which
  carries the space as `+` (measured). The `rustfs-lifecycle` lane's root holds a space, so a bump is judged on it.
- **`HeadBucket` is refused to a vended credential.** RustFS authorizes it as an unprefixed `s3:ListBucket`
  (`rustfs@1.0.7:rustfs/src/storage/access.rs:3363-3368`), as AWS does. pyarrow 25 asks it before a write, and 26.0.1
  does not. Sjöbod's own writes outside a table go by key through the object client
  (`lakehouse.storage.options.object_client`) on a service's own session, and a vended credential writes through Lance's
  object_store, which never asks. Never widen a session policy to the bucket root to make a client's bucket check work.
- **The image logs to files, not stdout.** It sets `RUSTFS_OBS_LOG_DIRECTORY=/logs` and
  `RUSTFS_OBS_ENVIRONMENT=production` (`rustfs@1.0.7:Dockerfile:123-127`), and in production the stdout mirror is off
  (`rustfs@1.0.7:crates/obs/src/telemetry/local.rs:78-80`). Set the directory to empty
  (`rustfs@1.0.7:crates/obs/src/config.rs:286-293`) or `kubectl logs` and the Collector's `file_log` see nothing.
- **The console is on by default** (`rustfs@1.0.7:crates/config/src/constants/app.rs:52`) and the image sets its
  CORS to `*` (`Dockerfile:123`). Turn the console off.
- **The store phones home at startup** to `https://version.rustfs.com/latest.json`
  (`rustfs@1.0.7:crates/config/src/constants/console.rs:115-118`; `rustfs@1.0.7:rustfs/src/update.rs:101`).
  `RUSTFS_CHECK_UPDATE=false`, the literal `false`.
- **Several local paths on one device are refused** unless a bypass is set
  (`rustfs@1.0.7:crates/ecstore/src/layout/endpoints.rs:1590-1607`). Use one volume, and never set the bypass.
- **Liveness answers before the store serves.** Liveness is local and 200 during startup, while non-probe requests get
  503 until readiness (`rustfs@1.0.7:rustfs/src/server/health.rs:108-124`;
  `rustfs@1.0.7:rustfs/src/server/readiness.rs:156-196`). A "store is back" check uses `/health/ready`, as
  `tests/e2e-py/chaos.py` does; `/health/live` and its alias `/minio/health/live`
  (`rustfs@1.0.7:rustfs/src/server/layer.rs:1639`) can pass while every S3 request still gets 503.
- **Readiness is read quorum, not write quorum** (`readiness.rs:795-814`). On one drive they coincide; on a multi-node
  store a Ready pod may not accept writes. A resilience drill proves writes with a real conditional PUT.
- **No Prometheus endpoint.** RustFS pushes OTLP/HTTP only; there is no `/metrics` route
  (`rustfs@1.0.7:crates/obs/src/telemetry/otel.rs:446-502`). `RUSTFS_OBS_ENDPOINT` names an OTLP/HTTP endpoint; the fixture leaves it unset and logs to stdout.
- **Bucket versioning and Object Lock break Lance cleanup.** On a versioned bucket a delete only writes a marker, and a
  locked version cannot be deleted. Lance keeps its own versions; Sjöbod buckets stay unversioned and unlocked
  (`references/operations.md` § Data features).
- **Region.** The server defaults to `us-east-1` (`rustfs@1.0.7:crates/config/src/constants/app.rs:299-302`).
  It refuses a CreateBucket whose `LocationConstraint` is not its own, 400 `InvalidLocationConstraint` (measured). Sjöbod
  signs for `us-east-1` where a warehouse names no region (`lakehouse.storage.client.DEFAULT_REGION`).
- **An admin route refuses a bare `?`.** A call with an empty query string answers 400 "failed to decode query"
  (measured); `catalog.object_store` sends no `?` without parameters.
- **A token of a bad signature costs a round trip to the issuer.** It makes the store fetch discovery and the key set
  again, once, before it refuses; an expired token or another audience's is refused at once
  (`rustfs@1.0.7:crates/iam/src/oidc/runtime.rs:742-802`): on the estate a request to the issuer mirror and
  one from it to the API server.
- **A provider whose discovery fails at boot is recovered in the background,** backing off to 30 s
  (`rustfs@1.0.7:crates/iam/src/oidc/runtime.rs:151-216`), so a store that starts before the issuer mirror refuses every
  exchange until the mirror answers, and the catalog's boot exchange waits out a minute of it.
- **A resource's trailing `*` matches an empty suffix**, as AWS's does (measured): a Deny of `s3:PutObject` on
  `arn:aws:s3:::*/_bases/*` refuses the bare key `_bases/`. pyarrow's `delete_file` PUTs the parent `<prefix>/` after
  every delete, so `lakehouse.storage.stored_objects` deletes by key.
- **A tag value outside S3's tag characters or over 256 of them is refused**, 400 `InvalidTag` (measured).

## 7. Testing against RustFS

Load `sjobod-testing` first. The proofs that matter run against a real RustFS, never moto: the CAS harness
(`tests/e2e-py/test_object_store_cas_e2e.py`), the vended tiers against a deployed estate
(`tests/e2e-py/test_credential_isolation_e2e.py`, `make e2e-isolation`), and the `dagger call rustfs-provisioning` lane (`make rustfs-provisioning`),
whose store boots from files and trusts a stand-in ServiceAccount issuer, as the fixture's does (`tests/e2e-py/throwaway_rustfs.py`, fixture `rustfs_store` in
`tests/e2e-py/conftest.py`): the provisioning hook's refusal and pruning paths
(`tests/e2e-py/test_a_policy_the_store_refuses_fails_the_provisioning_hook.py`), the tokens the store refuses
(`tests/e2e-py/test_the_store_grants_a_session_only_to_a_token_it_was_told_to_trust.py`) and a reclaim session ending one trash
record and nothing else (`tests/e2e-py/test_a_reclaim_session_deletes_one_tables_bytes_and_nothing_else.py`). A Dagger lane brings RustFS up as a service bound to one exec
(`.dagger/storage.go`); never `docker run` it (CLAUDE.md toolchain rule). A store-version bump re-runs every RustFS
lane in the same commit; the provisioning test's refusal assert (a refused update leaves the
stored policy) can go red only on such a bump, since RustFS refuses a document before writing it and refuses
removing a bound policy (`rustfs@1.0.7:rustfs/src/admin/handlers/policies.rs:216-226`;
`rustfs@1.0.7:crates/iam/src/manager.rs:578-580`).

The CAS check rests on Lance's own requirement: a commit needs put-if-not-exists (or rename-if-not-exists) so exactly
one writer wins a manifest version (`lance_docs/lance/format/table/transaction.md` § Commit Protocol, "Storage
Primitives"). The catalog proves the same primitive, plus prefix scope, against any warehouse's store through a vended
credential: `POST /management/v1/warehouses/{warehouse_id}/validate` writes inside the prefix, is refused outside it,
and sends two `If-None-Match: *` PUTs at one key expecting the second refused, and then, under a WRITE-tier credential
for the same prefix, stages a manifest and expects a final manifest and a `_refs/` put refused (the final one at a key
the tier's Allow matches too, so only an honoured Deny refuses it; `versions_guarded` in the report). A verdict is only
ever the store's own answer: a request it does not answer leaves its check `skip` and fails `store_answered` beside it,
so an outage neither passes a refusal the probe wanted nor fails a store that broke nothing. The warehouse create door
runs the same probe, registers no warehouse on a store that fails it, and answers a retry (503) where the store did not
answer (`services/catalog/src/catalog/services/storage_probe.py`, `run_scope_probe`, `_probe_the_write_tier`). Run it
against a platform store before Sjöbod relies on it; it is not a contention test, so the CAS harness still decides
exclusivity.

`references/platform-store.md` is the list, each demand with its reason. Read it before you state what a platform S3 store
must do, name one in a values file, or change what Sjöbod asks of its store.

## Routing

| Working on | Read |
|---|---|
| The fixture chart, the kind lane, CI, the official chart or operator, production topology | `references/deployment.md` |
| IAM, STS, web identity, TLS, KMS, audit, provisioning, hardening checklists | `references/security.md` |
| The provisioning hook, a canned policy, a client's buckets, the prune, backup and restore | `references/provisioning.md` |
| What a production S3 store must do for Sjöbod | `references/platform-store.md` |
| Health, probes, observability, upgrades, scaling, healing, versioning/lifecycle vs Lance | `references/operations.md` |
| Which S3 operations Sjöbod uses and their verified status | `references/s3-compat.md` |
| An env var or flag, its default and its source line | `references/config.md` |
