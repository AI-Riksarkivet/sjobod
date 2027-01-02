# The live suites: `tests/e2e-py`

- **The e2e-stack lane runs every `tests/e2e-py` module it can serve** (ADR 0167). Every offline lane
  deselects `e2e`; the lane's first session selects by the markers a module does NOT carry (`phase1`,
  `nats_auth`, `rustfs_provisioning`, `edge`, `cleanup`, each with its reason in
  `scripts/e2e_stack.sh`; the lane runs the observability fixture, whose Collector every service exports to as itself, so the
  `observability` suite runs in it, ADR 0214, ADR 0215), under `--require-live`, so a new module runs on push the day it lands and one
  the lane cannot serve fails the lane. A module that needs what the lane does not stand up gets a
  per-suite marker registered in the root `pyproject.toml` with a `make e2e-<suite>` target (listed in
  `E2E_SUITES`), the lane's exclusion with its reason, and either the lane that runs it (`ci.yml`, a
  `.dagger/*.go` lane) or, in its marker's description, `runs in no CI lane:` and why
  (`scripts/every_e2e_suite_runs_in_a_lane.py`, in `make lint`, collects each lane as it runs and refuses a marker no
  lane selects without one). A `make e2e-<suite>` target alone is not CI. `tests/unit/test_e2e_collection_gate.py` checks only that
  `tests/e2e-py` collects without an error and what a live drive selects from it.
  A change that deletes a suite deletes its marker, its target, its `E2E_SUITES` entry and every
  script line that names it: pytest exits 4 on a path that does not exist and 5 on a marker no test
  carries, and either kills the lane.
- **Phase 1's acceptance reads one drive.** A `phase1` module (one per criterion) asserts on the bring-your-own scenario
  `tests/e2e-py/byo_scenario.py` drives once per session (`conftest.py`'s `byo_tenant` and `byo_run`), so a session
  running several modules reads one tenant and one run; add what a new criterion needs to `ScenarioRun` rather than
  driving again. A criterion whose claim is about the catalog's doors rather than the run (criterion 2's principal ×
  door matrix, `test_the_catalog_is_correct.py`) makes its own objects in the shared tenant's warehouse, under names
  that do not carry the project id, so the other criteria read only what the scenario made. The bus is read through
  `tests/e2e-py/bus.py`, by sequence, with no consumer of its own. What every criterion reads to call the estate correct
  (each ref's history, the commit feed's events about the drive and each table's uuid) is `tests/e2e-py/correctness.py`,
  so a new criterion holds the estate to the same readings. The acceptance is the marker, not a file list: `make
  e2e-phase1` and the e2e-stack lane run `-m phase1`, so a module joins both by carrying it; the scenario's own module
  (`test_a_bring_your_own_pipeline_runs_end_to_end.py`) carries it beside `byo_pipeline`.
- **The soak reads a kept drive five minutes later.** A run passed `--keep-drive PATH` keeps the scenario's tenant when every
  test it ran passed, and records the drive at PATH (`tests/e2e-py/kept_drive.py`); a run passed `--soak PATH`
  resumes it, runs `test_the_estate_stays_correct_while_it_runs.py` (marker `soak`, deselected without `--soak`)
  once `LANCE_E2E_SOAK_SECONDS` (300 by default) have passed, and removes the tenant when it passes. The e2e-stack lane soaks
  at once (`LANCE_E2E_SOAK_SECONDS=0`) so keeping and resuming run on every push; the deployed estate soaks its five minutes
  through `bash scripts/e2e_live.sh -m soak --require-live --soak PATH` or `make e2e-soak`.
- **A chaos drill runs only when the run asks for it.** A test marked `chaos` takes a dependency of the release down, so
  `tests/e2e-py/conftest.py` deselects it unless the run passes `--chaos`: a plain live drive, `-m phase1` included,
  runs none, and a run that asks for them runs them after every other test it selected
  (`tests/unit/test_e2e_collection_gate.py`). Criterion 5's drills (`test_the_estate_is_resilient.py`) and a lock's
  (`test_a_lock_holds_while_a_part_of_the_release_is_down.py`) carry both
  `phase1` and `chaos`; the e2e-stack lane runs them with `--chaos`, and the deployed release only through an explicit
  `bash scripts/e2e_live.sh -m phase1 --require-live --chaos` or `make e2e-chaos`. A drill acts through
  `tests/e2e-py/chaos.py`, which takes each dependency down without destroying what it holds, and restores it in a
  `finally`.
