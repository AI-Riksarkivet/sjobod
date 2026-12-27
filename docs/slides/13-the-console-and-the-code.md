---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 13 of 13" -->

# The console and the code

## Three planes, one library, one build, and gates that keep them that way

<!--
For somebody about to change something in the repository. It assumes that you have written a web service and used git and CI. OAuth and the
build tools are explained as they come.

Captured on 2026-12-27. The console was the built one, in a real browser, against the catalog on real Postgres 19 and a real OpenFGA; the
sign-in service was the mock issuer the console's own browser tests use, and the object store and the bus were the test suite's stand-ins.
Milliseconds show order and overlap, not speed. Test counts come from pytest --collect-only. The two breakages were made in a copy of the
repository. Nothing was built with Dagger or deployed for this deck: the release on the last slides is quoted from the git log.

Code is the repository's, shortened where … stands.

Sources: `docs/contributions/CONTRIBUTING.md`, `README.md`
-->

---

# Three planes that share one document

![w:1100](assets/13-planes.svg)

**No language imports another.** Python, TypeScript and Go each have a lock file and a toolchain of their own, and what they agree on is a file that one of them writes and the others compile. The price is generated code in git: 38,000 lines that nobody reads.

<p class="src">lines counted with git ls-files | wc -l, without tests and generated files · console: .ts and .svelte in src · 2026-12-27</p>

<!--
A plane is a part of the repository in one language, with its own package manager: uv, bun, Go modules.

packages/ holds libraries and no program. services/ holds the programs. A new Python member is found by a glob, packages/* and services/*, and needs a
pyproject.toml. The console is the only JavaScript member, named in frontend/package.json.

The 38,000 lines are catalog.ts and doors.gen.go together.

Turned down: a package for each concern of the frontend. Each had one consumer, a manifest that drifted, and a build every gate waited for.

Not drawn: the chart, the scripts, and .dagger/, which is a Go module of its own for the build.

Sources: `pyproject.toml`, `frontend/package.json`, `scripts/gen_openapi.py`, `operator/internal/catalog/doors/generate.go`, `docs/adr/0201-the-console-holds-its-api-client-and-graph-views.md`
-->

---

# Signing in, request by request

![w:1000](assets/13-sign-in.svg)

**The browser proves that the code is its own.** It sends the hash of a secret first and the secret later, so a code read from a log is worth nothing. This is PKCE, in place of a client password, which a browser cannot keep.

<p class="src">captured in Chromium from the built console · frontend/console/src/lib/auth.svelte.ts</p>

<!--
OpenID Connect is the protocol. The issuer is the sign-in service, Dex in development. code_challenge is the SHA-256 of code_verifier.

The console asks for config.json and the discovery document again after the redirect, because the page really loads twice. About 105 files of the
app come with each load, from the browser's cache the second time where it kept them.

The scope asked for was openid profile email offline_access federated:id. The chart adds the audience of the lakehouse, without which every door
answers 401.

Turned down: a server behind the console that signs people in and keeps a cookie. It is one more thing to run, to scale and to break into, and it
would hold everybody's tokens.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `chart/templates/console.yaml`, `frontend/console/e2e/mock-oidc.ts`
-->

---

# What the browser holds, and where

<div class="cols">
<div>

<pre><code>manager = new UserManager({
  authority,
  client_id: config.clientId,
  redirect_uri: `${location.origin}/auth/callback`, …
  response_type: 'code',
  scope: config.scopes.join(' '),
  userStore: new WebStorageStateStore(
    { store: new InMemoryWebStorage() }),<i>1</i>
  stateStore: new WebStorageStateStore(
    { store: window.sessionStorage }),<i>2</i>
  loadUserInfo: false,
  automaticSilentRenew: false,<i>3</i>
  monitorSession: false,
});</code></pre>

<ol class="marks">
<li>Both tokens live in a variable. A reload forgets them.</li>
<li>Only the pending sign-in survives the trip to the issuer.</li>
<li>The library would renew on a timer. Ours renews when it is needed, and shares one exchange.</li>
</ol>

</div>
<div>

<p class="filename">sessionStorage while the browser is at the issuer</p>

```json
{"id": "7024636d…",
 "data": {"returnTo": "/projects"}, …
 "code_verifier": "4f0c99d6…", …
 "client_id": "sjobod-console", …}
```

<p class="filename">sessionStorage and localStorage after signing in</p>

```text
[]   []
```

**A script that got into the page would find no token in storage.** One that runs can still call the doors as you, which is why the next slide lets no foreign script run.

The cost is a trip to the issuer after every reload. With a session there it takes a blink; without one, you sign in again.

</div>
</div>

<p class="src">frontend/console/src/lib/auth.svelte.ts · initAuth</p>

<!--
Turned down: localStorage, where a token outlives the tab and every script of the origin can read it, and a cookie, which needs a server and a defence
against forged requests.

Other parts of the console do write to storage later: the bell keeps a log of your own writes in sessionStorage, at most 100 and none older than
24 hours, and localStorage keeps the workbench's layout, the open side pane and the access page's history. None holds a token.

The entry's id is the state of that sign-in. It was captured in another run than the sequence before, so the two differ.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `frontend/console/src/lib/activity.svelte.ts`
-->

---

# One build for every installation

<div class="cols">
<div>

<p class="filename">GET /config.json, as the chart renders it</p>

```json
{"clientId": "sjobod-console",
 "issuer": "https://login.internal",
 "scopes": ["openid", "profile", "email", "groups",
   "offline_access",
   "audience:server:client_id:sjobod-lakehouse"]}
```

<p class="filename">Content-Security-Policy, as served</p>

<pre><code>default-src 'self'; …
connect-src 'self' https://login.internal;<i>1</i> …
object-src 'none';
script-src 'self' 'sha256-2KQgGbs2YANEsi44…';<i>2</i>
style-src 'self' 'unsafe-inline';<i>3</i>
base-uri 'self'; form-action 'self';
frame-ancestors 'none'</code></pre>

</div>
<div>

<ol class="marks">
<li>The page may talk to its own origin and to the issuer that <code>config.json</code> names.</li>
<li>Our files, and one inline script by its hash. No <code>unsafe-eval</code>.</li>
<li>The weak spot: components set styles inline, so injected CSS gets through.</li>
</ol>

<p class="filename">what Chromium answered to three attempts</p>

```text
an inline script put into the page:
  Executing inline script violates the following
  Content Security Policy directive 'script-src … The
  action has been blocked.

fetch('https://example.com/'):
  TypeError: Failed to fetch

new Function('return 1'), in a timer:
  EvalError: … 'unsafe-eval' is not an allowed source
```

</div>
</div>

**The image knows no address.** The server reads the issuer at start and puts it into the policy, so the same image runs everywhere. Baking it in at build time means one image for each installation, and none could be promoted from test to production.

<p class="src">frontend/console/serve.ts · chart/templates/console.yaml</p>

<!--
A Content-Security-Policy tells the browser which sources a page may load from and talk to. It is the second wall: Svelte escapes text, and the
policy holds where that fails.

The header was captured from serve.ts with the built console and a config.json that names the issuer on the left. Four directives are cut:
worker-src, font-src, img-src and media-src, which allow blob: or data: beside the page's own files.

If you try new Function in the developer tools, it runs: the browser lets its own tools past this rule. In the page's own code it is refused.

SvelteKit writes the policy into a meta tag at build time. serve.ts takes it out and sends it as a header, because a meta tag cannot carry
frame-ancestors, and a browser that is given both enforces both.

A library that builds code while it runs breaks under this. apache-arrow did, and frontend/patches carries the fix.

Sources: `frontend/console/serve.ts`, `chart/templates/console.yaml`, `frontend/patches/apache-arrow@21.2.0.patch`
-->

---

# A session, and how it ends

![w:1080](assets/13-session.svg)

<div class="cols">
<div>

```ts
doorRefused ||= refused;
renewing ??= (async () => { … })().then((renewed) => {
  const useless = doorRefused
    || (auth.session !== null && expired(auth.session));
  …
  else if (auth.session !== null && useless) auth.ended = true;
```

</div>
<div>

`??=` starts a renewal only when none is running, so requests that fail together share one exchange. Many issuers accept a refresh token once, so a second exchange beside the first could end the session.

</div>
</div>

**When a session cannot be renewed, the page stays where it is.** It says that the session ended and offers to sign in again. A redirect would throw away the form somebody was filling in.

<p class="src">frontend/console/src/lib/auth.svelte.ts · renew</p>

<!--
A failed early renewal ends nothing while the token is still good: "useless" is true only when a door refused the token or it has expired.

Not drawn: a sign-in that the issuer refuses comes back to the callback page with the reason.

Turned down: renewing in a hidden iframe, the usual way without a refresh token. Our own policy forbids to frame the page, and browsers block the
cookies it needs.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# One function sends every request

<div class="cols wide-left">
<div>

<pre><code>const mayCarry = sameOrigin(input) && …;<i>1</i>
const bearer = mayCarry
  ? (sending.bearer ?? currentBearer()) : undefined;
const answer = await attempt(bearer);
if (answer.status !== 401 || !bearer) return answer;
const held = currentBearer();
if (held && held !== bearer) return attempt(held);<i>2</i>
if (bearer === refusedAfterRenewal
    || !(await renewBearer())) return answer;<i>3</i>
const renewed = currentBearer();
const again = await attempt(renewed);
if (again.status === 401) refusedAfterRenewal = renewed;
return again;</code></pre>

<ol class="marks">
<li>A token never goes to another origin.</li>
<li>Another request renewed while this request was out.</li>
<li>A fresh token that was refused is not worth another renewal: the refusal is then not about its age.</li>
</ol>

</div>
<div>

<p class="filename">captured: the token had expired</p>

```text
ms
347  GET  /management/v1/me        401
349  POST /oidc/token              200
       grant_type=refresh_token
349  GET  /management/v1/me        200
442  the page's own 9 requests
       start, the last at 524
```

<table class="plain tight">
<tr><td>a JSON read</td><td>gives up after 8 s</td></tr>
<tr><td>a JSON write</td><td>is never given up on</td></tr>
<tr><td>a read whose connection dropped</td><td>asked once more</td></tr>
<tr><td>a write whose connection dropped</td><td>never sent again: it may have landed</td></tr>
</table>

</div>
</div>

**The person sees none of this.** A page asks for data, and an expired token is replaced underneath.

<p class="src">frontend/console/src/lib/api/client.ts · send</p>

<!--
Every request to /api goes through it. config.json and the calls to the issuer do not.

The times are when each request started. A write of Arrow rows waits 120 s.

The excerpt joins two halves of send. Its first half builds the attempt and is left out, and so are its comments.

Resending after a 401 is safe for a write too: a 401 is decided before the door does anything.

A write with no answer is shown as "not confirmed", which is what is known.

Sources: `frontend/console/src/lib/api/client.ts`
-->

---

# Reads that are shared, writes that refresh them

<div class="cols">
<div>

<pre><code>export const createProject = command(
  ({ id }) => `Create project ${id}`,<i>1</i>
  v.object({ id: v.string(), … }),
  async ({ id }): … => {
    const result = await catalogJSON(
      '/management/v1/projects',
      { method: 'POST', body: JSON.stringify({ id }) });
    fetchVisibleProjects.refreshIfRead();<i>2</i>
    return result;
  });</code></pre>

</div>
<div>

<pre><code>#start(): Promise&lt;T> {
  const generation = ++this.#generation;
  const latest = () =>
    generation === this.#generation;
  this.loading = true;
  const promise = this.#run().then((value) => {
    if (latest())<i>3</i>
      this.#settle(!gotNoAnswer(value), value);
    return value;
  }, …);</code></pre>

</div>
</div>

<ol class="marks">
<li>The sentence the bell shows, with how it went.</li>
<li>Every holder of this list sees the new one: the same call with the same arguments is the same object.</li>
<li>An answer that a newer request has overtaken is dropped. Without it a slow network would show the list from before your write.</li>
</ol>

![w:900](assets/13-late-answer.svg)

<p class="src">frontend/console/src/lib/reads.svelte.ts · Query, command · drawn from the code, not measured</p>

<!--
A read that settled less than a second ago is reused; otherwise a call reads again and shows the old value meanwhile.

Once a read has been answered, a later failure does not wipe the page. A line says that what you see may be out of date, and offers to read again.

Turned down: a general query library. We needed these three rules and a log of writes, in under 350 lines that fit Svelte's own reactivity.

Sources: `frontend/console/src/lib/reads.svelte.ts`, `frontend/console/src/lib/remote/warehouses.api.ts`
-->

---

# Rename a field in Python, and TypeScript stops compiling

<div class="cols">
<div>

<p class="filename">1 · the change, in a copy of the repository</p>

```diff
 class ProjectResponse(BaseModel):
-    admins_unanswered: bool = False
+    admins_unknown: bool = False
```

<p class="filename">2 · make openapi</p>

```diff
 wrote docs/catalog-openapi.json (190 paths)
@@ -11667,9 +11667,9 @@
-          "admins_unanswered": {
+          "admins_unknown": {
```

```diff
 console/src/lib/api/generated/catalog.ts
@@ -10097,10 +10097,10 @@
-            admins_unanswered?: boolean;
+            admins_unknown?: boolean;
```

</div>
<div>

<p class="filename">3 · the console's own check of what arrives</p>

```ts
const ProjectSchema =
  mirrors<Wire['ProjectResponse']>()(
    v.object({
      project: v.string(), …
      admins_unanswered: v.optional(v.boolean()),
```

<p class="filename">4 · svelte-check</p>

```text
…/src/lib/catalog.ts:8:40
Error: Property 'admins_unanswered' does not
exist on type '{ admins: string[] | null; …
…/src/lib/remote/warehouses.api.ts:24:2
Error: … Property '"admins_unanswered is not a field
of the model"' is missing in type …
svelte-check found 2 errors and 0 warnings in 2 files
```

</div>
</div>

**The type error is a sentence, because the type is built to say it.** `mirrors` compares our schema with the generated model, and names each difference as a property that is missing.

<p class="src">frontend/console/src/lib/api/mirrors.ts · captured by making this change in a copy</p>

<!--
Two things are checked, at two times. The generated type is compared while compiling. The valibot schema runs in the browser on each answer, and an
answer of another shape becomes a visible 502 "contract drift" in place of an undefined somewhere in a page.

If somebody forgets make openapi, the gate `dagger call openapi` generates both files again and fails on the difference.

Turned down: a generated client with a method for each door. The console uses a part of them, and its reads carry rules that no generator knows.

Sources: `scripts/gen_openapi.py`, `frontend/console/src/lib/api/mirrors.ts`, `services/catalog/src/catalog/schemas.py`, `.dagger/openapi.go`
-->

---

# Generated files, and the gate of each

<table class="plain tight">
<tr><td><strong>written from</strong></td><td><strong>into</strong></td><td><strong>by</strong></td><td><strong>refused when stale by</strong></td></tr>
<tr><td>the catalog's FastAPI app</td><td><code>docs/catalog-openapi.json</code></td><td><code>gen_openapi.py</code></td><td><code>dagger call openapi</code></td></tr>
<tr><td>that document</td><td><code>…/generated/catalog.ts</code></td><td>openapi-typescript</td><td><code>dagger call openapi</code></td></tr>
<tr><td>that document</td><td><code>doors.gen.go</code></td><td>oapi-codegen</td><td><code>make operator-check</code></td></tr>
<tr><td>the operator's Go types</td><td>its resource definitions and its Role</td><td>controller-gen</td><td><code>make operator-check</code></td></tr>
<tr><td><code>model.fga</code></td><td><code>model.json</code>, which OpenFGA loads</td><td><code>fga</code></td><td><code>make fga-test</code></td></tr>
<tr><td>the audit trail's models</td><td><code>docs/audit-records.schema.json</code></td><td><code>gen_audit_schema.py</code></td><td><code>dagger call openapi</code></td></tr>
<tr><td>OpenLineage's schemas</td><td><code>openlineage_models.py</code></td><td><code>make openlineage-models</code></td><td><code>make openlineage-models-check</code></td></tr>
<tr><td>comments in <code>values.yaml</code></td><td><code>chart/README.md</code>, <code>values.schema.json</code></td><td><code>chart_docs.sh</code></td><td><code>make chart-docs-check</code></td></tr>
</table>

```text
WithExec([]string{"cp", "docs/catalog-openapi.json", "/tmp/catalog.orig.json"}).
WithExec([]string{"uv", "run", "--no-sync", "scripts/gen_openapi.py"}).
WithExec([]string{"diff", "-u", "/tmp/catalog.orig.json", "docs/catalog-openapi.json"}).
```

**Each gate does the same: it makes the file again and compares it with the one in git.** The files are in git so that a review shows what a change does to the contract, and so that a Go or TypeScript build needs no Python.

<p class="src">Makefile · .dagger/openapi.go, Openapi</p>

<!--
The Go excerpt is three calls of one chain.

The operator lists the operation ids it uses in oapi-codegen.yaml, 35 of the catalog's. A door that is renamed breaks its build in the commit that
renames it.

Turned down: generating at build time and committing nothing. The contract could then change without anybody seeing it in a diff.

Sources: `Makefile`, `.dagger/openapi.go`, `operator/internal/catalog/doors/oapi-codegen.yaml`, `scripts/chart_docs.sh`
-->

---

# One factory builds a service

<div class="cols wide-left">
<div>

<div class="dense">

<pre><code>app = build_service_app(
    title="Lance Namespace REST Catalog",
    lifespan=lifespan, routers=[api_router], …
    ready_check=signing_ready_check(…), …<i>1</i>
    max_body_bytes=_settings.json_body_cap,
    bulk_bodies=BulkBodies(
        max_bytes=_settings.max_body_bytes,
        matches=is_bulk_write),<i>2</i>
    request_deadline_seconds=_settings.request_deadline_seconds,
    inner_middleware=[
        Middleware(RefusalGate, refuser=maintenance_refusal),
        Middleware(RefusalGate, refuser=unsigned_refusal),
        Middleware(EscapedSlashRefusal)],
    outer_middleware=[Middleware(
        WriteConcurrencyLimitMiddleware, …)],<i>3</i>
    undeadlined_middleware=[Middleware(RowDoors)],
    entry_middleware=[Middleware(PathReadingMiddleware)],
)
judge_before_the_body(app, gate=authenticate, judge=judge)<i>4</i></code></pre>

</div>

</div>
<div>

<ol class="marks">
<li>What <code>/readyz</code> says. Not ready takes the pod out of the Service.</li>
<li>8 MiB for JSON, 256 MiB for a door that takes rows.</li>
<li>A service names its own layers by the place they need, never by a number.</li>
<li>FastAPI reads a body before it runs a dependency. This judges the token first.</li>
</ol>

The factory adds the rest itself: logging, the audit trail, a trace for each request, error bodies, probes, `no-store` on each answer, the deadline and the outage answers.

</div>
</div>

**What every service must do is in one place.** The body limit and the deadline have no default: a service that leaves one out does not start. The API's own documentation and the audit trail are switches.

<p class="src">services/catalog/src/catalog/main.py · packages/lakehouse/src/lakehouse/service_app/factory.py</p>

<!--
Maintenance's worker is built with the same factory: its HTTP side is its probes and its lifespan starts the loops.

Middleware is code around a request. Each layer may answer in place of what is inside it.

Turned down: a base image or a template that each service copies. A copied order of layers is right on the day it is copied. We also looked at offering the
factory to clients, and decided that a client reaches Sjöbod through its doors, never by importing it.

Sources: `services/catalog/src/catalog/main.py`, `packages/lakehouse/src/lakehouse/service_app/factory.py`, `packages/lakehouse/src/lakehouse/governed/admission.py`
-->

---

# The order of the layers decides the answer

<table class="plain tight">
<tr><td><strong>from the outside in</strong></td><td><strong>answers</strong></td><td><strong>why it is there and not deeper</strong></td></tr>
<tr><td><code>PathReadingMiddleware</code>, the trace</td><td>nothing</td><td>all layers judge the same path, and every refusal has a trace id</td></tr>
<tr><td><code>PanicCatcherMiddleware</code></td><td>500</td><td>a crash in Lance's native code passes ordinary handlers</td></tr>
<tr><td><code>StoreOutageMiddleware</code></td><td>503, or 507 when full</td><td>one answer for a store that is away, whichever door met it</td></tr>
<tr><td><code>RowDoors</code></td><td>what the rows pods answer</td><td>outside the deadline: those pods keep one of their own</td></tr>
<tr><td><code>RequestDeadlineMiddleware</code></td><td>503, or 500 after a commit</td><td>the door runs on to its end, and still holds its seat below</td></tr>
<tr><td><code>WriteConcurrencyLimitMiddleware</code></td><td>429</td><td>8 writes of rows at once, and a limit on their bytes together</td></tr>
<tr><td><code>BodySizeLimitMiddleware</code></td><td>413</td><td>the declared length is enough to refuse</td></tr>
<tr><td><code>EscapedSlashRefusal</code>, gates</td><td>400, 503</td><td>decided before the body is read</td></tr>
<tr><td>the token, then the door</td><td>401, 403, …</td><td></td></tr>
</table>

<div class="dense">

```text
no token, 300 MB declared   HTTP/1.1 413 Content Too Large
no token, small body        HTTP/1.1 401 Unauthorized
/projects/a%2Fb             HTTP/1.1 400 Bad Request
```

</div>

**The first line is the order at work.** The size is refused before anybody asks who is calling.

<p class="src">the stack read from the running app, two gates and FastAPI's own layers folded · three captured answers</p>

<!--
The limit on writes counts from the first read of a body. Counted on arrival, a slow upload by somebody without a token would keep out people who have one.

After the deadline has answered 503, a commit that the door would begin on the catalog's database is refused. A Lance commit is not: it may still land, and
once it has begun the answer is a 500 that says the outcome is not known.

The gates look at the request's head and at the catalog's state: a read-only window, or no key to sign with. BodySizeLimitMiddleware also answers 400
to a request that gives its body two lengths.

With rows pods, as the chart installs them, RowDoors passes the doors that move rows on, and the limits beneath are those pods' own. The capture ran
without them.

The numbers are the chart's: 8 writes, 300 s, 268,435,456 bytes.

Sources: `packages/lakehouse/src/lakehouse/service_app/factory.py`, `packages/lakehouse/src/lakehouse/service_app/deadline.py`, `services/catalog/src/catalog/api/load_shed.py`
-->

---

# Who may import whom is a test

<div class="cols">
<div>

<p class="filename">.importlinter</p>

```ini
[importlinter:contract:the-library-imports-no-service]
name = ADR 0224: the lakehouse library imports no service
type = forbidden
source_modules =
    lakehouse
forbidden_modules =
    catalog
    maintenance
```

<p class="filename">services/catalog, from the top down</p>

```text
main | schema | migrations
api
services
schemas
core
```

An import may go down and never up.

</div>
<div>

<p class="filename">one import added to lakehouse/naming.py, in a copy</p>

<div class="dense">

```text
Analyzed 522 files, 5028 dependencies.
Contracts: 12 kept, 2 broken.

lakehouse is not allowed to import catalog:
-   lakehouse.naming
      -> catalog.services.warehouses (l.4)

lakehouse.governed is not allowed to import
lakehouse.storage:
-   lakehouse.governed.door_caller
      -> lakehouse.naming (l.19)
    lakehouse.naming
      -> catalog.services.warehouses (l.4)
    catalog.services.warehouses
      -> lakehouse.storage.client (l.46)
```

</div>

The second one is a chain that no reviewer would see: the code that decides who may do what would have come to depend on the code that talks to the store.

</div>
</div>

**19 contracts hold the shape: 14 for the library, 4 in the catalog, 1 in maintenance.** One of them says that nothing here imports Ray, lance-ray or lancedb, so no engine can become part of the platform by accident.

<p class="src">.importlinter, services/catalog, services/maintenance · import-linter 2.15 · make lint-imports</p>

<!--
The line breaks in the output are mine. The contract about Ray is one of the 14.

Exceptions are written down: a contract can name a single import it lets through, and the list is in the file for all to see. The records contract lets through 41.

The library's own rule is that code which one service alone uses lives in that service.

Turned down: a package for each part of the library. Ten manifests would say the same thing that fourteen contracts say, and each move of a file would be a release.

Sources: `.importlinter`, `packages/lakehouse/src/lakehouse/naming.py`, `docs/adr/0224-the-library-holds-what-two-services-share.md`
-->

---

# What is tested, and where

<div class="cols wide-left">
<div>

![w:660](assets/13-tests.svg)

A bug begins as a failing test, and each commit states its balance: `tests: +18 -8`.

</div>
<div>

<table class="plain tight">
<tr><td><strong>needed for</strong></td><td><strong>stand-in</strong></td></tr>
<tr><td>Lance, Postgres 19, OpenFGA</td><td>none, the real ones</td></tr>
<tr><td>S3</td><td>moto, over HTTP</td></tr>
<tr><td>NATS</td><td>a fake bus</td></tr>
<tr><td>sign-in</td><td>a mock issuer that signs</td></tr>
</table>

**It is no pyramid.** The tests we keep start the real app and send it a request. A unit test earns its place only for a function with branches of its own.

</div>
</div>

**The stand-ins are where this can mislead you.** moto records a session policy and does not enforce it, so what the store refuses is proven in lanes of their own, against a real RustFS.

<p class="src">pytest --collect-only, 2026-12-27: 5,479 in Python · console: test( counted in e2e · Go: func Test counted</p>

<!--
5,479 is the number collected here; one file of chart tests could not be collected on the capture's machine, because its vendored charts were missing.
The offline suite is smaller: commit 089581d reports 4,893 passed.

The catalog's own folder holds tests that go through its doors too, so the bars do not divide unit from integration.

Turned down: a mock of the store in each test. It answers what its author believed, and the author's belief was the bug.

Sources: `conftest.py`, `tests/integration/conftest.py`, `.claude/skills/sjobod-testing/SKILL.md`
-->

---

# What runs before a change counts

<table class="plain tight">
<tr><td><strong>where</strong></td><td><strong>what</strong></td><td><strong>catches</strong></td></tr>
<tr><td><code>make check</code>, local</td><td>format, lint, imports, types, the authorization model, stale generated files</td><td>most mistakes, before a commit</td></tr>
<tr><td><code>ms-test</code></td><td>the offline suite</td><td>behaviour</td></tr>
<tr><td><code>ms-gates</code>, 13 jobs</td><td>types, OpenAPI, docs, chart, alerts, installs from empty by Helm and by Argo CD</td><td>a chart that only upgrades</td></tr>
<tr><td><code>web-gate</code>, <code>web-e2e</code></td><td>the console's checks, and Chromium against the built app</td><td>a page the policy breaks</td></tr>
<tr><td><code>e2e-stack-sessions</code></td><td>the whole system on a kind cluster, the resilience drills among it</td><td>what a stand-in hid</td></tr>
<tr><td><code>e2e-lakehouse-lanes</code></td><td>a real RustFS, the operator, an upgrade from the version before</td><td>a schema that breaks old pods</td></tr>
<tr><td>three <code>supply-chain</code> jobs</td><td>known holes in dependencies, unsafe settings in dockerfiles and chart, secrets in the history</td><td>an advisory of any severity</td></tr>
</table>

<p class="filename">scripts/lakehouse_names_no_client.py</p>

<div class="dense">

```text
chart/values.yaml:944: 'services/viewer'
1 place(s) where a lakehouse file names a client; the lakehouse names no client (CLAUDE.md)
```

</div>

**A rule that matters is a program.** That one keeps the names of applications out of the platform. Others refuse a comment that tells history, and a reference to a product we compare ourselves with.

<p class="src">.github/workflows/ci.yml · Makefile, check · the script's output was captured in a copy with one comment added</p>

<!--
The gates each run one `dagger call`, and so do the lakehouse lanes, two of them through `make`. The same command runs on your machine. The browser
suite runs with bun, and the whole system on kind.

Not in the table: the comment gate, a check of the authorization model, a restore from backup, and a nightly scan of the built images.

An advisory that cannot be fixed yet goes into osv-scanner.toml with a reason.

The end-to-end lane takes about 10 minutes to bring the cluster up. Development happens on main, without pull requests, so CI judges a commit that is
already there. The local checks are therefore the ones that protect others.

Sources: `.github/workflows/ci.yml`, `Makefile`, `scripts/lakehouse_names_no_client.py`, `osv-scanner.toml`
-->

---

# How an image is built

<div class="cols wide-left">
<div>

<div class="dense">

<pre><code>FROM ghcr.io/astral-sh/uv:python3.15-trixie-slim@sha256:3ee10471…<i>1</i>
RUN … uv sync --frozen --no-dev --no-install-workspace …<i>2</i>
COPY packages packages
COPY services services
RUN uv sync --locked --no-dev --no-editable --no-cache \
        --package catalog --package maintenance<i>3</i>

FROM python:3.15-slim-trixie@sha256:63bb298d… AS final
RUN … useradd -r -u 10001 --no-create-home …
COPY --from=builder --link /opt/venv /opt/venv …
RUN --network=none /opt/venv/bin/python /tmp/import-gate.py \
        catalog maintenance lakehouse \
        --absent lancedb openlineage …<i>4</i>
USER 10001
ENTRYPOINT ["tini", "--"]
CMD ["uvicorn", "catalog.main:app", …]</code></pre>

</div>

```go
return src.DockerBuild(dagger.DirectoryDockerBuildOpts{
    Dockerfile: fmt.Sprintf(".docker/%s.dockerfile", name), …
```

</div>
<div>

<ol class="marks">
<li>Pinned by digest: a tag that moves changes nothing here.</li>
<li>Dependencies first. A change to our code reuses this layer.</li>
<li>Without the cache: uv took one tree's package for another's in 2 of 300 pairs of builds run at once.</li>
<li>Every module is imported once, without a network. One that needs a missing package fails the build and not the pod.</li>
</ol>

Four images: the lakehouse, the console, the operator, and the development bus's signer.

</div>
</div>

**One dockerfile, one driver.** Dagger runs the build on a laptop and in CI with the same command, so there is no second recipe. The catalog and maintenance are one image with two commands: they cannot be of different versions.

<p class="src">.docker/rest-catalog.dockerfile, shortened · .dagger/images.go, Image</p>

<!--
The command: scripts/dagger-image.sh --name rest-catalog --push <registry>/lance-rest-catalog:<tag>.

Dagger is a program that runs build steps in containers, described in Go here. The price is an engine to run and to clean: its cache grew past a
terabyte on one machine before it was given a limit of 60 GB.

The pool gate between the two last steps is left out: it checks the thread pools of the image's own Lance.

Not built for this deck. The number 2 of 300 is from the dockerfile's comment.

Sources: `.docker/rest-catalog.dockerfile`, `.docker/import-gate.py`, `.dagger/images.go`, `scripts/dagger-image.sh`, `CLAUDE.md`
-->

---

# One change, from a commit to a pod

![w:830](assets/13-journey.svg)

```diff
-    lance-rest-catalog: "f21bfc1c9"
-    web-console: "a1caa59e2"
+    lance-rest-catalog: "f6d5cc0e7"
+    web-console: "f6d5cc0e7"
```

**The tag is the commit it was built from.** From a running pod you find its source with `git show f6d5cc0e7`, and `make k3s-build` can build every pinned image again from git alone.

<p class="src">git log, 26 December 2026 · deploy/values-live-pins.yaml · scripts/k3s-build.sh</p>

<!--
The two times, the pins, the release number and the read-back are from the log. The steps between are what the scripts do, in their order. The change
itself was written earlier; 14:41:23 is when the commit got this id. The pins were committed 3 minutes and 18 seconds later.

The release moved the database to revision 0049 with old and new pods running side by side. The 1,208 reads went through the edge while the pods were switched, and the slowest took 216 ms.

This is the development estate. In production Argo CD reads the chart and a tag or digest from git; release.yml builds, scans and signs the images there. Deck 11
has that way.

Turned down: the tag latest. Two pods can then run different code under one name, and going back means finding out what latest was.

Sources: `deploy/values-live-pins.yaml`, `scripts/k3s-build.sh`, `scripts/k3s-pins.sh`, `Makefile`, `.github/workflows/release.yml`
-->

---

# What can go wrong on the way

<table class="plain tight">
<tr><td><strong>mistake</strong></td><td><strong>what stops it</strong></td><td><strong>what you see</strong></td></tr>
<tr><td>a pin names a commit nobody pushed</td><td><code>k3s-build.sh</code></td><td><code>!! lance-rest-catalog is pinned at …, which is no commit of this clone</code></td></tr>
<tr><td>two tags of one image run</td><td><code>k3s-pins.sh --check-only</code>, before the upgrade</td><td><code>make k3s-up</code> stops, since it would revert one of them</td></tr>
<tr><td>a package is missing in the image</td><td>the import gate</td><td><code>import gate FAILED — … modules could not be IMPORTED</code></td></tr>
<tr><td>the database is older than the pod</td><td>the catalog, at start</td><td>the pod does not start; the old ones serve on (<code>maxUnavailable: 0</code>)</td></tr>
<tr><td>the new pod is never ready</td><td><code>helm upgrade --wait</code></td><td>the upgrade fails after 20 min, the old pods still serve</td></tr>
<tr><td>somebody kills the upgrade</td><td>Helm, at the next one</td><td>release <code>pending-upgrade</code>, until <code>make helm-rollback REV=…</code></td></tr>
<tr><td>a value was set only on the cluster</td><td><code>--reset-values</code></td><td>it is gone after the next <code>make k3s-up</code>: git wins</td></tr>
</table>

**The database limits how far back you can go.** An older image works only while the schema still serves it, a promise that each migration has to keep. CI's `schema-compat` lane tries it. Deck 10 has the rule.

<p class="src">scripts/k3s-build.sh · scripts/k3s-pins.sh · Makefile, k3s-up · .docker/import-gate.py</p>

<!--
The messages are in the scripts; none of these failures was provoked for this deck.

--check-only asks the cluster which tags run. The schema has a floor as well: the oldest image it still serves, and an older pod refuses to start.

Sources: `scripts/k3s-build.sh`, `scripts/k3s-pins.sh`, `Makefile`, `services/catalog/src/catalog/schema.py`, `chart/templates/services.yaml`
-->

---

# Limits, and your first change

<div class="cols">
<div>

**What this does not give you**

* A page reload signs you out of the page, and sends you to the issuer.
* `style-src 'unsafe-inline'`: injected CSS is not stopped.
* The console's bell knows only your own writes, in this tab.
* CI judges a commit that is already on main.
* A change to a shared component is made in another repository, and arrives by moving a commit in `package.json`.
* Contracts see imports. They do not see a rule copied into two places.

</div>
<div>

<p class="filename">a door gains a field</p>

```text
1  a test in tests/integration that fails
2  the field, in catalog/schemas.py and the door
3  make openapi
4  the console's schema and page
5  the page under docs/ that describes it
6  make check
7  uv run pytest -m "not e2e"
8  one commit: "tests: +1 -1"
```

Read the skill for the part you touch first. They are in `.claude/skills/`, written as instructions for an assistant, and are the shortest description of each part for a person too.

</div>
</div>

**CI refuses a change that forgot step 3. Nothing notices that you forgot step 5.**

<p class="src">docs/contributions/CONTRIBUTING.md · CLAUDE.md</p>

<!--
There is no compatibility layer to write: the project is before its first production use, so a changed name is changed everywhere in the same commit.
That ends on the day somebody else's client depends on a door.

A pin of the component library looks like github:…/ui#1baa2c6…, a full commit id.

`dagger call openapi` is the gate behind step 3. `make docs` finds a dead link or a missing picture, not a page that no longer tells the truth.

Sources: `docs/contributions/CONTRIBUTING.md`, `CLAUDE.md`, `frontend/console/package.json`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
