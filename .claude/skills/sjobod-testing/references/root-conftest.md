# What the root `conftest.py` already does

Don't redo any of it in a suite. At import, before collection builds any app, the root `conftest.py`:

- strips the OTLP endpoint, header and protocol variables a harness injects (Dagger sets
  `OTEL_EXPORTER_OTLP_ENDPOINT` for its own telemetry), and strips them again once per session;
- sets `SJOBOD_INSECURE_ALLOW_UNAUTHENTICATED=true` with `setdefault`, so an app builds with auth off unless a test
  turns it on. A test of that guard removes the variable with `monkeypatch.delenv` or passes the value to the guard
  directly.

On request the root `conftest.py` also serves the identity and authorization plane for real: `sa_issuer` and
`dex_issuer` (loopback issuers that mint tokens), `openfga` (the pinned OpenFGA server in memory, one per xdist worker
at a time, replaced after 150 tests because it never gives a store's memory back, failing the test when the binary is
missing) and `openfga_store` (a fresh store on it holding the bundled model, with `write()` for seeding tuples as the
catalog's declaration does), `postgres` (the development fixture's pinned Postgres, on ICU's `en-US-u-ka-shifted`
collation as a deployed database orders text (not C), one per xdist worker on a loopback port, failing the test when
`.localbin/postgres` is missing; the plugin `tests/postgres_fixtures.py` over `tests/postgres_server.py`) and
`postgres_database` (a database of the test's own, cloned from the worker's template, which the development fixture's
own `provision.sql` and the revisions build: the three base roles nobody logs in as and the issuer, as the platform's
DBA provisions them, and the schema migrated by the migration Job's own `catalog.core.schema.migrate`; dropped when the
test passes and kept, named in the report, when it fails).

Every database credential is issued and revoked as the store's database engine does it, logged in as the issuer, each
statement set in one transaction (`tests.database_credentials`; a revocation the server refuses changes nothing and
answers `False`): `issue_credential(base)` issues one on the test's database and revokes what is left at teardown, and
`catalog_credential` is the catalog's. `catalog_database`, autouse in the catalog, integration and maintenance suites,
points the `SJOBOD_DATABASE_*` environment a catalog app reads at that database on `catalog_credential`, acting as the
catalog's base role, with a pool of ONE connection and a 2 s acquire timeout, and no relay of events owed on the
catalog's timer (a test ticks it itself; one of the timer asks for `relay_on_its_timer`): a missing GRANT, or a request
path that takes a second connection while its transaction holds the first, fails offline; a test that sends two requests
at once takes `two_connections`, before the fixture that starts the catalog.

`maintenance_database` is maintenance's pool on the same database, acting as `sjobod_maintenance` on a credential of its
own, running on an event loop of its own thread, so a pass the test runs on its thread reads its policy through it as
the worker's does (`Database.read_blocking`). `catalog_pool` is the catalog's pool built the same way, for a test that
drives a door's service without a request, whose commit judges the contract it keeps through it;
`tests.postgres_fixtures.opened_pool` opens either for a module-scoped fixture, and two of them under application names
of their own are two replicas
(`services/catalog/tests/test_a_refs_commit_turn_is_held_by_one_commit_across_replicas.py`; `pool_size` for a pool of
more than one connection).

What a pool exports (its connections, its waits, whether and when its credential was issued and the refresh it is renewed
at) is read through `pool_metrics`, the plugin `tests/pool_metrics.py`: the pools' instruments made on a meter provider
of the test's own, read by pool name with `exported_pools`.

A row a test arranges is written as the server's superuser (`tests.seeding.put_policy`, `read_policy`); a trashed object
is its `sjobod.governed_objects` row, seeded and read the same way (`put_trash`, `age_trash` to move its drop, deadline
and owed step into the past, `read_trash`, `trashed`, `end_trash`, `refile_trash`), and so is a table's row, which holds
its location (`put_table(url, uuid, name=, location=, laid_out=, **columns)`, `put_data_directory`, `owe_table_step`,
`age_table_step` to move a name step past the lease, `owed_tables`, `table_at`, `read_table`, `tables`); a table a test
writes straight to pylance is resolved for a door after its row is seeded (`tests.door_tables.held_and_resolved`).

The step a stopped request left owed, a drop's or a name step's, is settled by running the catalog's tick,
`client.portal.call(owed_steps.tick, Tick(app, get_settings()))`, which runs `name_steps.tick` too; a fault of the
database is staged on it as an operator would (a revoked grant, `ALTER DATABASE ... ALLOW_CONNECTIONS false` from the
server's own database, `tests.seeding.take_away` / `give_back`). A test opening a pool of its own builds its settings
with `tests.postgres_fixtures.pool_settings`. A setting a test puts on the catalog's role goes on the credential (`ALTER
ROLE <catalog_credential.username> IN DATABASE ...`), and `pg_stat_activity.usename` names the credential too: a role's
settings apply at login, not to the base role the session then acts as.

A race between two requests is staged on the database, never with sleeps: the test holds a lock on its own connection
(`LOCK TABLE sjobod.<table> IN SHARE MODE`), sends both requests from two threads with a pool of two, waits until
`pg_stat_activity` shows both of the catalog's sessions waiting on a lock (`tests/catalog_sessions.py`,
`until_waiting_on_a_lock`, which names them by `catalog.core.config.DATABASE_APPLICATION_NAME`), then commits and
asserts both answers (`services/catalog/tests/test_a_departed_principal_holds_no_grant.py`,
`test_two_offboardings_at_once_record_one_deletion`). The governed catalog with `root` its estate admin and a
control-emitter double is the catalog conftest's `administered`.

An outage of the catalog's database is a server of the test's own that the test stops (`stoppable_catalog_database`,
which points a catalog built after it at a database there and returns the server, whose `stop()` is a fast shutdown,
never started again; `services/catalog/tests/test_an_outage_of_the_catalogs_database_is_answered_and_named.py`): the
worker's shared server is never stopped.

A test of the schema command itself (two migrations at once, a schema behind or ahead) stages the schema it needs on the
test's own database as the server's superuser (`DROP SCHEMA sjobod CASCADE`, a stamped revision) and runs the command on
a migrator credential `issue_credential` issued, handed to it as files
(`services/catalog/tests/test_the_release_migrates_the_catalogs_schema_once.py`); the store's issue of the Job's own is
driven through `secret_store` (`SecretStoreDouble.issue`, and `revoke_self` for the login's end).

`secret_store` configures the test's process for a secret store as the chart's env does and answers the store's HTTP API
in the shapes measured on the development OpenBao: the login, each secret a test has it hold, and a token's question
about itself (`lookup`), which a test answers 403 to have the store drop the token (`tests/secret_store_double.py`;
`references/fixtures.md` § A service app). Read a route's `call_count` while its router answers: stopping a respx router
rolls back the calls of every route it held when it started.

It fails a test during which an audit record did not fit its action's model (`off_schema_audit_records`, autouse; a test
that emits one on purpose takes the fixture, asserts on it and clears it).

It also guards the process-global state a test can leave behind. It makes bare `@respx.mock` strict
(`assert_all_called`; a test whose unused routes are the point takes the `respx_allows_unused_routes` fixture), and
around every test, as autouse fixtures, it writes the projected service-account token files the catalog's doors read and
the one a process logs in to its secret store with, and sets `LANCE_AUTO_MIGRATION` to `false` as every app build does
for its process (`lakehouse.service_app.factory`), restoring it after. A new fixture guarding such state goes there too,
so every suite in the repository gets it.

What a service's start builds (the process's own threads, its pool with the commit-turn seats and watches kept for it,
its secret-store session, its OpenFGA client and that client's circuit, the base judge a door is built with) is the
start's, never the process's, so a test that builds such a piece without a start takes the fixture that builds one for
it: `own_threads` (a `ThreadSet`) or `secret_session`, and a door's table built without a request takes
`tests.door_tables.record_judge`.

The store-session cache (`lakehouse.storage.store_session.SESSIONS`) is the process's by design, one session per
identity whichever start keeps it; a test that drives its expiry replaces it with one on its own clock.

The repository root is on the import path through pytest's own `pythonpath` setting, so a helper the suites share
(`tests.secret_store_double`, `tests.bus_double`, `tests.loopback`) resolves under one name from every member's tests
and from the root conftest.
