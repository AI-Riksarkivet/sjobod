# 0115. Dagger tracks the newest release (R12, 2026-07-27)

**Status:** amended.

**Decision.** Dagger tracks the newest release. The CLI, `engineVersion` in `dagger.json` and the generated SDK bindings move
together, and the module must compile and list its functions at the new version before the move lands.

**How one version holds.**

- `engineVersion` in `dagger.json` is the version everything runs at: the engine `make dagger-engine` starts, and the CLI
  `mise.toml` pins for this host and for CI (ADR 0242), which `make lint` holds to it. Whether it is the newest release on a
  given day is not something the tree can show.
- An upgrade moves `engineVersion`, `mise.toml` with its lock file and the regenerated Go requirements together, refreshes
  `dagger.lock` with `scripts/dagger.sh lock update`, and re-runs `make dagger-engine` on each host.
- `dagger.lock` pins, by digest, every image and git ref the module's lanes resolve from a tag, so a lane runs what git
  names and not what a tag points at that day. Dagger adds an entry for a lookup it has none for.
- The engine is named `sjobod-dagger-engine`, outside the `dagger-engine-*` prefix every Dagger CLI on a host clears when it
  starts an engine of its own (measured on 0.21.8 and 1.0.0), and other repositories on the host keep theirs.
