# Sign-in, tokens and the CSP

`#lib/auth.svelte.ts`, on `oidc-client-ts`: OpenID Connect authorization code with PKCE, as a PUBLIC client
(`console.oidc.clientId`, `sjobod-console` by default, which holds no secret). The dev Dex declares it as the lakehouse's
own, under its own `console` value (`deploy/fixtures/dex/chart/values.yaml`), with redirects to
`http://localhost:8080/auth/callback` and `http://localhost:5173/auth/callback`, apart from the `clients` seam so no
client's values can drop it; a platform's issuer registers the same public client. The dev Dex enforces PKCE
for every authorization code (`oauth2.pkce.enforce: true`, `codeChallengeMethodsSupported: [S256]`,
`deploy/fixtures/dex/chart/templates/dex.yaml`), and its own `sjobod-web` client is confidential with no redirect, signed in
as by the live lanes' password grant, so no browser signs in through it. Tokens live **in memory only** (`InMemoryWebStorage` user store); only the
transient PKCE state rides `sessionStorage` for one redirect. A reload therefore starts signed out and goes back to the
issuer, and one that keeps a session (the dev Dex does) answers at once. The root `+layout.ts` sends a signed-out visit to the
issuer and returns to the requested path; the `/auth/*` pages are the round trip.

**The session is renewed without leaving the page**. The console's scopes carry `offline_access`
(`console.oidc.scopes`), so the issuer grants a refresh token, kept in memory like the others. `renew()`
(`auth.svelte.ts`) exchanges it (`signinSilent`, the refresh-token grant, never an iframe: the console forbids framing
itself) a minute before the access token expires and when a door answers 401: `#lib/api/client.ts`'s `send`, the one way
a request leaves the browser, asks for one renewal and sends the request again, a write included, since a 401 means the
door did nothing. Callers during an exchange share it, so a burst of 401s spends one refresh token. A GET or a HEAD the
network dropped is asked again once, `/config.json` too (`askAgainIfDropped`): Chromium drops every connection it is
opening when an interface of the machine gains or loses an address (a VPN, a container). A session that cannot be
renewed (no refresh token, or the issuer refuses it) has ENDED once a door refused its token or it expired:
`auth.ended`, and the root layout shows a notice with "Sign in again", floating above every layer and announced once; an
open modal also gets a copy first in its own flow (`#lib/session/into-open-modal.ts`), since its focus scope keeps the
keyboard from the page. Nothing redirects on a timer, so what a person typed is never thrown away. The mock issuer takes
its behaviour per spec by cookie (`issuerBehaviour` in `e2e/admin/session.ts`: the token's lifetime, an authorize error,
the renewed token, a refused refresh).

**Signing out is an act, not a page.** The account menu's Sign out calls the `onsignout` the root layout hands the shell
(forget the activity log, then `logout()`). There is no `/auth/logout` route, so no link a person is sent to signs them
out. `logout()` calls `signoutRedirect()` while the user is still held, so the end-session request carries
`id_token_hint`; `signoutRedirect` removes the user itself before it navigates. Without an `end_session_endpoint` it
removes the user and goes to `/auth/login?prompt=login`, so an issuer that keeps a session authenticates whoever signs
in next instead of reusing it. Dex v2.46.1 keeps sessions, reads `prompt` (`server/authflow/login.go`) and advertises
its end-session endpoint (`server/discovery/discovery.go`) only with its sessions flag on, `DEX_SESSIONS_ENABLED`, which
the dev fixture sets, so the dev Dex ends its session at sign-out.

**The issuer, client and scopes come from `/config.json`** (`{issuer, clientId, scopes}`, validated with valibot),
which the product chart renders from its values (`sjobod-console-config`: `auth.oidc.issuer`, `console.oidc.clientId`,
`console.oidc.scopes`), so the built app carries no environment. `issuer` may be absolute or a
same-origin path. Sign-in is OFF only where the config says so, `{"signIn": false}` (no bearer is sent; the auth-off
Playwright project serves `e2e/console-config.off.json`). A missing, malformed or unreachable `/config.json` fails
closed: `auth.svelte.ts` sets `configError`, and the root `+layout.ts` answers 503 saying why, with no `/api` call.

**The scopes are load-bearing.** The lakehouse's governed doors refuse a token whose `aud` does not name the
lakehouse, which Dex grants through `audience:server:client_id:<audience>`, and, where `auth.oidc.connectors` names a
Dex's connectors (the dev estate's), one without `federated:id` (`lakehouse.governed.idp_identity`: "a client asks for
the federated:id scope"). The chart adds the audience scope to `console.oidc.scopes` itself (`auth.oidc.audienceScope`,
or built from `auth.oidc.audience`), and `federated:id` only under that connector map, so no value can drop them; with `auth.enabled=false` it renders `{"signIn": false}`.

**The CSP travels with the app.** The `csp` option of `sveltekit()` in `vite.config.ts` declares it (mode `hash`: `default-src 'self'`,
`script-src 'self'` plus the bootstrap hash, `connect-src 'self'`, `style-src 'self' 'unsafe-inline'` for Svelte's and
Bits UI's inline styles, and `blob:` in `img-src` and `media-src` for the files the page fetched itself). `serve.ts` lifts that policy out of the built `index.html`, removes the meta tag, and sends it
as a HEADER, adding the configured issuer's origin to `connect-src` and `frame-ancestors 'none'`, plus
`X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Strict-Transport-Security` for its own host (read only over https)
and `Cross-Origin-Opener-Policy: same-origin` (the workbench's popouts are same-origin and keep their opener). Each file goes out as the
`.br` or `.gz` the build wrote beside it (adapter-static's `precompress`) where `Accept-Encoding` takes one, with `Vary`;
`index.html` is compressed at start, after the meta tag is lifted out, so its on-disk copies are never sent. The meta tag must go: a meta policy and a header
policy both apply, so a meta `connect-src 'self'` would block a cross-origin issuer whatever the header said. A library
that compiles code at runtime is blocked by `script-src`: `patches/apache-arrow@21.2.0.patch` replaces apache-arrow's
`new Function` null check with a closure that keeps upstream's semantics (held to upstream's compiled function by
`console/src/lib/arrow-null-values.test.ts`; the one divergence is in `frontend/TOOLING.md`), without which the
insert-rows and create-with-rows forms break.

**A client guard is disclosure, not authorization.** `admin/+layout.ts` and `settings/+layout.ts` refuse a non-admin
in the browser, and a person can bypass them. What authorizes is the catalog's own check on every request
(FGA, estate-admin on the root); the guards keep the UI from offering what will be refused.
