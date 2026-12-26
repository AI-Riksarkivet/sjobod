# What Sjöbod demands of a platform store

What Sjöbod demands of a production store, beyond the audit's requirement list (§ "What Sjöbod must demand of ANY
platform store", R1-R11, R13, R15; `SKILL.md` names the audit):

- No default root credential; root held by the platform only (STS tokens are signed with it).
- STS `AssumeRoleWithWebIdentity` trusting the cluster's ServiceAccount issuer for the lakehouse's audience
  (`objectStore.identity.audience`), granting a token only what its subject is given (a canned policy named by `sub`,
  or a role whose trust policy names the subject), never a role policy every token for the audience gets; no lakehouse
  workload holds a store key (ADR 0170). The policies to create are the ConfigMap `<release>-object-store-identities`,
  which the chart renders in every mode.
- An explicit `RUSTFS_RPC_SECRET` (or the equivalent) on multi-node.
- TLS with a CA Sjöbod trusts (a private one named in the chart's `objectStore.ca`); Sjöbod's vended endpoint is `https`.
- Console and admin API unreachable from workload namespaces, or reachable only by identities without `admin:*`.
- Path-style accepted, or the server domain named so Sjöbod can be configured for virtual-hosted style.
- `RUSTFS_DURABILITY_MODE=strict` (`operations.md`).
- Buckets versioned, with a noncurrent-version expiry the platform owns and sets past the time it takes to answer a
  page: a writer's vend can put over a committed file, and its noncurrent version is what restores it. Maintenance's
  pass of the table names such a file, reading every file the table's commits recorded against one listing of its root,
  and `CommittedFileOverwritten` pages. No Object Lock default retention; no expiration or transition lifecycle on
  Sjöbod prefixes except AbortIncompleteMultipartUpload and that noncurrent-version expiry.
- One writable site per table; replication only as a passive DR copy (async replication cannot arbitrate a Lance
  commit).
- Conditional writes proven exclusive across nodes (Sjöbod's CAS harness run against it).
- Encryption at rest from a KMS the platform owns, if required, its key policy granting the catalog's role `kms:Decrypt`
  and `kms:GenerateDataKey`, which each vend narrows to its tier; SSE-C only with TLS required.
- With `objectStore.events` on, every governed bucket sending its `s3:ObjectCreated:*` events to the bus subject `store.events`,
  which is what holds a table's pass off while a write's files are still arriving (the hourly audit reads each bucket's
  event configuration back and `MaintenanceBucketWithoutStoreEvents` pages on one that sends none).

Nothing in Sjöbod checks that a store keeps versions: the dev fixture's buckets are unversioned, so a tampered file there
is found and not restorable.
