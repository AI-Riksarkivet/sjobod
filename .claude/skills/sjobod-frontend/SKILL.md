---
name: sjobod-frontend
description: The console, Sjöbod's one SvelteKit 3 + Svelte 5 single-page app in `frontend/`, with no backend of its own: routes and navigation, browser sign-in (OIDC + PKCE, `/config.json`, the CSP), the data layer (`reads.svelte.ts`, `*.api.ts`), the bell, the `/workbench` dock, and the gates. Use when touching any `.svelte` or `frontend/` file; when adding a route, a page, a read or write, a guard, a dock panel or a frontend dependency; when the bell lists a write wrongly or not at all; or when sign-in loops, a call 401s/404s from the browser, the CSP blocks something, or a frontend gate fails.
---

# Sjöbod frontend — the console

Every JS/TS file lives under `frontend/`, its own bun 1.5.0 workspace root (`package.json`, `bun.lock`, `knip.json`,
`.oxlintrc.json`, `.oxfmtrc.json`, `patches/`). Invoke everything scoped: `bun --cwd=frontend run <task>`.
The `--cwd=` form matters — `bun --cwd <path>` with a space silently no-ops. There is no Turborepo: the root scripts
are plain bun (`bun run --filter '*' <task>` or explicit sequences), so a task over a package runs only if that
package declares the script.

The workspace has **one member**, the console (`workspaces = ["console"]`, ADR 0223). Its design system is
`@ui-kit/core`, a dependency from the `ui` repository pinned to a full commit sha in `console/package.json`; its
`exports` name its `src/`, so the console compiles it from source and nothing builds first. A component is changed in
that repository and reaches the console by moving the pin. Code with one consumer lives in that consumer: the console's
shell is `#lib/shell`, its API client `#lib/api`, its graph views `#lib/flow`, its workbench's panels and named views
`#lib/dock`.

Styling and component authoring live in **`sjobod-styling`**; Svelte 5 and SvelteKit idioms in `svelte-skills:*` and the
`svelte` MCP.

The console is **the lakehouse's own UI** (ADR 0193): it reaches the catalog only through the public doors
any client uses, and the **product chart** ships it (`chart/templates/console.yaml`, `console.enabled`): the Deployment
and Service `sjobod-console` (image `web-console`, port `console.port` 3000), the ServiceAccount `sjobod-sa-console` with no
token mounted (the console calls no door as itself), the ConfigMap `sjobod-console-config` holding `/config.json`, and the
HTTPRoute `sjobod-console` sending `/` to it. `serve.ts` answers `/readyz`, the chart's readiness probe (it depends on
nothing but the files it read at start, so serving is being ready), and on SIGTERM stops accepting, answers the
requests in flight and exits 0. `make k3s-up` installs it with the lakehouse. The no-client lint
(`scripts/lakehouse_names_no_client.py`) scopes `frontend/` too, so no file here names a client.

## The one app

`frontend/console` (package `console`) is a SvelteKit app built with `@sveltejs/adapter-static` and `fallback:
'index.html'`; the root `+layout.ts` sets `ssr = false` and `prerender = false`. Nothing renders on a server, so browser
globals are fine anywhere, and there is no `+server.ts`, `+page.server.ts`, `hooks.server.ts` or `server` directory —
adding one is adding a backend, and the console has none (ADR 0193).

**SvelteKit 3's config and filename rules.** The project config is the `sveltekit({...})` call in
`console/vite.config.ts` (adapter-static, the CSP, `compilerOptions.experimental.async`); a `svelte.config.js` in the
console is a build error. `#lib/*` is a Node subpath import declared in the console's `package.json` `imports` and
written with the file's extension (`#lib/doors.ts`, `#lib/reads.svelte.ts`, `#lib/data/LabelChips.svelte`). Kit 3 reads
a file named `remote.*` (`/[/.]remote\.[^/]+$/`) as a remote-functions module, which is a build error without
`experimental.remoteFunctions`, and any `server` directory or `*.server.*` / `server.*` file as server-only
(`src/exports/vite/utils.js`); a directory named `remote` does not match, so the `remote/` folders of `*.api.ts` modules
are fine, and the data layer is `reads.svelte.ts`. `tsconfig.json` extends `$app/tsconfig`, which `svelte-kit sync`
writes into `node_modules/$app/`.

| path | what it is |
|---|---|
| `/` | Home for every reader (`+page.svelte`, ADR 0236): the wordmark, what needs the reader's attention (maintenance due or failed, trash about to expire, refused events, which link to the Events page's list; `#lib/home/NeedsAttention.svelte`: only points that need something or could not be read, else one line), the tables the newest commits changed that are still there (`recent-tables.svelte.ts`), and the projects the reader can reach, each with its tables counted, once every listing answered (pending while they are out, a failed one with its reason and a retry, "No project yet" with the principal key to copy and "Check again"). It opens no project on its own: one project is reached from Home's list or the switcher |
| `/projects` | the project picker (the gallery: the reachable projects, create gated on `can_create_project`, delete), opened by every reader from the switcher's "All projects"; it has no sidebar row |
| `/projects/[project]` | the project's Overview: who runs it, a bar per namespace that holds tables (`#lib/data/table-places.ts`, at most 12 counts), its latest changes; labels, maintenance, protection and the delete are in its Settings (`#lib/ProjectSettings.svelte`) |
| `/projects/[project]/{warehouses,namespaces,tables}` | the project's own lists (`WarehouseRegistry`, `NamespaceRegistry`, `TableRegistry`), each with one filled button in the page's head that makes one more, and no other write. The route group `(lists)` holds what the three share, so it stays in place from one to the next: the heading with that button (`headActions`, `#lib/list/list-head.svelte.ts`), the title and the tab strip. A route id carries the group (`/projects/[project]/(lists)/tables`), an address does not |
| `/projects/[project]/{members,roles}` | the project's members (`#lib/people/ProjectMembers.svelte`: add, change rung, remove through the members door) and roles (`ProjectRoles.svelte`: a closed role says who is in it, `RoleLine.svelte`, and `?role=<id>` opens one, `roleHref`; `RoleCreateDialog.svelte`; describe and delete inside the open role; `RolePeople.svelte`: who owns a role and who is in it, each since when), each write gated on the batch self-view, which answers nothing about a role: a security admin of the project (`can_read_assignments`) has every control, and whoever the role's own read names as an owner fills it and nothing else |
| `/projects/[project]/locks` | the project's locks (`#lib/locks/ProjectLocks.svelte`). A lock manager (`can_define_lock`) reads where each lies and whom it lets in, with the controls; a member reads names and descriptions alone, and no read is sent that the catalog would refuse; an estate admin sees and appoints the lock managers. What git declares has no control. `PlaceRow.svelte`, `HolderRow.svelte` and `words.ts` say a place and a person for any page |
| `/projects/[project]/{access,activity}` | who can reach the project (`#lib/access/ObjectAccess.svelte`) with, for who administers it, the permits that reach into it (`#lib/permits/ProjectPermits.svelte`), and what happened in it (`#lib/changes/ProjectActivity.svelte`): one list of its writes and, for an estate admin, its governance changes |
| `/projects/[project]/{warehouses/[warehouse],namespaces/[namespace],tables/[table]}` | a catalog object's page under its project (`#lib/pages/WarehousePage.svelte`, `NamespacePage.svelte`, `#lib/data/TableDetail.svelte`). A table's page reads first (tabs `overview`, `preview`, `versions`, `lineage`, `connect`, `access`), and one that is only declared has Overview, Connect and Access. A warehouse and a namespace have those three too. Every write on the object is behind its one Settings menu (`TableSettings`, `NamespaceSettings`, `WarehouseSettings`) |
| `/estate/{warehouses/[warehouse],namespaces/[namespace],tables/[table]}` | the same pages for what lies in the estate's own warehouse, which no project owns; no client guard (the catalog authorizes each read: a reader granted an object there opens it, one it refuses gets "No <kind> <name> that you can see"); only the sidebar's row for the warehouse is an estate admin's |
| `/settings/access` | Users & roles, estate-admin only (`settings/+layout.ts`; `/settings` itself is no page, and its crumb is the Estate group's plain text), two tabs. The first is what one person or account holds, by a grant of their own or through a role (`#lib/access/PersonAccess.svelte` over `fetchHeld`; `?person=<key>`, without it the reader), and one button, confirmed by typing the name, that takes all of their own away through `DELETE /management/v1/access/principals/{principal}` (`offboardPrincipal`). `?tab=explorer` is the explorer (`#lib/access/Explorer.svelte`): three questions (can they, and why; who can; what can they do it to), each kept whole in the address (`question.ts`) and answered from the tuple store in sentences with the path drawn (`answer.api.ts`), above the graph of the grants around one node (`GrantGraph.svelte`, `?from=`, the reader without it), which each node opened adds to by its own first hop (`fetchHop`). The store is never read whole |
| `/admin`, `/admin/events` | the estate's Events, estate-admin only (`admin/+layout.ts`): the events the bus refused, each as a sentence with its reason, when it was refused, "Send again" and "Remove", which asks first (`#lib/admin/RefusedEvents.svelte`), above the live governance changes (`#lib/changes/EstateEvents.svelte`) |
| `/permits` | My permits, opened from the account menu: the permits the reader gave (`#lib/permits/PermitList.svelte`, the standing ones first) and `GivePermit.svelte`, which puts each refusal at the field it is about (`words.ts`'s `notGiven`) and then shows the header to send |
| `/workbench` | one table's rows, versions and lineage in the dock, the table in `?table=` |
| `/auth/{login,callback}` | the sign-in round trip, client pages. The root layout draws them without the shell, since every load passes them before anyone is signed in |

There is no base path (the `sveltekit()` options set no `paths.base`), and SvelteKit soft-navigates every in-app link. Every `href` and
`goto` still goes through `resolve()` from `$app/paths`, which fills a route id's parameters: oxlint's
`svelte/no-navigation-without-resolve` is an error (`frontend/.oxlintrc.json`), and the two `-without-base` rules are off
because they flag `resolve()` itself (`frontend/TOOLING.md`). A path that carries a catalog name or id is written in the
route-id form, `resolve('/projects/[project]/namespaces/[namespace]', { project, namespace: encodeURIComponent(ns) })`
(`#lib/scope.ts` builds every catalog object's and project page's href this way; `#lib/Link.svelte` renders one as an
anchor, the lint's reason stated once there): kit 3 reads any string that
starts with `/` as a route id, and a name interpolated into one is split into segments with one shaped like a route
group dropped, so a namespace named `(staging)` would link to the list page
(`e2e/admin/tables-registry.spec.ts` pins it). A pathname
with a query is written without the leading `/`, ``resolve(`auth/login?redirect=${…}`)``, and `goto` takes kit 3's options
(`replace`, `reset: false`, `refreshAll`) and rejects a URL that names no route. The shell renders the root paths of the
nav config it is handed, so the rule is off under `console/src/lib/shell/**`; its root paths are what `resolve()` gives
in the console.

**Desktop only**: a page is designed, tested and photographed at desktop widths, 1280 px and up. Below its breakpoint
the shell's menu becomes the design system's own sheet, which is all a narrow window gets.

## Develop

| loop | command | what runs |
|---|---|---|
| UI against the cluster | `make dev-k3s` | reuses :8080 when it already serves the issuer, else port-forwards `kube-system/traefik` 8080:80, waits for `/dex` and the catalog's `/api/catalog/management/v1/commit-events` (200 or its 401), runs `vite dev` (:5173) with `/api` proxied there, and stops the forward by PID |
| UI against an edge you name | `make dev` (`SJOBOD_EDGE_URL`, default `http://localhost:8080`) | `vite dev` on :5173 |

`vite.config.ts` serves `/config.json` from `CONSOLE_CONFIG_FILE`, else the committed `frontend/console/dev/config.json`
(issuer `http://localhost:8080/dex`, client `sjobod-console`, the chart's scopes), so a dev server signs in against
whichever issuer that file names. Under `vite dev` SvelteKit sends the `csp` option as a header (kit 3.7.0), so the dev
server widens `connect-src` by exactly the issuer's origin, as `serve.ts` does for the image; the built app's own policy
is untouched. The Vite origin (:5173) is cross-origin to Dex on :8080, which answers CORS for it (the Dex fixture's
`console.allowedOrigins`). The image is `.docker/frontend.dockerfile` (`make console-image` → an OCI tarball named
`web-console:<tag>`, through `dagger call image --name=frontend`): a builder stage builds the app (with `@ui-kit/core`,
fetched from GitHub at the commit `bun.lock` records, compiled from source), the runtime stage holds only `build/` and
`serve.ts`, runs as uid 10001 under tini on :3000, and fits a read-only root filesystem.

## Gates

| command | runs |
|---|---|
| `bun --cwd=frontend run build` | the app's `vite build`, compiling `@ui-kit/core` from source |
| `bun --cwd=frontend run check` | `svelte-check` in the console (three times: the app, `tsconfig.tools.json` for `serve.ts` and the e2e code, and `tsconfig.api.json`, which adds `exactOptionalPropertyTypes` to `src/lib/api`) |
| `bun --cwd=frontend run test` | vitest in the console (its `#lib/api` suites and the shell's breadcrumb included) |
| `bun --cwd=frontend run lint` / `fmt:check` | oxlint / rsvelte-fmt in the console |
| `bun --cwd=frontend run knip` | the whole JS graph at once (`knip.json`) |
| `bun --cwd=frontend run test:e2e` | the console's Playwright suite, which builds the app |
| `make frontend-check` | check, lint, fmt:check, test and knip (`scripts/frontend_check.sh`): every one runs, and it fails if any did |
| `bunx playwright test --config playwright.live.config.ts` in `frontend/console` | the console of an installed lakehouse, with nothing mocked (`e2e/live/`): two people of the development Dex sign in, and one shares a table with the other. `scripts/e2e_stack.sh` runs it at the end of its `lane` sessions |
| CI | `dagger call frontend` (the same script), `web-e2e` (`test:e2e`) and `e2e-stack (lane)` |

Lint is **oxlint** (`svelte/require-each-key: error`, `svelte/no-reactive-reassign: error`,
`svelte/no-navigation-without-resolve: error`, via `@rsvelte/oxlint-plugin`);
format is **oxfmt** with tabs, single quotes, `printWidth: 100`. ESLint and Prettier are not installed.

Run the Svelte autofixer on every `.svelte` file you touched (`svelte:svelte-code-writer`, or the `svelte` MCP when it
connects) until it reports clean.

## Staying on-stack

Animation → **GSAP** via `{@attach}`. Bar charts → `#lib/chart/BarChart.svelte`
(one series, on d3-scale). Graphs →
**Svelte Flow** via `#lib/flow` (`GraphCanvas`, its one mount, which also keeps a node reached with the keyboard in sight).
**dagre** places the access graphs and a table's lineage through `arrange` (`#lib/flow/arrange.ts`). Components → `@ui-kit/core`. Validation → **valibot**. Sign-in → **oidc-client-ts**. A
dependency that duplicates the stack is a no; extend the stack instead.

## References

Read the one that covers the code you are changing, before you change it.

| Working on | Read |
| --- | --- |
| Any page: its name, title, breadcrumb and error texts, a list, the Settings menu, times, what happened (Events, Activity) | `references/pages.md` |
| The page of a table, a namespace or a warehouse: its tabs, versions, lineage, preview, files, drop and restore, maintenance, contract, labels, Connect | `references/object-pages.md` |
| Who has access and why, the person picker, how a person's or a machine's name is shown | `references/access.md` |
| The sidebar, the project switcher, Jump to a table, the warehouse tree and its column, the reachable projects | `references/navigation.md` |
| Sign-in, sign-out, a 401 from the browser, tokens, `/config.json`, scopes, the CSP, `serve.ts`, a route guard | `references/sign-in.md` |
| A read: `query`, `query.live`, a schema, a failure or a read without an answer, a page that does not follow a change | `references/reads.md` |
| A write: `command`, whether its control is shown, the question before it, its dialog, a retry, the bell | `references/writes.md` |
| `/workbench`, the dock, a panel, a popout, the stored layout | `references/workbench.md` |
| A Playwright spec, the mocks, a type check that differs per folder, `derived_inert` | `references/tests.md` |

Outside this skill:

- `sjobod-styling`: how the console uses `@ui-kit/core`.
- `sjobod-services-fleet`: the Gateway routes for `/api/*` and the services behind them.
- `sjobod-architecture`: workspace planes and membership.
- `docs/AUTHZ.md`: what the console's guards are and are not.
