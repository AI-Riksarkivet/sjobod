# Quick Start

This page gets you from a fresh clone to a running estate. On a new computer, `scripts/new-machine.sh` walks through
all of it: the clone, the tools, and the k3s estate installed from empty.

## Prerequisites

- **git**, **curl** and **make**.
- **Docker Engine** — runs the [Dagger](https://dagger.io) engine and nothing else. Dagger builds every image.
- For the in-cluster estate: a host that can run **k3s** (`make k3s-install` installs it).

Every other tool comes by itself: uv for Python, Bun for the console, helm, kubectl and ten more. The first `make` downloads
them with [mise](https://mise.jdx.dev) at the versions `mise.toml` pins, and checks each against its digest in `mise.lock`.
What your computer already has is neither used nor changed.

To have the same tools in your own shell after that, add this line to `~/.bashrc`, with the path of your clone:

```bash
eval "$(~/Desktop/sjobod/bin/mise activate bash)"
```

They come first only inside the clone. For a single command, `scripts/tools.sh kubectl get pods` does the same.

## Install

```bash
make install        # tools, dependencies, git hooks, subcharts, Claude Code's plugins
make test           # the tests that need no cluster
make check          # format, lint, types, contracts, generated files current
```

The last two need the Dagger engine: on a new computer, run `make dagger-engine` (below) before them.

!!! warning "Shared virtualenv"
    A plain `uv sync` prunes the shared venv to the root + dev members. To keep
    every workspace package available, use `uv sync --all-packages` and launch
    long-running processes with `uv run --no-sync` so they don't re-prune it.

## Run the lakehouse (k3s)

The lakehouse services (catalog, maintenance) need NATS JetStream, OpenFGA and
an object store, so they run in-cluster. Development installs those prerequisites from `deploy/fixtures`, each its own
release, before Sjöbod's:

```bash
make k3s-install      # one-time: k3s (sudo)
make dev-registry     # one-time: the image registry; restarts k3s (sudo)
make dagger-engine    # one-time: a Dagger engine that may push to that registry
make k3s-build        # build the images git pins that the registry lacks
make k3s-up           # the fixtures, then Sjöbod: the lakehouse and its console
make k3s-operator     # the Sjöbod operator
make k3s-tenants      # the projects, warehouses and grants git declares
make k9s              # inspect it
```

### Open the console

In another terminal:

```bash
kubectl --kubeconfig ~/.kube/k3s.yaml -n kube-system \
  port-forward svc/traefik 8080:80
```

Open <http://localhost:8080> and sign in as `alice@example.com` with the password `password`. The development sign-in knows
five people with that password. Alice administers the lakehouse; Bob, Carol, Dave and Erin hold only what git or a person
gave them. [The console](console.md) shows what each page is for.

### Fill it with something to look at

In the console, open the project `default`, then **Warehouses**, and make one with **New warehouse**. On its **Connect** tab
press **Copy token**, and put the token in a file only you can read. Then run the first three parts of
[Use Sjöbod from Python](python.md), up to and including "Name the run and its inputs", with these set:

```bash
export SJOBOD_CATALOG_URL=http://localhost:8080/api/catalog
export SJOBOD_TOKEN_FILE=<file holding the token> SJOBOD_WAREHOUSE=<your warehouse>
```

The tables `orders` and `totals` then stand under `sales` in your warehouse. The page of `totals` shows its rows, its
versions, and the job and the table it was made from.

See [Deployment](../architecture/deployment.md) for the prerequisites, the images, how a new build reaches the release
and the in-cluster loop.

## Run the console locally

```bash
make dev-k3s          # with live reload, against the cluster's Gateway and Dex
make dev              # the same, against the Gateway SJOBOD_EDGE_URL names
```

Both read their sign-in settings from `frontend/console/dev/config.json` (`CONSOLE_CONFIG_FILE` names another file), and
`SJOBOD_EDGE_URL` is `http://localhost:8080` by default.

The console is a single-page app with no backend of its own: the browser signs in to the estate's Dex and calls the
lakehouse's `/api/*` with its bearer, so it needs the k3s estate (or another edge on `SJOBOD_EDGE_URL` that also serves
the issuer `dev/config.json` names) behind it. With `/config.json` missing or malformed it runs nothing and shows why.
Its Playwright suite runs against mocked upstreams instead: `bun --cwd=frontend run test:e2e`.

!!! tip "Frontend host binding"
    The Vite dev server binds loopback-only by default. Start it with `--host`
    (e.g. `bun --cwd=frontend/console run dev -- --host`) to reach it over IPv4 `localhost` or the LAN. Signing in
    from another origin needs that origin's `/auth/callback` among `sjobod-console`'s redirect URIs and the origin in
    Dex's `allowedOrigins`, both under the Dex fixture's `console` value (`deploy/fixtures/dex/chart/values.yaml`);
    only `http://localhost:5173` is there.

## Common commands

| Goal | Command |
|---|---|
| Build everything | `make build` |
| Single Python test | `uv run pytest services/catalog/tests/<file>.py::<test_name>` |
| Frontend type-check | `bun --cwd=frontend run check` |

Next: read **[Configuration](configuration.md)** for the environment variables that wire the services together.
