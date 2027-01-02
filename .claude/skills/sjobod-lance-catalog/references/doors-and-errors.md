# The spec's doors, the error contract, idempotency

What every door shares: which operations are served, what a refusal looks like on the wire, a resent request, the
read-only window. The one rule for errors is in `SKILL.md`.

## The route grammar

Route grammar: `POST /v1/<object>/{id}/<action>` — everything a reverse proxy needs (authN/Z, routing) is in the PATH,
never only in the body. Path/body id conflict → 400. List ops are GET with query-param pagination; data ops
(create/insert/query) are Arrow IPC, not JSON; count/explain return plain text.

## The spec's operations

All 54 operations are routed, and a stock client drives each on the deployed estate
(`tests/e2e-py/test_the_catalog_is_correct.py`). `tests/integration/test_spec_conformance.py` asserts that every op in
the vendored `lance_docs/ns_catalog/spec.yaml` has a served route; the module takes its rows from the same file. Past
each door's gate, six answer the spec's 406 (code 0): the two index builds (the lakehouse builds nothing, ADR 0162),
the two multi-table commits, `batch_create_table_versions` and `batch_commit_tables`, because the catalog judges one
table version at a time (`versions.py::_batches_are_not_judged`), and `backfill_column` and
`create_materialized_view`, which the native `dir` backend stubs, and `alter_transaction`, which the `dir` backend
answers SUCCEEDED having applied nothing (measured on pylance 13.0.0).

## Spec doors and Sjöbod's doors

`project` and `warehouse` are Sjöbod's objects, not spec objects — their endpoints (`/management/v1/projects`,
`/management/v1/warehouses`, …) are ours, and the catalog's registry and FGA are the only project store (there is no
controlplane service, ADR 0157). Keep their errors in the same problem-body format so one client error path serves the
whole API. `/v1` holds only spec operations (ADR 0156): every Sjöbod-only route is served under `/management/v1`,
projects on `/management/v1/projects`, and a Sjöbod route on `/v1` answers 404.

Every spec operation is served at the spec's own method only: pylance 14.0.3's REST client sends POST for `count_rows`
and `tags/list`. `tests/integration/test_spec_conformance.py` walks the served route table for both directions.

## A route suffix no rung map declares

A route suffix no rung map declares is REFUSED for every caller rather than defaulted to a rung — `InternalError`
(code 18, 500), audited and logged at ERROR with the path, because only a route shipped without its rung reaches it —
so a new door ships with its entry in `OWNER_SUFFIX_RELATION` or `WRITER_SUFFIX_RELATION` (or a trailing word in
`read_actions.META_READ_ACTIONS`/`DATA_READ_ACTIONS`, which the read-only window judges by too) —
`services/catalog/tests/test_an_undeclared_door_is_refused.py` walks every mounted route and fails on one that has
none.

## An operation's published name

An operation's published name is its route function's, in PascalCase
(`lakehouse.service_app.factory._operation_name`), so a function serving a spec operation carries the spec's name in
snake_case (`alter_table_add_columns` → `AlterTableAddColumns`), and two functions of one name fail the app's build.
Renaming a route function changes the operator's generated client and its callers. Pinned by
`tests/integration/test_spec_conformance.py`.

## A transaction is answered on its table

A transaction is `<table id>$<transaction>` and is answered on its table: describe asks `can_get_metadata` and alter
`can_write_data` on the table the id names, an id of one segment is refused 400 first
(`identifiers.transaction_table`), and describe reads through the door's resolution (`TransactionTableDep`,
`DoorTable.read_natively`). A property that is neither Lance's own nor `sjobod.*` is the writer's text and can name row values:
without `can_read_data` it is left out and counted in `sjobod.properties_hidden`. The model has no `transaction` type. `refresh_materialized_view` refuses every caller 403:
it needs `can_refresh` on a view, and no view exists to hold it.

## What stock pylance implements

pylance's `RestNamespace` implements 51 of the 54 (measured on 14.0.3): `update_field_metadata` (served here),
`batch_create_table_versions` and `batch_commit_tables` fall to the `LanceNamespace` base class, which answers code 0
itself and sends nothing, so a client reaches them through the spec's generated `lance_namespace_urllib3_client`.
`CreateTableVersion` is served under `managed_versioning=true` (ADR 0157): see `version-create.md`.

## Names to grep

Spelling matters when grepping: the spec op and the served route are SINGULAR — `POST /v1/table/{id}/backfill_column`
(`spec.yaml:1580`, `endpoints/columns.py`) — while `alter_table_backfill_columns` is the native method it wraps.

The spec's *minimum* is 8 metadata ops; we carry the whole list including versioning, tags, branches, indices and
transactions.

## A Sjöbod error with its own name

There is no second exception family: every failure body is `lakehouse.problems.envelope.problem_body`'s, with `code`,
and a 5xx `detail` is `Internal Server Error` whatever raised it, its message in the log only. A Sjöbod error that
needs its own name subclasses the spec class whose code it answers (`IdentityTokenUnavailableError`,
`ProviderUnavailableError`, the mirror's `IssuerUnansweredError` and `lakehouse.database`'s `DatabaseUnansweredError`
are `ServiceUnavailableError`s, 503 code 17, and its `TransactionRolledBackError`, a deadlock or a serialization
failure, 409 code 14, each answered under its own name); one that carries what landed of the caller's own objects
mixes in `ns_errors.ProblemExtensions`, whose members may never name one the envelope owns.

A client dispatches on the problem's `code`, and where two refusals of one door share a code, on its `type`, which the
envelope derives from the error's class name: a delete refused for protection is `ProtectedTableError` (code 19) or
`ProtectedContainerError` (code 3), whose extension member `protected` names the object, and a project or warehouse
that still holds children is `ContainerHoldsError` (code 3), whose `holds` lists them; what holds it is its trash in
`HeldInTrashError`, and the bytes of destroyed tables, which a cascade does not take, in `BytesAwaitingPurgeError`,
both code 3 with the same `holds` (`catalog.api.authz.hierarchy`).

## No existence oracle

No existence oracle on destructive doors. `delete_warehouse`, `delete_project` and `_set_warehouse_status` all
collapse `PermissionDenied` into the missing object's not-found (`catalog.core.not_found`: `ProjectNotFoundError`,
`WarehouseNotFoundError`, `RoleNotFoundError`, each the spec's `NamespaceNotFound`, 404 code 1, ADR 0226 §2), so "not
yours" and "does not exist" are byte-identical and the door cannot enumerate ids. CREATE doors deliberately do the
opposite (`require_project_exists` 404s naming `POST /management/v1/projects`) because that 404 is a fix the caller
needs. The rule holds for every such door.

A refusal over a held location names no holder: the holder is a table the caller may hold no grant on, so a register
at a held location answers the overlap judge's own sentence (`table_bases.occupied_location_refusal`), and the undrop,
rename, destructive drop and data-directory refusals say "another table". Each logs the holder at WARNING for the
operator.

## An audit record's fields

An audit record's fields are its action's model (`lakehouse.governed.audit_records`, one class per `AuditAction`): a
new field or action goes there first, then `make audit-schema`. A record that does not fit is written all the same and
logged as `audit_record_off_schema`, which fails the test that made it (root `conftest.py`,
`off_schema_audit_records`).

The refusal of one relation is audited by `decisions.audit_denied` alone, for a single check, a batch and a vend: it asks
once more whether a lock refused (`audit.lock`), and never lets the caller's answer tell. Which relation to ask is read off the
model (`fga_model.lock_subtracted`), so each `but not` of a lock in `model.fga` names a relation of its own object. Under a
permit the account and the person are both asked. A new door that refuses by `batch_check` calls it with what it refused.
A name that holds nothing under a permit is asked about a lock too (`decisions._ask_as_of_a_hidden_one`).

## Service-account tokens and batches

A service-account token is refused when it was minted for longer than an hour (`SJOBOD_SA_MAX_TOKEN_SECONDS`, chart
`auth.serviceAccountMaxTokenSeconds`, ADR 0083): the door verifies offline, so the lifetime a token was minted with is
how long it outlives its pod and account. A batch names at most 100 tables (`rungs.MOST_TABLES_IN_A_BATCH`, 400 at the
shape rung).

## Identity headers

Identity headers: `api_key` → `x-api-key`, `auth_token` → `Authorization: Bearer`; arbitrary context maps BOTH WAYS
through a `header.<name>` context KEY — `{"header.x-trace-id": "abc"}` is sent as `x-trace-id: abc` (prefix stripped)
and every response header returns as `header.<name>` (`spec.yaml:2482-2489`; `ns_catalog/catalog/rest/index.md` §
Context Header Mapping). Identity given both in the body and in a header is taken from the header
(`catalog/rest/index.md:64`).

## A request under a permit

`x-lance-permit` holds the id of one permit (ADR 0244). `catalog.api.permit_gate.judge_the_account` judges it from the
headers, before the body, and puts the permit on the caller (`ServicePrincipal.permit`). A door is closed to permits until
`OPEN_DOORS` lists its method and route template, and it then declares `Depends(document_the_header)`. List a door only
once everything it answers is asked under the permit.

Every question about a caller takes an `Asker` (`lakehouse.governed.asker`), got from `caller.asker`, never a principal's key:
under a permit `fga_reads.check` and `batch_check` ask that the permit covers the object, and the account and the person in
one batch. `objects.within` adds what the permit covers through a namespace above the object; a call that forgets it
refuses more, never less. `Asker.alone` is for a question no permit narrows, and raises 403 under one. A project, a
warehouse and the root are never covered. `vend_on_spec_door` gives a credential of the read tier alone
under a permit, for `vending.SHORTEST_SESSION_SECONDS`, and none that would outlive it (`table_credentials._mint_within`).

A list under a permit starts from what the permit names (`catalog.api.authz.permitted`), never from ListObjects, and the
guard admits it through the same module. `ListingTokens` seals the permit's id into a page token. A door that answers
something no rung covers, as `GET /management/v1/tables` does, stays closed.

`permit_gate.name_the_permit` runs before the caller is authenticated, so the `authn` record names the permit too. A name that
holds nothing is asked about as a hidden object would be (`decisions._ask_as_of_a_hidden_one`), and an object no uuid
identifies counts as absent (`objects.object_told_to`), so neither time nor an outage tells them apart. The scope of an
`Idempotency-Key` holds the permit (`idempotency.scope_of`).

The router's guard (`route_guard`) reads the permit again once the body is in, for every door that declares one
(`permit_gate.require_still_standing`); `vend_on_spec_door` reads it right before it asks the store for a credential, and a
write before each attempt to commit (`DoorTable.require_still_permitted`). A door that commits another way calls that too.

Insert and merge-insert are open at the rung `writer`. Whom a request acts for is a `run_context.Originator`, got from
`dependencies.request_originator`: under a permit its person and id, otherwise the person `x-lance-originator` claims. Before
another writing door is listed, follow it into every record of the write, the ones made later from a row included; a lineage
marker keeps the person alone.

A request whose `Connection` names a header it carries, other than the connection's own, is refused 400 in every pod, before it
is passed on to the rows pods and before it is judged (`catalog.api.connection_headers`): the header would be lost on the way.

`PermitEndedError` (403, code 15) carries `permit_state`, for the account the permit names alone. Pinned by
`services/catalog/tests/test_a_request_presents_a_permit.py`. `PermitNotMadeError`, with the code of whatever refused the make,
carries `permit_refusal`, `permit_field` and `permit_object`, which the console places its words by
(`console/src/lib/permits/words.ts`): a new reason joins the list in `lakehouse.problems.ns_errors`.

## Requests refused for their size

A query refused for its size is `TooManyRowsError` (code 13), whose member `rows_that_fit` is the largest `k` that
fits (`catalog.core.query_bounds`), and so is an update or a merge, whose `rows_that_fit` is the most rows of one
request (`catalog.services.tables.rewrite_bounds`). Both ask `catalog.core.scan_bounds` how wide a row is and what one
request may hold, a third of the pod's memory limit; a scan the catalog runs itself takes its batch size there too.

A `full_text_query` is held to the same third by what it searches for (`catalog.core.text_query_bounds`, 400): the number
of its texts, their characters by `fuzziness`, and the rows no index covers where it combines texts. The byte counts are
measured on pylance 15.0.0, so measure them again when it moves.

A client's commit at `version/create` is refused the same way, by the third of the catalog's own pods' limit
(`resources.catalog`, not the rows pods'): 8 bytes for each key it writes (`catalog.core.primary_keys`) and 40 for
each row it moves (`catalog.services.row_versions`), its `rows_that_fit` the most rows of one commit. The console
reads those, never the sentence.

## A caller's SQL is judged before Lance plans it

A caller's SQL is judged before Lance plans it, all of a request's expressions in one call
(`catalog.core.expression_bounds.refuse_unbounded_expressions`, 400). Once the table is open, what they read of its
large values and build of them is held to the request's budget: where Lance picks the batch by
`catalog.core.expression_reads.refuse_a_scan_past_the_budget`, and where the catalog does (`count_rows`,
`add_columns`, an erasure) by `rows_a_batch_building`, which answers the batch and refuses where one row a batch does
not fit (400).

SQL that pylance 15.0.0 answers as something else than it says is refused 400 there too, one call a door with the columns
it names (`catalog.core.expression_meaning.refuse_misread_expressions`; a merge's are `merge_schema`'s). The forms, their
right spelling and what is let through are in `docs/API.md`. Beside a type Lance misreads, the module takes only the shapes
measured to be right and refuses the rest; a shape is added there once it is measured. A new door that takes a caller's SQL calls both. The catalog's
own SQL does not pass through it: `erasure_columns` joins a predicate's copies with OR. The module goes with the upgrade to
the first release that holds the fixes, which are in v17.0.0-beta.6, but for its refusals of words that Lance parses and
leaves out (a length, a size, ARRAY or a FORMAT in a cast; more in or after a call than its arguments): that beta still does.

## A change Lance would misread is refused

What the request and the table's schema tell is refused (400) before Lance runs: a merge's key, and rows that hold only
part of a struct (`tables.merge_judge`). Where only the stored rows tell, as at the column doors (`tables.schema`), the
door passes `judge` to `tables.commits.commit_stamped`, which calls it with the version followed and the staged one before
the finalize; a refusal leaves the table as it was.

## 503, 429 and Retry-After

Every raised 503 (code 17) is answered with `Retry-After: 5` and the detail "Service Unavailable" (a 5xx's redacted
detail is its status in words), the catalog's database's outage among them (ADR 0230 §12), and every raised
`ThrottlingError` (429, code 21: the commit feed's seats and the queue for many tables' figures, `catalog.api.load_shed`) with `Retry-After: 1`
(`ns_errors._HEADERS`). A refusal whose `Retry-After` window differs from its status's (maintenance mode, the signing
gate) is built, with `envelope.problem_response`, and one answered in a pure-ASGI layer before the app's handlers (the
write shed) with `envelope.send_problem`; a request past its deadline is answered 503 with none.

The probes are not error bodies: `/livez` answers `Liveness` (`stalled` at 503) and `/readyz` `Readiness`, whose
`components` name the catalog's database, a reported dependency (`degraded` while it is down).

## What the published OpenAPI declares

The published OpenAPI declares on every spec operation the error statuses `spec.yaml` lists for it, with the problem
body, and 406, which any of them may answer (`lakehouse.problems.spec_routes.UNSUPPORTED_STATUS`, ADR 0020 row 11);
every other operation's 400 for a body or parameter it cannot read names the same `ProblemDetails` (ADR 0232: no door
answers a 422, and the router refuses, 400, a query parameter the route does not declare, so a spec body field such as
`version` is never read from the query, and a body field its model does not define, at any depth, which the spec's
generated models would drop: `catalog.api.body_fields`, ADR 0243), every operation's 503 names the optional `Retry-After`
it carries (a probe's own 503 is kept), and every operation's `default` names the problem body.

`packages/lakehouse/tests/test_ns_errors_contract.py` pins the map against the ENUM, so the next spec-added code fails
a test instead of a client.

## The read-only window and the signing gate

The read-only maintenance gate (`catalog/api/maintenance_mode.py`) refuses writes on both mounts. It classifies a
request by the ROUTE it matches, never by its path text, since a name can spell a read action
(`DELETE /management/v1/projects/list`): GET, HEAD and OPTIONS read, DELETE, PUT and PATCH write, and a POST reads
only when its route's last literal segment is a listed read action (the vend door at the read tier alone); a POST
matching no route writes.

Through the window the spec vend doors vend at most the read tier (`write_doors.spec_vend_tier`), and every one of the
catalog's timers but the repair of the locks is held: it claims nothing and runs nothing, and the first window after the
read-only window does the work (`catalog.api.timers`, `catalog.services.timer_windows`). The chart's one `readOnlyWindow` renders the flag into
the catalog and maintenance's worker alike. The same classification refuses every write the catalog would announce
while it holds no signing key (`catalog/api/signing_gate.py`): 503 code 17 before the commit, since an announcement
signed after the commit could not be made.

## `Idempotency-Key`

An `Idempotency-Key` converges a resent write; it is optional on every keyed door, and which doors are keyed is one
rule (the module docstring of `catalog.api.idempotency`): every door whose write a blind retry would apply AGAIN. That
is a table's create, declare, drop, undrop, rename, deregister, register and restore, the four row writes (insert,
merge_insert, update, delete), a namespace's create, drop and undrop, a project's and a warehouse's delete, and a permit's make.

No other door takes one: its blind retry is refused (a column's add, alter or drop, a tag's or a branch's create or
delete, `version/create`) or sets the same state again (a metadata update, a project's or a warehouse's create). A key
is one request of one operation on one object (the door, for an insert its mode, for a row write its ref, and the
object's canonical id, plus the SHA-256 `request_digest` of the body bytes as received, every query parameter as sent
and the `x-sjobod-*` run headers), answered with its first response when the same request is resent; the key sent with
a different request (other bytes, even the same rows encoded differently, or other parameters), or on another door or
object, is refused 400 (code 13).

A claim given back after a refusal is taken by the corrected request under its own digest. A door that declares no
body (a table's drop and undrop, a namespace's undrop, a project's or a warehouse's delete) reads none, and its digest
is of its parameters. The digest is taken in `KeyedDoor.begin`, after the door's authorization, off the event loop,
without copying the body. The declare door remembers its answer without the credential it vended: a replay's caller
asks DescribeTable for one.

## The claim behind a key

A key is a row of the catalog's database (`sjobod.idempotency_keys`, `catalog.services.idempotency_records`): a claim
is one transaction that inserts the row or locks and judges it. An attempt holds the key for a lease on the database's
clock (`LEASE`, 60 s) its request renews every 20 s; a fault (a 5xx or any other exception) ends the lease at once
(`mark_lost`) and a refusal gives the key back (`release`), except a takeover refused as of unknown outcome
(`Converge.outcome_unknown`) and a key whose row records a planned commit (`release` checks `planned_versions`): their
lease ends, so the next resend is judged the same.

A claim whose lease ended unanswered is taken over, and the claim says so (`TakenOver`): a row write run again would
apply twice, so the four row writes stamp the key and their answer on the commit (`sjobod.idempotency_key`, by the
caller's scope, and `sjobod.idempotency_answer`, the response's fields besides the version; neither may ride a stock
commit), and land as exactly the version each attempt records before it commits (`idempotency_records.plan`, through
`commit_stamped(fence=KeyFence)`), which reads the committed versions any attempt under the key planned before each
plan and raises `CommittedUnderKey` for the one carrying the key; the door answers from it without announcing again
(`endpoints.data._keyed_commit`). Each records its answer right after its commit, before the lineage emit, so a
failure after the commit is answered on resend rather than run again. The catalog's timer `catalog-idempotency-expiry`
deletes the rows past their lifetime (`catalog.api.idempotency.LIFETIME`, a day), never one an attempt holds.

## A resend whose first attempt was lost

Every other keyed door claims through `KeyedDoor.begin(target=, takeover=, captured=)`, the key bound to the route
that matched (`door_endpoint`), and `takeover` is required (`Takeover`): JUDGED (a judge, `Announcer.landed`: answered
from what the lost attempt recorded with `Converge.intend` before it changed anything, run when its evidence is not
there or nothing was intended; the recoverable drop, whose row carries the id the drop minted (`drop_id`,
`TrashRecord.drop`), evidence `TrashedUnder`, which its announcements are filed under too: its mark is its commit, so
`Announcer.landed` reads it landed if and only if the row is marked by that id, with no read of the store; the trash
release refuses while a filing on the object stands, so no purge ends a row before its drop is told; a table's create
(not Overwrite), declare, register, undrop, rename and deregister and a namespace's create and undrop are judged too,
a create on the uuid it minted before it wrote and passes to `creation.create_table`, landed once the name resolves,
written, to it) or `"unknown"` (refused 409 code 14, the claim kept: restore, a create with mode=Overwrite, a
namespace's drop, a project's and a warehouse's delete, a permit's make). Where the lost attempt's row still owes its create, register,
rename or undrop, which the catalog may yet take back, the judge raises `DropAtWorkError`: the resend is refused 409 code
14 with the claim kept and is told to send the same key again, and once the step is settled the key answers or runs.

A second run is refused as unknown too when the name now names another object than the claim captured, and a judge
whose read fails (a store or database that does not answer) is. A drop, a deregister and a rename keep on their claim
the object their name resolved to (`Captured`); a resend whose name holds nothing is asked the same rung on that
object by the router (`decisions.require_rung` → `idempotency.captured_object`), and anything else (no key, no record,
another caller, door, name or request) meets the refusal any missing name gets.

A deregister, and a destroying drop that left nothing for the purge, revoke the grants, so their resend is refused as
a missing name is; a destroying drop whose bytes wait for the purge keeps them until its release, and its resend is
answered its first response.

## The control-event vocabulary

The control-event vocabulary is a wire contract in three files. `ControlAction` / `ControlObjectType`
(`lakehouse/events/control_events.py`) reach the frontend through `docs/catalog-openapi.json` →
`frontend/console/src/lib/api/generated/catalog.ts`. Adding an action without `make openapi` +
`bun --cwd=frontend run gen:types:catalog` leaves the TS client unable to name an event the backend publishes, and
CI's `openapi` gate (`dagger call openapi`, `make openapi-check`) fails on the regenerated spec's diff. Same for
`TupleOrigin` (`lakehouse/governed/fga_writes.py`) — an origin string not in the Literal is a `ty` error, not a
runtime one.

## The control events page

`GET /management/v1/events` reads the control topic's stream by sequence (`lakehouse.events.bus.Bus.read`), its cursor
the stream's sequence, so any replica answers any poller and the Service balances every request (ADR 0216).
