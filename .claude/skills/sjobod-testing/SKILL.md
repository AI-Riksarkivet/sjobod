---
name: sjobod-testing
description: "Sjöbod's pytest wiring, its real-collaborator fixtures, and the row rule for how many tests a change may add: the globbed testpaths, importlib mode, the e2e markers, which lane runs what (make test, check-fast, dagger call test, the e2e-stack lane), what the root conftest already does, and what stands in for Lance, S3, NATS, OpenFGA and a service app. Use when writing, changing, deleting or auditing any test in Sjöbod, when a new tests/ directory runs in no lane, or when a test needs a real collaborator."
---

# Sjöbod × pytest — wiring, fixtures, and the row rule

Load the generic skills first. This one repeats none of them:

- `writing-python` → `references/testing.md`: what a test is for, tiers (integration tests are the
  keepers), red, what is not a test, doubles, async, parametrize.
- `testing-python`: the suite as a whole, including the red-check recipe and pruning.
- `fastapi` → `references/testing.md`: the client that runs the lifespan, an app built at import,
  `dependency_overrides`.

What follows is only what is true of Sjöbod.

## The row rule

A change works a row — a GitHub issue of this repository, title `LH-243: …` (`docs/agents/issue-tracker.md`) — and each row states what it
*Closes when:*.

1. **Find the test that already drives the seam.** Test files are named per claim, not per module, so
   a file name will not lead you there. Search by symbol or route:
   `git grep -l '<symbol>' -- 'packages/*/tests/*' 'services/*/tests/*' tests`. A
   wildcard pathspec must match the whole path, so `'packages/*/tests'` matches nothing.
2. **At most one test per closes-when clause**, and it replaces the test of the same seam rather than
   sitting beside it.
3. **Red check** (`testing-python` § The red check), with `<src-root>` = `<member>/src` and the scope
   `<member>/tests tests/integration <the directories step 1 found> -m "not e2e" -n 16`.
4. **State the net test delta in the commit message**: `tests: +N −M`.
5. **Per-test coverage runs under `COVERAGE_CORE=pytrace`.** On Python 3.15 coverage 7.15.2 has no C tracer and defaults
   to its `sys.monitoring` core, which records a line only for the FIRST test that runs it: a test that runs 42
   production lines showed 3 beside the other tests of its file. The union of executed lines is right under either core;
   the zero-line and subset-twin finders (`testing-python` → `references/pruning.md`) are right only under `pytrace`.
   The suite runs about 1.7× as long under it, and a timing-sensitive test can fail there and pass alone.

Done when: each closes-when clause names the one test that pins it, that test was red with the fix
reverted, and the commit message carries the delta.

## Where a test goes

| The claim needs                                   | Directory                                                                                       |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| One member's code, through its app or public API  | `packages/<m>/tests`, `services/<m>/tests`, so deleting a member deletes its tests and `make test` stays green |
| Several members in one flow, or a fixture from `tests/integration/conftest.py` (`real_ns_client`) | `tests/integration`: a conftest's fixtures reach only the tests beneath it |
| The rendered chart, or a fixture's render         | `tests/chart`, through `tests/chart/chart_render.py` (`render_fixture` for `deploy/fixtures/<name>`) |
| A deployed stack                                  | `tests/e2e-py`, run by the e2e-stack lane unless it carries a marker the lane leaves out: `references/live-suites.md` |

## Wiring

Read `[tool.pytest.ini_options]` in the root `pyproject.toml` for the current values. These are the
consequences it does not spell out.

- **`testpaths` is globbed.** `packages/*/tests` and `services/*/tests` enrol a new member's `tests/`
  the moment it exists; only a new top-level `tests/<x>/` needs adding by hand. Coverage's
  `source = ["services", "packages"]` with `[tool.coverage.report] include_namespace_packages` counts
  every member's `src` in the denominator with no edit.
- **`--import-mode=importlib`.** The `from test_invariants import ...` lines in `tests/chart` resolve
  only because `tests/chart/conftest.py` inserts that directory into `sys.path`; don't copy them. A
  shared helper goes in a plain module, as `tests/chart/chart_render.py` does (`writing-python` →
  `references/testing.md` § Fixtures).
- **Markers.** `e2e` means a live stack: `tests/e2e-py/conftest.py` applies it to everything collected there, and each
  per-suite selector (`cas`, `nats_auth`, ...) rides on top of it; `make test` and CI deselect it. `strict_markers =
  true`, so a marker the root `pyproject.toml` does not register fails collection: register a new one there.
- **An empty parametrize is a collection error.** `empty_parameter_set_mark = "fail_at_collect"`, so a test whose
  cases come off a walk (the routes, the rendered chart) fails collection when the walk finds nothing, instead of
  skipping and asserting nothing. Walk a FastAPI app's routes with `services/catalog/tests/router_walk.py`'s
  `mounted()`: `router.routes` holds included routers as opaque wrappers in this FastAPI.
- **Async is strict.** No `asyncio_mode` is set, so pytest-asyncio runs in strict mode. The `anyio`
  plugin is loaded too; most async tests use `@pytest.mark.asyncio`, so write new ones that way.
- **Code-shape rules live in ruff and import-linter.** A banned name is a `TID251` entry in the root
  `[tool.ruff.lint.flake8-tidy-imports.banned-api]`, and a ban for test code in `tests/ruff.toml`, which every test
  root's `ruff.toml` extends and which replaces the production bans there (`types.SimpleNamespace`, and
  `pyarrow.proxy_memory_pool` outside `tests/measured_pools.py`); the root table carries those two as well, for the root
  `conftest.py`, which no test root's config judges. A sanctioned use takes a line-level
  `# noqa: TID251`, and only a module that IS the seam takes a per-file ignore. A layer rule is a
  contract in `.importlinter` (the lakehouse's, in which no client is a root package: each is forbidden as an external
  name) or, for a member, in its own
  `pyproject.toml` `[tool.importlinter]`; `make lint-imports`
  (part of `make check`) runs `.importlinter`, then every member pyproject that declares `[tool.importlinter]`, found by
  grep, so it names no client and holds with every client tree deleted.

A failure that appears under `make test` and not under `check-fast` points at a test that depends on
sharing a worker with the rest of its file.

## What stands in for what

| Collaborator                  | In a test                                                                                                   |
| ----------------------------- | ----------------------------------------------------------------------------------------------------------- |
| A service app                 | the real app under `with TestClient(app)`, set up per the service's settings shape: `references/fixtures.md` § A service app |
| Lance / lance-namespace       | real pylance on `tmp_path`: `tests/integration/conftest.py::real_ns_client`, `services/maintenance/tests/test_orphan_files.py::_overlay_dataset`. The `MagicMock(spec=LanceNamespace)` behind `::client` cannot see what Lance writes (a table landed at the wrong file version passes), so it serves only routing and error-mapping claims |
| S3 through boto3 / `lakehouse.storage` | moto `mock_aws()`                                                                                           |
| S3 read by pylance or pyarrow | a moto server, the root conftest's `moto_url` (one per module): `mock_aws()` patches botocore, which the native Lance and Arrow clients never go through |
| Outbound HTTPX                | `respx` (`services/maintenance/tests/test_a_table_the_catalog_does_not_govern_is_left_alone.py`)            |
| NATS JetStream                | a real broker through Dagger (`references/fixtures.md` § NATS); the `nats-auth` lane brings its own, with its signers and a TokenReview of its own (`tests/e2e-py/nats_auth_rig.py`) |
| A service's connection to the bus, when what it publishes, or what it does with a delivery, is the claim | `tests.bus_double.BusDouble`, held by the service's lifespan through `session_holding` in place of `lakehouse.events.bus.bus_session`: each publish still passes `publish_event` (its size guard, trace and timeout) and is kept in `.sent`; `failing=` is a bus that does not take it, and `down` a connection that is away. It also hands a followed message to the service's own handling, run on the service's loop (`client.portal.call(...)` under a `TestClient`): `await bus.broadcast(subject, envelope)` hands it to the service's follow of that subject and raises what the handling raises, and `bus.take` / `bus.read` are the stream a reader pages. What a broker does with a connection (its permission table, a session it ends, a duplicate it stores once) is the seam's own tests' and the `nats-auth` lane's |
| A collaborator a door asks, when what it asks is the claim | the shared doubles, each method with the real one's signature: `tests.control_emitter_double` (the control emitter), `tests.lineage_emitter_double` (the catalog's lineage emitter; the real one, `catalog.services.owed_lineage.BusEmitter`, owes each announcement as a row of the app's database through an `owed_publisher.OwedPublisher` and is built with a `LineageWiring`, so a test that puts it on a `BusDouble` builds both on `app.state.database` once the lifespan has run), `tests.vendor_double` (the credential vendor). A person a door is handed: `tests.callers.person`. The catalog's `Settings` with test values: `tests.catalog_settings`. A store's failed answer: `tests.store_answers.answered` |
| A timer's tick, when what one tick does is the claim | no route and no clock: under `with TestClient(app) as client:` call the tick on the app's loop, the catalog's as `client.portal.call(module.tick, Tick(app, settings, clock=..., control=...))` (`catalog.api.ticks.Tick`; `clock` judges a due time, `control` is the emitter it announces on). Whether one replica claims a window is the timer's own test's claim (`services/catalog/tests/test_a_timer_runs_once_per_window_on_one_replica_at_a_time.py`). A door stopped after its change, for the relay of events owed to judge, is stopped at `catalog.api.announcing.Filing.send` (or `.sent` for a row-backed door) and its `intended` rows aged past the lease as the superuser (`services/catalog/tests/announcement_filings.py`, `age_filings`), as `services/catalog/tests/test_a_door_that_stopped_after_its_change_is_announced_by_the_relay.py` does |
| OpenFGA, authz not the claim  | `SJOBOD_FGA_ENABLED` / `SJOBOD_OIDC_ENABLED` left at their default, off; with FGA off the checker allows everything. Where a route needs a named subject, override the catalog's `authenticate` (`catalog.api.security`); where it needs a decision, the catalog's `get_fga_client` (`catalog.api.dependencies`) |
| OpenFGA, authz is the claim   | a real OpenFGA in the offline suite: root `conftest.py::openfga_store`, a store of the test's own on the pinned server, and for the catalog `services/catalog/tests/conftest.py::governed_catalog` (`references/fixtures.md` § The catalog with authorization on). Beyond one service: the model's `.fga.yaml` suite (`make fga-test`), a real Dex and OpenFGA via `dagger call governance-chain`, or on a deployed estate criterion 2's principal × door matrix (`tests/e2e-py/test_the_catalog_is_correct.py`). A live leg that is refused asserts through `tests/e2e-py/refusals.py::assert_refused`: the status and the spec code (`lance_namespace.ErrorCode`), what the door could change read before and after, and no name in the body the caller did not send. Fake the client only for a transport or fail-closed leg |
| The chart                     | `tests/chart/chart_render.py`: `references/fixtures.md` § The chart                                          |

## Skips and prose

- **Skips not to copy**: `pytest.skip("helm not available")` in `chart_render.render_text` and every
  file `git grep -l 'helm not available'` lists. CI provides helm,
  so the skip only hides the test on a developer box.
- **Shapes not to copy**: a test that reads the Makefile, `pyproject.toml`, source or prose instead of running code.
  Don't write a new test in that shape: a code-shape rule goes to ruff or an import-linter contract, and a behaviour
  claim drives the code.
- **Test docstrings and comments follow CLAUDE.md's comment rule**. The `comment-history-gate` prek hook checks staged
  lines; `make comment-gate` checks the worktree; CI's `ms-comment-gate` (`dagger call comment-gate`) checks the lines a
  push or pull request adds.

## References

Read the one that covers the test in hand, before writing it.

| The test | Read |
| --- | --- |
| Needs a real collaborator (a service app, real pylance, a moto server for pylance, a live uvicorn, NATS through Dagger, the catalog with authorization on, the chart): the file to copy from and the parts it relies on | `references/fixtures.md` |
| Uses the catalog's database, a credential, an identity token, the secret store or a pool, races two requests, stages an outage, or sets process-global state | `references/root-conftest.md` |
| Runs in a lane you must name, add or debug: `make test`, `check-fast`, `dagger call …`, `e2e-stack`, `make e2e-<suite>` | `references/lanes.md` |
| Lives in `tests/e2e-py`: a new module or marker, Phase 1's acceptance, the soak, a chaos drill | `references/live-suites.md` |
| Is a property test, model-checks a lease or a claim that is taken over, or is flaky | `references/properties-and-protocols.md` |
