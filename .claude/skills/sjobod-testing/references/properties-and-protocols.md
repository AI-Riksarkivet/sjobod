# Properties, protocols and flakes in Sjöbod

- **Property tests** (`writing-python` → `references/testing.md` § Property tests) fit four seams: a name's rule
  (`catalog.core.identifiers.require_names`) and the request path's decoding (`catalog.api.path_reading`), a location's
  spellings (`lakehouse.lancekit.base_refs`: `normalise`, `decoded_path`), and the manifest wire's round trip
  (`lakehouse.lancekit.manifest_wire`: `encode_varint`, `read_varint`), each carrying a pair (#914). hypothesis is a dev
  dependency; `make test` runs its default profile, whose random inputs find new failures, and `dagger call test` its
  `ci` profile (`--hypothesis-profile=ci`: derandomized, no example database), since that container sets no `CI`. A
  generator draws part of its alphabet from the characters the rule is about (a space, `+`, `%`): drawn from the whole
  of Unicode, 100 examples rarely hold a plain space, and a property stayed green on a rule that refused one.
- **Protocols to model-check** (`testing-python` → `references/protocols.md`), each a claim on a row that expires and
  is taken over: a project's or warehouse's delete (`catalog.services.delete_runs`: `LEASE`, `free_for_another`), a
  request's owed steps (`catalog.services.request_lease.LEASE`, settled by the `catalog-owed-steps` timer,
  `catalog.api.owed_steps`), a namespace drop's fence (`catalog.services.namespace_fences`) and the drift repair's claim
  (`catalog.services.namespace_judgements`). The warehouse delete's is modelled:
  `services/catalog/tests/test_a_warehouse_delete_runs_alone_however_its_attempts_interleave.py`, a
  `RuleBasedStateMachine` over the real door that parks each delete at its renew. The others have none. A machine is
  proven by breaking the protocol, never by passing: patch each guard away and see it red, and count that the runs reach
  the sequence (a patch that never applies and a sequence never reached both read as green). It runs without
  hypothesis's shrink phase, which replays whole estates past the lane's 300 s per-test ceiling.
- **Flakes** (`testing-python` § Flakes): look first at the `time.sleep` calls left in the offline suites, `grep -rn
  "time.sleep" --include=*.py services/*/tests packages/*/tests tests/integration tests/unit`.
