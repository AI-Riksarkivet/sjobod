# RustFS security for Sjöbod

Citations: `rustfs@1.0.7:<path>:<line>`, `docs:<path>`, Sjöbod paths bare. Judge every option against the four facts,
GitOps first: GitOps, cloud native, Lance-namespace/table-idiomatic, zero trust (CLAUDE.md § Engineering principles).

## Root credential

- Sources, in precedence order: inline flag/env, then the file (`RUSTFS_ACCESS_KEY_FILE`/`RUSTFS_SECRET_KEY_FILE`), then
  env, then the legacy `RUSTFS_ROOT_USER`/`RUSTFS_ROOT_PASSWORD`, then the default `rustfsadmin`
  (`rustfs@1.0.7:rustfs/src/config/config_struct.rs:56-80,228-243`; `rustfs@1.0.7:rustfs/src/config/cli.rs:1551-1564`).
  The binary reads the whole file and trims it (`config_struct.rs:66`); the image's `entrypoint.sh` reads the first
  line only and exits 1 on an empty or unreadable file (`rustfs@1.0.7:entrypoint.sh:156-175`).
- No root pair → `rustfsadmin`/`rustfsadmin` and a warning; the server starts
  (`rustfs@1.0.7:crates/credentials/src/constants.rs:21,28`; `rustfs@1.0.7:rustfs/src/startup_server.rs:100-109`).
- The root secret signs every STS session token (GHSA-m77q-r63m-pj89, intentionally unfixed,
  `rustfs@1.0.7:crates/iam/src/root_credentials.rs:25-36`). Consequences: whoever reads the root secret can forge
  any session; rotating root invalidates every outstanding vended credential (at most one 900 s TTL of failed reads
  at Sjöbod's TTL).
- No online root rotation API: change the secret and restart (`docs:operations/credentials.md`, which labels the
  procedure as composed practice). Whether a changed `_FILE` is re-read at runtime is not checked.
- Internode RPC uses `RUSTFS_RPC_SECRET`, or an HMAC derived from the root pair; derivation fails closed if EITHER half
  is the default (`rustfs@1.0.7:crates/credentials/src/credentials.rs:256-273`). The docs say only "an all-default
  pair" (contradiction, detail: `docs:reference/environment-variables.md`). Single node: not needed. Multi-node: set it
  explicitly so a root rotation does not break the cluster.

## IAM and policies

- Statement grammar: Sid, Effect, Action/NotAction, Resource/NotResource, Condition; unknown fields refused
  (`rustfs@1.0.7:crates/policy/src/policy/statement.rs:25-42`). Evaluation: a matching Deny first, then deny-only
  short-circuit, then owner, then a matching Allow, else deny (`rustfs@1.0.7:crates/policy/src/policy/policy.rs:57-96`).
- Condition keys Sjöbod uses exist: `s3:prefix` with `StringLike`
  (`rustfs@1.0.7:crates/policy/src/policy/function/key_name.rs:218-219`;
  `rustfs@1.0.7:crates/policy/src/policy/function/condition.rs:32,74`). `aws:SecureTransport` exists; no ABAC tag
  keys (`aws:PrincipalTag/*`, `aws:RequestTag/*`, `aws:ResourceTag`) exist (`condition.rs:26-105`; `key_name.rs`).
- Policy variables resolve only `aws:username`, `aws:userid` and a few others; `${jwt:sub}` is NOT substituted
  (`rustfs@1.0.7:crates/policy/src/policy/variables.rs:215-232`). Per-table scoping comes from the session policy the
  catalog builds, never from a variable.
- Canned policies: eight exist (readwrite, readonly, writeonly, diagnostics, consoleAdmin, KMSKeyAdministrator,
  KMSKeyUser, KMSAuditor), each also allowing `sts:AssumeRole` (`policy.rs:370-410`). The docs list five (contradiction:
  `docs:security-compliance/iam/policies.md`). Sjöbod attaches none of them; do not name a custom policy after one.
- `s3:*` does not grant `s3:ForceDeleteBucket`/`s3:ForceDeleteObject` (`rustfs@1.0.7:crates/policy/src/policy/action.rs:202-216`);
  the force header then also needs an authenticated caller (`rustfs@1.0.7:rustfs/src/storage/access.rs:129-138,2789-2804`).
- Service accounts need an explicit `admin:CreateServiceAccount` Allow, even for one's own account
  (`rustfs@1.0.7:rustfs/src/admin/handlers/service_account.rs:401-423`). The docs say self-creation needs no grant
  (contradiction: `docs:security-compliance/iam/sts.md`).
- Bucket policies: none in the fixture; all access but the root's goes through STS sessions. With BlockPublicPolicy on, an Allow
  with `Principal: "*"` is refused (`rustfs@1.0.7:rustfs/src/app/bucket_usecase.rs:2733-2744`); `IsPublic` judges only
  anonymous ListBucket and PutObject, so it is no proof that a bucket is private (`bucket_usecase.rs:2246-2298`).
- An external OPA authorizer exists (`RUSTFS_POLICY_PLUGIN_URL`, `rustfs@1.0.7:crates/config/src/opa/mod.rs:16`);
  Sjöbod leaves it unset: authorization is OpenFGA at the catalog, and the store enforces the session policy.

## STS AssumeRole

- Served at the root: `POST /`, form-encoded, `Version=2011-06-15`; only `AssumeRole` and `AssumeRoleWithWebIdentity`
  (anything else: `InvalidArgument "unsupported Action"`, `rustfs@1.0.7:rustfs/src/admin/handlers/sts.rs:61-63,201-207`).
  No `GetSessionToken`.
- Refuses a request carrying a session token, a temporary caller and a service account (`sts.rs:226-241`); evaluates
  `sts:AssumeRole` deny-only (`sts.rs:245-261`); requires a resolving policy binding
  (`rustfs@1.0.7:crates/iam/src/sys.rs:1913-1944`); MFA-enrolled identities need a TokenCode (`sts.rs:271-291`).
- Duration clamped to 900–43,200 s, default 3,600 (`sts.rs:65-84`). `RoleArn`, `RoleSessionName`, `ExternalId` are
  accepted and ignored (audit R7).
- Every session persists a temp user in the IAM store, an `AssumeRole` one (`sts.rs:330-333`) and a web-identity one
  alike (`rustfs@1.0.7:rustfs/src/admin/service/federated_identity.rs:451`). An expired identity is deleted, with its policy
  mapping, when the store loads it (`rustfs@1.0.7:crates/iam/src/store/object.rs:634-639`), and a full load walks every
  user (`object.rs:916-942`). A full load runs every 120 s unless `RUSTFS_SKIP_BACKGROUND_TASK` is set
  (`rustfs@1.0.7:crates/iam/src/manager.rs:222-237`), so the store holds about one identity for each vend of the last
  900 + 120 s, plus each workload's own hour-long sessions, one per half hour: bounded by the vend rate, since Sjöbod vends
  per request and caches nothing. A vend cache (Lakekeeper keeps one,
  single-flight per table and permission) would shrink that and hand one credential to several callers, which the
  store's audit cannot tell apart; Sjöbod does not cache.

## Web identity (R18)

- `AssumeRoleWithWebIdentity`: `WebIdentityToken`, no SigV4, same clamp, optional inline session policy
  (`sts.rs:418-460`; `rustfs@1.0.7:rustfs/src/admin/service/federated_identity.rs:245-303`). The session's parent is a
  virtual user derived from `sub` and `iss` (`rustfs@1.0.7:crates/iam/src/federation/mapper.rs:122-139`).
- Provider config is env only, `RUSTFS_IDENTITY_OPENID_*` (`rustfs@1.0.7:crates/config/src/constants/oidc.rs:35-52`);
  a suffix `_<ID>` defines another provider, and a token is routed to the provider whose issuer matches its `iss`
  (`rustfs@1.0.7:crates/iam/src/oidc/config.rs:571-607`). The env reference page omits these variables, and the OIDC
  page describes only Console SSO (gap: `docs:security-compliance/oidc/index.md`).
- Audience: the verifier's client id is `RUSTFS_IDENTITY_OPENID_CLIENT_ID`; extra audiences go in `..._OTHER_AUDIENCES`.
  Nonce is skipped for web identity; JWKS is refreshed once on a signature that fails
  (`rustfs@1.0.7:crates/iam/src/oidc/runtime.rs:74-81,733-801`).
- Claim mapping: with `..._ROLE_POLICY` set, every verified token gets exactly those policies and no claim selects
  them; otherwise policies are the groups-claim values (with the `..._ROLES_CLAIM` values when that is set,
  `runtime.rs:839-851`), plus the `..._CLAIM_NAME` claim's values when it names a
  different claim, each with `..._CLAIM_PREFIX` prepended (`mapper.rs:267-308`; `runtime.rs:831-849`). A token mapping
  to no policy and no group is refused (`rustfs@1.0.7:crates/iam/src/federation/transaction.rs:135-148`).
- **Hazard**: a role policy is granted to ANY token the issuer signs for that audience, and the token holder can call
  STS without a session policy. On a Kubernetes issuer any pod may project a token for any audience as its own
  ServiceAccount, so Sjöbod sets NO role policy: with `..._CLAIM_NAME=sub` a verified token is granted the canned policy
  its `sub` names, which the hook writes only for the accounts git declares
  (`system:serviceaccount:<ns>:<release>-sa-<component>` for the catalog and maintenance,
  `lance.objectStoreIdentities`, ADR 0170). Any other account's token maps to a policy that does not exist and is refused 400 `InvalidRequest`, "OIDC
  policy mapping did not resolve to current policies" (`federated_identity.rs:325-460`). A policy name may hold `:`
  (`rustfs@1.0.7:crates/iam/src/sys.rs:2307-2316`).
- A Kubernetes ServiceAccount issuer works as a "workload" provider when `..._HIDE_FROM_UI` is on and its discovery has
  no `authorization_endpoint` (`rustfs@1.0.7:crates/iam/src/oidc/provider.rs:111-160,450-461`). With an explicit
  `..._ISSUER`, discovery is fetched from `..._CONFIG_URL` and the discovered `issuer` must equal the explicit one
  (`provider.rs:573-663`), which is how the store reads Sjöbod's issuer mirror (k3s answers discovery only to a bearer)
  while verifying tokens whose `iss` is the cluster's. The `rustfs-provisioning` lane proves it with a
  stand-in issuer (`tests/e2e-py/test_the_store_grants_a_session_only_to_a_token_it_was_told_to_trust.py`): the catalog-subject token is issued a session bounded by
  its canned policy and the session policy; another account's, a same-named account in another namespace, another
  audience's, an expired, a forged and another issuer's token are refused.
- Outbound OIDC discovery/JWKS goes through an egress guard that refuses loopback, private, shared and reserved
  addresses unless the exact origin is listed in `RUSTFS_OUTBOUND_ALLOW_ORIGINS`; link-local and metadata addresses stay
  forbidden (`rustfs@1.0.7:crates/utils/src/egress.rs:25-29,385-395,513-553`). In-cluster Dex and the API server are
  private addresses: list their origins (and every private origin in their discovery's `jwks_uri`). The fixture lists
  the issuer mirror's alone, whose discovery points `jwks_uri` at itself.
- The OIDC client secret has no `_FILE` variant (grep of `crates/config`): prefer a public client for STS-only use.

## TLS

- `RUSTFS_TLS_PATH` names a directory with `rustfs_cert.pem` and `rustfs_key.pem`; empty means plain HTTP
  (`rustfs@1.0.7:crates/config/src/constants/app.rs:220,274`; `rustfs@1.0.7:rustfs/src/config/cli.rs:1593-1594`).
  Hot reload is off by default (`RUSTFS_TLS_RELOAD_ENABLE`, 30 s interval,
  `rustfs@1.0.7:crates/config/src/constants/tls.rs:203-214`): turn it on with cert-manager rotation.
- Server mTLS (`RUSTFS_SERVER_MTLS_ENABLE`, default false, `tls.rs:86`) requires a client certificate from EVERY S3
  client; vended credentials carry none, so plain server TLS is Sjöbod's option.
- The Java SDK page says RustFS "only supports HTTP"; the source serves TLS on the API and console (contradiction:
  `docs:developer/sdk/java.md` vs `cli.rs:1593-1594`).
- Forwarded headers are trusted only from `RUSTFS_TRUSTED_PROXY_NETWORKS`, default loopback
  (`rustfs@1.0.7:crates/config/src/constants/proxy.rs:19-69`). If a Gateway ever fronts the store, the route must be
  host-based with no `URLRewrite` (SigV4 signs host and path).

## KMS and SSE

- Off by default (`RUSTFS_KMS_ENABLE=false`); backends local, vault/vault-kv2, vault-transit, static, aws
  (`rustfs@1.0.7:rustfs/src/config/cli.rs:1603-1638`; `rustfs@1.0.7:crates/kms/src/config.rs:1056-1060`). The docs
  omit static and aws.
- Vault auth: static token, token file, AppRole or Kubernetes auth (`crates/kms/src/config.rs:25-65,1347-1405`). The
  docs imply a static token only (gap). Kubernetes auth gives SSE-KMS with no static secret. OpenBao compatibility is
  inferred from API compatibility, not stated or measured.
- An SSE-S3 request without a master key or KMS is refused 400 (`rustfs@1.0.7:rustfs/src/storage/sse.rs:3695-3702`).
  Sjöbod's `vending.encryption` is empty by default (`chart/values.yaml`); the fixture sets no SSE and no bucket
  default encryption.
- SSE-C over plain HTTP is accepted by default (`RUSTFS_SSE_C_REQUIRE_TLS=false`,
  `rustfs@1.0.7:rustfs/src/server/ssec_transport.rs:56-57,107-132`). Sjöbod does not use SSE-C.

## Audit

Off by default (`RUSTFS_AUDIT_ENABLE`, `rustfs@1.0.7:crates/config/src/constants/env.rs:30-44`). Targets: webhook,
kafka, mqtt, mysql, postgres, nats, redis, amqp, pulsar; no OTLP audit target (`rustfs@1.0.7:crates/config/src/audit/mod.rs:41-53`).
Webhook delivery is at-least-once and probes the endpoint origin with `HEAD /`
(`rustfs@1.0.7:crates/targets/src/target/webhook.rs:90`). Records carry access keys, claims and headers: treat the
stream as sensitive. Reaching the platform's OTLP gateway (ADR 0215) needs a webhook receiver there plus an `RUSTFS_OUTBOUND_ALLOW_ORIGINS`
entry; an open design choice.

## Surfaces to keep closed

- Console: on by default on `:9001` (`rustfs@1.0.7:crates/config/src/constants/app.rs:52,287-293`); the S3 listener
  never serves it (`rustfs@1.0.7:rustfs/src/startup_server.rs:333-350`). Off in the fixture.
- Console CORS: the image sets `*` (`rustfs@1.0.7:Dockerfile:123`); the compiled default is empty, same-origin
  (`rustfs@1.0.7:crates/config/src/constants/console.rs:27-34`). The docs env reference says the default is `*`
  (contradiction: `docs:reference/environment-variables.md`); true only of the image.
- FTP/FTPS/WebDAV/SFTP gateways: off unless enabled (`rustfs@1.0.7:rustfs/src/init.rs:947,1064,1185,1310`); each would
  accept an access/secret pair as a password. Leave all off.
- Iceberg REST catalog (`/iceberg/v1`, `/_iceberg/v1`): always registered, admin-gated, no switch found
  (`rustfs@1.0.7:rustfs/src/server/prefix.rs:58-73`). Sjöbod is Lance only; no Sjöbod policy grants `admin:*Table*`, and no
  Sjöbod bucket is a table bucket (a table bucket refuses mutation of reserved keys,
  `rustfs@1.0.7:rustfs/src/table_catalog/identifier.rs:444-462`).
- Bucket notifications: off by default (`env.rs:31,45`), on in the fixture (`events.busAddress`). They only time
  maintenance's pass (ADR 0198); Sjöbod's announcements come from the catalog's governed write path.
- Update check: on by default (`console.rs:115-118`). Off.

## Hardening checklist: the fixture

- [ ] Root pair from ESO, mounted as files, `_FILE` env only; render fails on a missing Secret name.
- [ ] Console off; Service exposes 9000 only; no route through the Gateway.
- [ ] `RUSTFS_CHECK_UPDATE=false`, `RUSTFS_HEALTH_MINIMAL_RESPONSE_ENABLE=true`, audit/gateways unset.
- [ ] Pod uid/gid/fsGroup 10001, read-only root, drop ALL, no SA token.
- [ ] NetworkPolicy admits only the components holding a store credential on 9000.
- [ ] The provisioning hook (`chart/templates/object-store-provisioning.yaml`) is the only root holder besides the store and its dev seeder (the root's own OpenBao
      secret, denied to every app's role, and its own Kubernetes Secret); no `admin:*`, no `s3:ForceDelete*`, no table
      actions in any Sjöbod policy. In development the dev OpenBao reads the root to ESO's login alone: each service logs
      in as its own ServiceAccount and reads only its own secrets, and no token is published (ADR 0169).
- [ ] Image pinned by digest at a GA tag.
