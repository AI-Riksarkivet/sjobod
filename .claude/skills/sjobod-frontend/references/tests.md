# The browser suite, the type checks and `derived_inert`

**The Playwright suite runs the BUILT app** (`frontend/console/playwright.config.ts`) behind `e2e/edge.ts`, a Bun-native
stand-in for the Gateway: one origin that routes each `/api/*` prefix to a seed-driven mock upstream (`e2e/mock-*.ts`,
`e2e/*/mock-*.ts`) and everything else to the shipped `serve.ts`, so its CSP, compression and SPA fallback are what the
specs meet. Vite preview is not used: it crashes under Bun's `node:http` proxy, and the host has no Node. Three origins
of the one build, one per family of specs: **auth-off** (`e2e/*.spec.ts`, `e2e/catalog/`, `e2e/workbench/`, served
`e2e/console-config.off.json`, `{"signIn": false}`), **estate** (`e2e/projects/`, `e2e/settings/`, `e2e/activity/`,
`e2e/home/`) and **admin** (`e2e/admin/`). An auth-on origin serves `e2e/console-config.json`, naming `e2e/mock-oidc.ts`
under `/oidc`, so sign-in runs the app's real PKCE round trip: the mock issuer refuses, at `/auth`, any client but
`sjobod-console`, a `redirect_uri` other than the origin's `/auth/callback` and a request without an S256 challenge, and
at `/token` a verifier that does not match it, and serves an `end_session_endpoint` (omitted for a context carrying the
`mock_oidc_no_end_session` cookie, `withoutEndSession()` in `e2e/admin/session.ts`). Its session is the identity cookie,
and like an issuer that keeps one, it answers `prompt=login` with its login page even while it holds it. There is no
test-only bypass in the app. Ports are declared in `e2e/ports.ts` and `e2e/admin/ports.ts`. A spec takes a warehouse's
record from `e2e/warehouse.ts`, typed by the catalog's contract, so that a field the catalog adds is added in one place.
A read the browser makes can also be stubbed per spec with `page.route`, except in a spec that opens a popout: with a
route on the context, Playwright holds the stylesheet requests of a window opened as `about:blank`, and the window
renders unstyled for a reason the app does not have (Playwright 1.66). On a host that runs the cluster, a failure with
`net::ERR_NETWORK_CHANGED` in its trace (`--trace retain-on-failure`) is a pod that started or ended, and leaves a blank
page or a read that failed: `sjobod-rustfs-bucket-events` starts one every five minutes, on the minute.

**TypeScript.** `strict` and `noUncheckedIndexedAccess` are on in the app (`frontend/console/tsconfig.json`);
`exactOptionalPropertyTypes` stays off for an upstream reason in Svelte code (Bits UI "union too complex"), and is on for
the API client (`tsconfig.api.json`). The app's `tsconfig.json` extends `$app/tsconfig` and covers `src`; the console's `check` runs
`svelte-check` a second time with `tsconfig.tools.json`, which type-checks the code that runs under Bun and Playwright
rather than in the browser (`serve.ts`, `playwright.config.ts`, `e2e/**`, with `types: ["bun"]`). Validation is
**valibot**.

**`derived_inert`.** Svelte warns `Reading a derived belonging to a now-destroyed effect` when a closing (inert) subtree's
derived is read. bits-ui 2.18.1, the pinned version, raises it from its dismissible and escape layers, and
`patches/bits-ui@2.18.1.patch` stops it (`frontend/TOOLING.md` § The bits-ui patch). To locate such a warning in a browser, use CDP (`Runtime.consoleAPICalled`'s
`stackTrace`), not `page.on('console')`, which Vite's client re-wraps.
