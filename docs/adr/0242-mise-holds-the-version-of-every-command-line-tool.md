# 0242. mise holds the version of every command-line tool (2026-12-27)

**Status:** accepted.

## Context

Fourteen command-line tools develop, check and build Sjöbod, among them uv, Bun, Dagger, helm and kubectl. Their versions stood
in nine tables in seven files, each with digests and a download of its own: the Makefile, three scripts, the Dagger module, a
GitHub action and the workflow. A move of one version had to find all of them. The full install test in CI took whatever helm was
newest that day, the lanes ran a kubectl one minor version behind the Makefile's, and a commit was checked by the uv of whoever
made it.

The owner chose [mise](https://mise.jdx.dev) for this.

## Decision

- **`mise.toml` names each tool and its version, and `mise.lock` holds its address and digest** for Linux and macOS on both
  processors. A tool the lock file does not hold is not installed.
- **`bin/mise` is committed.** It is mise's own starter and holds the digests of mise itself, so a clone needs bash, curl, tar and
  the system's certificates, and no install script is fetched when a job runs.
- **Everything takes the tools from there, before any the computer has:** `make`, the scripts and the git hooks
  (`scripts/tools.sh`), the Dagger lanes (`.dagger/tools.go`) and CI (`.github/actions/tools`). A tool that cannot come from
  there stops the run, because the script would otherwise take the computer's own.
- **mise reads no configuration above the checkout** (`.miserc.toml`). `mise install` and `mise exec` trust every mise file they
  find in the directories above and run its code, and a checkout can lie below a directory other people may write to.
- **A version that must stand a second time is compared.** An image's tag names the uv, the Bun or the Go it brings, and
  `dagger.json` the engine. `scripts/one_version_each.sh`, a part of `make lint`, fails where two places differ, and where one
  image has two versions.
- **mise holds nothing else.** Commands stay in the Makefile, packages in their own lock files, and images pinned by digest. The
  servers the tests start come out of the images the fixtures run (`make openfga`, `make postgres`, `make openbao`), and k3s has
  its own installer.

## Consequences

- Moving a tool is one line, one command and one commit (`docs/contributions/CONTRIBUTING.md` § Tools).
- A user with an empty home directory got all fourteen tools, 1.1 GB, in 3.2 s (measured 2026-12-27), and a call of `make` or of a
  script takes 0.1 s longer.
- The downloads come from github.com, get.helm.sh, dl.k8s.io and mise.jdx.dev. None goes through GitHub's API, whose limit a
  shared CI address reaches.
- A person's own mise settings and this project's stay apart. The scripts read neither the global nor the system file, so a mirror
  is named in the environment (`MISE_URL_REPLACEMENTS`).

## Alternatives considered

- **mise's own GitHub action.** It takes mise's version and digest in the workflow, a second place for both.
- **mise's tasks in place of the Makefile.** CI's lanes, the documents and the checks that compare them name `make` targets, and
  a second way to run them would bring back two lists.
- **The development container the repository had.** It installed uv and none of the other tools, and no page named it.
