# Provisioning, the prune, clients' buckets, backup and restore

Citations: `rustfs@1.0.7:<path>:<line>`, `docs:<path>`, Sjöbod paths bare. "The audit" is the one `SKILL.md` names.

**Use RustFS's native admin API with SigV4 and plain JSON** (service `s3`), signed with the root pair; the audit's
measurement drove exactly these:

| Step | Call | Source |
|---|---|---|
| canned policy | `PUT /rustfs/admin/v3/add-canned-policy?name=<p>`, body = the policy JSON | `rustfs@1.0.7:rustfs/src/admin/handlers/policies.rs:71` |
| user | `PUT /rustfs/admin/v3/add-user?accessKey=<ak>`, body `{"secretKey":…,"status":"enabled"}` | `rustfs@1.0.7:rustfs/src/admin/handlers/user_lifecycle.rs:44` |
| bind (replaces) | `PUT /rustfs/admin/v3/set-user-or-group-policy?policyName=<p>&userOrGroup=<ak>&isGroup=false` | `policies.rs:83` |
| bind (adds) | `POST /rustfs/admin/v3/idp/builtin/policy/attach` | `policies.rs:93` |
| bucket | S3 `CreateBucket` (boto3) | S3 API |
| list users | `GET /rustfs/admin/v3/list-users`: plain JSON keyed by access key, regular users only (no session, no service account) | `user_lifecycle.rs:26`; `rustfs@1.0.7:crates/iam/src/manager.rs:1404-1414` |
| remove user | `DELETE /rustfs/admin/v3/remove-user?accessKey=<ak>`: 404 once absent | `user_lifecycle.rs:38` |
| list / remove policy | `GET /rustfs/admin/v3/list-canned-policies`; `DELETE /rustfs/admin/v3/remove-canned-policy?name=<p>` | `policies.rs:59,77` |

**The store's identities are what git declares** (ADR 0170). The hook's install run and its post-upgrade run
(`<release>-object-store-provisioning-prune-<rev>`) pass `--prune`: every regular user is removed (the root aside),
since no workload signs as one, then every canned policy Sjöbod owns (`sjobod-*`, or named after a ServiceAccount,
`catalog.object_store` `OWNED_POLICY_PREFIXES`) that it does not create; a policy Sjöbod does not own is never
touched. The pre-upgrade run prunes nothing, because the previous release's pods still present what it would remove. A
user or policy made by hand on the dev store is therefore gone at the next upgrade.

A client in a namespace of its own declares its buckets and policies in the values it supplies
(`objectStore.provisioning.clients.<id>: {buckets, policies: {<name>: {subject, prefixes, actions}}}`), and the hook
writes them with the lakehouse's: the subject a ServiceAccount outside the release's namespace, the buckets none the
lakehouse owns or declares, the prefixes inside its own buckets, and only object actions plus `s3:ListBucket` on its own
bucket (`lance.storeClients`, which refuses anything else at the render). The prune removes a client's policy once its
values drop it, and never its bucket; it takes the bucket's mark off, since the catalog stops reserving the bucket then
and a warehouse may be created over it, so declaring the bucket again is refused until its operator removes it or tags
it as the root. A bucket the run cannot mark it removes; when the removal fails too, the run's last line names the bucket
and says what its operator does
(`services/catalog/tests/test_a_client_bucket_the_hook_cannot_mark_is_not_left_standing.py`). The run makes a client's bucket
and marks it with the bucket tag `sjobod.client=<id>`, which only the root may write, and refuses, before any policy, a
client bucket that stands without its client's mark (a warehouse's the catalog made, measured: RustFS 1.0.7 answers
CreateBucket on a standing bucket with success, so the run reads existence with HeadBucket); the catalog reserves every
client bucket (`LANCE_RESERVED_BUCKETS`), so no warehouse is created over one later. A client's exchange names any role
ARN of 20 characters or more, as Sjöbod's own does (`arn:aws:iam::000000000000:role/sjobod`): the store ignores it, and
botocore refuses a shorter one before it sends anything. Pinned against a real RustFS by
`tests/e2e-py/test_a_policy_the_store_refuses_fails_the_provisioning_hook.py`. The user rows in the table above are the
admin API as measured; the hook calls only list and remove on users.

Rules: the policy before the binding; a user name must not equal the root access key; access keys alphanumeric (a `/`
breaks SigV4 credential scope, `docs:operations/credentials.md`); bucket names match
`^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$` and `rustfs` is reserved (`rustfs@1.0.7:crates/ecstore/src/bucket/utils.rs:27-66`).
Do not build on `rc`: its reference page documents no user or policy command (`docs:operations/rc.mdx`); only the
site-replication page shows `rc admin user add` and `rc admin policy attach`, and no page shows creating a canned policy
(`docs:operations/high-availability/site-replication.md:146-152`). The `rc` source is not in the clone, and the
integration pages run it as `rustfs/rc:latest`, a mutable tag (`docs:developer/integration/observability/loki.md:111`).
`mc` through `/minio/admin` is unmeasured and its upstream is archived (the audit's § MinIO's status).

**The estate's backup and restore copies buckets as the store's administrator**, outside every Sjöbod identity, since no
Sjöbod policy reads every bucket (`docs/runbooks/RUNBOOK-restore.md`; on the fixture, `scripts/estate_backup.sh`, which
refuses any other store): the aws CLI the bucket-events job runs (`amazon/aws-cli:2.44.8`), path-style, signing with the
root pair from `<release>-object-store-root`, which the script writes to a file of its run's own and removes, after
clearing every AWS setting of the caller's environment. It restores only into an empty bucket or one `RESTORE_REPLACE=1`
empties first, and reads every bucket back after, compared with the backup by key, size and SHA-256. Measured on 1.0.3
with aws-cli 2.39.6 (a throwaway store and the `backup-restore` lane): `aws s3 sync` to a directory and back round-trips a 20 MB multipart
object byte for byte; `get-bucket-tagging` and `put-bucket-tagging` carry a bucket's `sjobod.warehouse` mark to a remade
bucket; a key ending in `/` (a directory marker) is not copied, and carries no bytes. A bucket's event configuration is
not copied: the fixture's CronJob puts it on every bucket again. The store's identities are not in any bucket; a
replaced store gets them from git at the next sync (the provisioning hook), and a session it did not issue is refused.

## More of the admin API

- `GET export-iam` (`rustfs@1.0.7:rustfs/src/admin/route_registration_test.rs:201`).
- `GET list-canned-policies` answers a plain JSON map of name to policy (`policies.rs:59`). The same routes answer under
  `/minio/admin` with madmin's body encryption (`rustfs@1.0.7:rustfs/src/admin/utils.rs:39-83`), which is what `mc
  admin` would hit; that is unmeasured. `catalog.object_store` signs with botocore's SigV4 signer and makes buckets
  with boto3, so it needs no new tool. Admin request bodies are capped at 1 MiB
  (`rustfs@1.0.7:crates/config/src/constants/body_limits.rs:24`).
