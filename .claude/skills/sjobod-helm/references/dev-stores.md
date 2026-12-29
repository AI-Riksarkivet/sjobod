# The dev OpenBao, the NATS trust root and the development Postgres

- **Changing the dev OpenBao's pod spec empties its store**, because its server keeps it in memory. The server is not
  `server -dev` (which prints its root token and unseal key to its log): it starts uninitialized, and the seed beside it
  initializes it, mints the store's administrator under an id the fixture generates in-cluster (`sjobod-openbao-root`,
  mounted into the seed alone) and revokes the init token, so no token is published anywhere (ADR 0169). `bao` in the
  seed container is that administrator (`$HOME/.vault-token`); run an operator's `bao` there.

  The pod is the openbao fixture's; its `mint` and `seed` run the scripts Sjöbod renders into `<release>-openbao-seed`,
  and a change Sjöbod makes to them reaches the running seed in place (it mints a pair for any new identity, issues the
  static bus users and the scoped signing keys again under the same root, and seeds again), so a Sjöbod upgrade replaces
  no store. A change to the fixture's own pod spec does replace it, and the replacement honours no token the old store
  issued, a surge included. A service asks the store about its own token every 15 s and logs in again on the pass that
  finds it refused, so it reads again within a pass of the replacement admitting it (`lakehouse.governed.secrets`;
  pinned offline by `packages/lakehouse/tests/test_a_process_reads_its_secrets_from_the_store_as_itself.py`, and seen on
  the estate: after `kubectl rollout restart deploy/sjobod-openbao` every pod logged in again within 30 s, none
  restarted or left Ready, and readiness answered `degraded` for 5 s). The store's replacement alone restarts no pod;
  one that minted a new bus root does (below, docs/OPERATORS.md § 6 and § 7).

  The `seed` container in that pod writes only to its own server and gates the pod's readiness on a key it writes last,
  and a rollout surges first so the seed can carry each signing identity's Ed25519 pair (`signing-public-<key name>`,
  then `signing-key-<key name>`) over from the outgoing pod (`test_the_dev_openbao_is_seeded_by_its_own_pod.py`); a
  `mint` init container on a memory volume makes the candidates. A connection to the Service that fails does not tell the
  seed that no other store exists: it makes new keys only when the headless Service `<name>-pods`
  (`publishNotReadyAddresses`) lists its pod alone (`STORE_PODS`, `POD_IP`), goes on from its own store when that one was
  seeded before, and stops otherwise, naming the addresses it found. A replacement with no outgoing pod (a deleted pod, a
  drained node) mints every pair afresh: the old public keys go with the old store, and every enforcing door (the
  catalog's commit feed and control lane, maintenance's arrival lane) refuses what was signed before the loss. Signers
  re-resolve their key within 5 minutes and heal in place, so restart the signers after a non-surge replacement rather
  than waiting (docs/OPERATORS.md § 6). values.yaml `signing:` holds the tiers, the rotation and the store-loss cases,
  and the platform's store is refused at render until `signing.provisioned` attests that an operator created them.
- **The dev OpenBao also mints the NATS trust root**: the seed carries `nats-root` and `nats-route` over a surge and,
  under that root, converges the bus for the issued table (`lance.natsTable`: values.yaml `nats.auth.users` plus each
  `nats.auth.flagged` grant whose flag is on) before its readiness key.

  **A session user** (a row with a ServiceAccount: the lakehouse's own, `lance.natsSessions`) gets NO credential and no
  `nats-user-<user>`: its pod presents its projected ServiceAccount token (`nats.auth.audience`) as the connection's
  token, and the bus's signer answers with a session of at most `nats.auth.sessionSeconds` signed by that user's scoped
  signing key in APP (one per session user, role = the user's name, scope = the row; a changed row re-scopes the same
  key, a user that stops being a session user loses its key and its sessions). The seed also converges the AUTH account
  (the signer's user `callout`, a bearer `sentinel` denied every subject as the server's `default_sentinel`, one signing
  key for the signer's answers, the callout naming `callout` and APP) and writes `nats-callout` (the signer's keys, read
  by ESO alone) and `nats-server` with the `default_sentinel`.

  **A static user** (a row with no ServiceAccount: `monitor`, `object-store`, a client's) keeps or is issued
  `nats-user-<user>`: it keeps its key pair and JWT across reseeds while its grants match; a changed grant is reissued
  under the same key and the old JWT revoked `--at` its issue time; a stored user whose seed is unreadable gets a fresh
  pair and its old key revoked `--at` the stored JWT's `iat` (`NATS user <u>: replaced`), the seed stopping only on a
  stored JWT that names no key; and the APP account's `*` revocation sits one second before the oldest JWT a static user
  holds, taking back whatever earlier reseeds left (nats-server 2.14.2, nsc 2.15.0, nats.go 1.39.1: a client holding a
  revoked JWT is closed after two refused reconnects, the state a service's own connection opens again from, in-process,
  `lakehouse.events.bus`; the maintenance worker ends its process instead and starts again, `TaskQueue.connect`); a
  non-dev store waits for `nats.auth.provisioned`, which attests that the platform's signer admits each session user of
  `<release>-nats-permissions` and that each static user's secret exists.

  **The seed revokes every static APP bus user the release stops issuing**: it lists the `nats-user-*` secrets in its
  own store and the one behind the Service, reads each unissued user's key out of its stored JWT, adds it to the APP
  account's revocations (carried to the bus in `resolver_preload`), and deletes its secret from this pod's store, since
  a user JWT carries no expiry and the account that signed it stays trusted. A revocation reaches the running bus at its
  config reload: on nats-server 2.14.2 with nsc 2.15.0, a SIGHUP (the bus fixture's reloader sends one when its auth
  Secret changes) applies it and drops a connected revoked client, and a restart keeps it.

  **The seed also deletes every store role and policy the release no longer renders** (all but `default` and `root`), so
  an identity git stopped declaring logs in to nothing. The NATS fixture's ExternalSecrets read `nats-server`,
  `nats-route`, `nats-callout` and `nats-user-monitor` through Sjöbod's SecretStore, so the dev store's ESO policy
  grants them (`lance.natsFiles`). The chart renders the session users' table as ConfigMap `<release>-nats-permissions`
  (`permissions.json`) in every mode, for the signer. With the fixture's `nats.auth.server` on, a non-surge OpenBao
  replacement mints a new root that the operator-mode server refuses until the NATS pods restart, which empties
  JetStream: docs/OPERATORS.md § 7 has the switch-over and recovery.
- **The development Postgres serves OpenFGA and the catalog** (ADR 0228, ADR 0230): the `postgres` fixture's server
  holds OpenFGA's database (`postgres.database`, role `postgres.user`) and the catalog's (`postgres.catalog.database`).
  The fixture's provisioning Job (`sjobod-postgres-provision-r<fixture revision>`, component `postgres-provision`, the
  fixture's own image as uid 999) runs `files/provision.sql` on every install of the fixture, so the database, its three
  base roles and the issuer (`postgres.catalog.roles`: the migrator owns the database and schema `sjobod`, the catalog
  and maintenance roles get `CONNECT` and what each revision grants, all three `NOLOGIN` with no password; the issuer
  `LOGIN CREATEROLE` with `ADMIN` on them but neither `INHERIT` nor `SET` and no signal right, only `EXECUTE` on
  `sjobod_revocation.end_sessions_of_dropped_roles()`, which the NOLOGIN ender (`sjobod_session_ender`, the one holder
  of `pg_signal_backend`) owns and the engine calls after every drop and issue; PUBLIC's `CONNECT` taken from every
  other database) converge on a volume initdb will never touch again; the platform's DBA runs the same statements in
  production (docs/OPERATORS.md § 9). The one password is the issuer's, a dev credential (`lance.devCredentials`:
  `database-issuer-password`, an ESO Password generator made once and kept), which the seed writes to
  `secret/<postgres.catalog.issuer.secret>` (field `password`) for the fixture's ExternalSecret (so ESO's policy grants
  it, `lance.esoReads`) and into the dev store's database engine: the seed enables the engine at
  `postgres.catalog.credentials.mount`, writes its connection `<mount>/config/<release>-catalog` as the issuer, writes
  each `database-role-*.json` and deletes an engine role the release no longer renders. The Postgres ingress admits the
  dev store's pod (`lance.postgresClients`). The Job, like the server, waits until Sjöbod's release has seeded the
  issuer's secret.
