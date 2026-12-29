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

## A website that holds no secrets, and a repository with rules that run

<!--
Two halves. First the console: how somebody signs in, and what the browser does and does not hold. Then the code behind all of it: who may import whom,
what every service gets, and how a change reaches a pod.

It assumes deck 1 only, and that you have written a web service and used git.

The browser's behaviour was captured on 2026-12-27 from the built console in Chromium, with the test issuer the console's own browser tests use. The
broken imports and the test counts were run again on 2026-12-29.
-->

---

# The console is one more client of the catalog

![](assets/13-clients.svg)

<!--
The console has no private way in. It uses the same doors as a pipeline and as the operator, and each of the three shows a token of its own: Alice's, the job's,
the pod's.

So whatever the console can do, a script can do too. And whatever Alice may not do, the console cannot do for them.

The operator turns project, warehouse, role and grant resources into calls to the same doors. Deck 11 has it.

Sources: `frontend/console/src/lib/api/client.ts`, `operator/internal/catalog/doors/generate.go`, `docs/architecture/layout.md`
-->

---

# A page of the console says why Carol may write

<div class="shot"><img src="assets/access.webp" alt="The access page of a table, with one person's line opened"
style="zoom: 0.63; width: 1790px; height: 750px; max-width: none; max-height: none; object-fit: none; object-position: -1075px -527px"></div>

<!--
The Access page of a table, the middle of it. Each line is a person or a program, what they can do, and through what. Carol's line is open: Carol is in the role audio-team, the
role is a writer of the namespace audio, and the namespace holds the table.

The project in the picture is made up. The pictures come from the built console, by make docs-pictures.

Every other page works in the same way: it asks the catalog and draws the answer. docs/getting-started/console.md goes through them one by one.

Sources: `docs/getting-started/console.md`, `frontend/console/playwright.pictures.config.ts`
-->

---

# No backend stands between the page and the catalog

![](assets/13-no-server.svg)

<!--
Many web applications have a server of their own behind the page. It signs people in, keeps their tokens, and calls the API for them. That server is worth attacking,
since it holds everybody's tokens.

Here it does not exist. serve.ts is a small static server. It sends the built files, /config.json and the security headers, and knows nobody. If a request for /api/*
reaches it, it answers 404, because the Gateway should have sent that one to the catalog.

config.json names the issuer, the client and the scopes. The chart writes it, so one image runs in every installation. Baking the address in would mean
one image for each.

The price comes on the next slides: the browser has to do the sign-in itself, and it cannot keep a client password.

Sources: `frontend/console/serve.ts`, `chart/templates/console.yaml`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# Signing in takes two trips to the issuer

![](assets/13-sign-in.svg)

<!--
This is OpenID Connect with an authorization code. On the first trip the whole browser goes to the issuer, and Alice signs in there. The issuer sends the browser
back with a code in the address. On the second trip the page exchanges that code for tokens.

The page really loads twice, so config.json and the issuer's discovery document are read twice as well. They are left out here.

One of the scopes asked for is the lakehouse's audience. Without it the token is not meant for the catalog, and every door answers 401.

The lit line is why this is safe without a password. The next four slides are about it.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `chart/templates/console.yaml`, `frontend/console/e2e/mock-oidc.ts`
-->

---

# The browser keeps a secret and sends its hash

![](assets/13-stolen-1.svg)

<!--
Before it leaves for the issuer, the page makes a random secret, the code_verifier. It sends only the SHA-256 of it, the code_challenge. The issuer keeps that beside
the code it will give out.

The code_verifier waits in sessionStorage while the browser is away, because the page itself is unloaded.

This is called PKCE. The secret is new for every sign-in, so nothing has to be stored in the image or shared between users.

Sources: `frontend/console/src/lib/auth.svelte.ts`
-->

---

# Mallory copies the code on its way back

![](assets/13-stolen-2.svg)

<!--
The code travels in the address of a page. Addresses end up in places: a proxy's log, the browser's history, a screen that is shared.

So we assume that somebody gets it.

Sources: `frontend/console/src/lib/auth.svelte.ts`
-->

---

# Without the secret, the stolen code buys nothing

![](assets/13-stolen-3.svg)

<!--
Mallory sends the code to the issuer. The issuer asks for the secret whose hash it kept. Mallory has seen the hash at most, and cannot compute the secret from it. The answer
is invalid_grant, the name the OAuth standard has for it.

The client's id is public and does not help either: sjobod-console is a public client, with no password to steal.

What this does not cover: a script that runs inside Alice's page. It could use the tokens. A slide further on shows what stands against that.

Sources: `frontend/console/e2e/mock-oidc.ts`, `deploy/fixtures/dex/chart/values.yaml`
-->

---

# Alice's browser shows the secret and gets the tokens

![](assets/13-stolen-4.svg)

<!--
The issuer hashes the secret, compares it with what it kept, and gives out an access token, an id token and a refresh token.

The secret has now done its work, and the entry in sessionStorage is removed.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `frontend/console/e2e/mock-oidc.ts`
-->

---

# The tokens live only in the tab's memory

![](assets/13-memory-1.svg)

<!--
The tokens are held in variables. Storage has none: a script can read all of localStorage at any time, also long after Alice went home.

sessionStorage holds the bell's log. That is what Alice changed in this tab, 100 entries at most and none older than 24 hours.
localStorage holds the workbench's layout, whether the side pane is open, and the questions lately asked on the access page.

Captured after a sign-in, before anything else was done: both storages were empty.

One exception to be honest about: the Connect page has a button that copies the token, and then it is wherever Alice pastes it.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `frontend/console/src/lib/activity.svelte.ts`, `frontend/console/src/lib/access/history.ts`, `frontend/console/src/lib/dock/store.ts`
-->

---

# Close the tab, and the tokens are gone

![](assets/13-memory-2.svg)

<!--
A reload does the same to the tokens, but leaves sessionStorage.

After either, the page goes to the issuer again. If the issuer still has a session for Alice, that takes a moment and no password. If not, Alice signs in. That is the cost of this choice,
and we took it knowingly.

Closing the tab does not end the session at the issuer. Signing out does, where the issuer offers it. Where it does not, the console asks the issuer to make the next person sign in again.

Sources: `frontend/console/src/lib/auth.svelte.ts`
-->

---

# One header decides what the page runs and calls

![](assets/13-policy.svg)

<!--
The Content-Security-Policy tells the browser what a page may run and whom it may call. Here: its own files, its own origin and the issuer. serve.ts adds the issuer from config.json when it starts.

Captured in Chromium: an inline script put into the page was refused, fetch to example.com failed, and new Function was refused as well, since the policy has no unsafe-eval.

It is the second wall. Svelte escapes text first, and the policy holds where that fails.

The weak spot is style-src 'unsafe-inline': components set styles inline, so injected CSS gets through. And the policy governs calls, not links: a click can still leave the site.

A library that builds code while it runs breaks under this. apache-arrow did, and frontend/patches has the fix.

Sources: `frontend/console/serve.ts`, `frontend/console/vite.config.ts`, `frontend/patches/apache-arrow@21.2.0.patch`
-->

---

# When the token expires, one exchange renews it for every request

![](assets/13-renew.svg)

<!--
A page asks several things at the same time, and when the token has expired each of them is refused with 401. If each went to renew it by itself, the same
refresh token would be spent several times. Many issuers accept one only once, and may end the whole session when it comes back a second time. Usually it does
not come to this, because the console renews shortly before the token expires.

The first one starts the exchange and keeps its promise in a variable. The others find it there and wait for the same answer. One operator does it: renewing ??= …

Then each request is sent once more with the new token. That is safe for a write too, because a 401 is decided before the door does anything. A write that the network dropped is another
matter. It may have landed, so it is never sent again.

If the renewal fails and the token is useless, the page stays where it is and offers to sign in. Sending Alice away would throw out the form they were filling in.

A fresh token that is refused as well is not renewed again. Otherwise each poll would cost the issuer an exchange.

Sources: `frontend/console/src/lib/auth.svelte.ts`, `frontend/console/src/lib/api/client.ts`
-->

---

# A guard hides the page from Bob

![](assets/13-guard-1.svg)

<!--
Bob is no estate admin. The console asked the catalog who Bob is, the answer has estate_admin false, and the layout of everything under /admin stops there. /settings has the same guard.

It is a kindness: Bob gets a sentence in place of a page full of errors. But it is JavaScript in Bob's own browser. Bob can change it.

Sources: `frontend/console/src/lib/estate-admin.ts`, `frontend/console/src/routes/admin/+layout.ts`
-->

---

# Bob goes around it, and the catalog refuses

![](assets/13-guard-2.svg)

<!--
Bob takes their own token and asks the door directly. The catalog checks every request in OpenFGA, here for can_observe_events on the estate, and does not know or care whether a console was involved.

So a mistake in the guard shows somebody an empty page, and no data.

Deck 6 has how that check works.

Sources: `services/catalog/src/catalog/api/v1/endpoints/events.py`, `frontend/console/src/lib/estate-admin.ts`
-->

---

# Three languages share one document

![](assets/13-planes.svg)

<!--
The second half: the code. Three planes, each in one language with its own package manager and lock file. None imports another.

What they agree on is the catalog's OpenAPI document. FastAPI writes it from the code, and the TypeScript types and the Go client are generated from it. The operator generates only the 35
operations it uses.

The document and both clients are in git. So a review shows what a change does to the contract, and a Go build needs no Python.

Turned down: a package for each part of the console. Each had one consumer and a manifest that drifted.

Not drawn: the chart, the scripts and .dagger, which is a Go module of its own for the build.

Sources: `docs/architecture/layout.md`, `scripts/gen_openapi.py`, `operator/internal/catalog/doors/oapi-codegen.yaml`, `docs/adr/0201-the-console-holds-its-api-client-and-graph-views.md`
-->

---

# The console states which fields it reads

![](assets/13-rename-1.svg)

<!--
One field, through all the files it lives in. It starts in the catalog's model. make openapi writes the next two.

The last one is by hand: a valibot schema, which checks each answer in the browser. The function mirrors ties it to the generated type, so the compiler compares the two.

admins_unanswered says that the project's admins could not be looked up just now.

Sources: `services/catalog/src/catalog/schemas.py`, `frontend/console/src/lib/remote/warehouses.api.ts`, `frontend/console/src/lib/api/mirrors.ts`
-->

---

# Rename it in Python, and the console does not compile

![](assets/13-rename-2.svg)

<!--
This was tried in a copy on 2026-12-27. svelte-check found two errors: this one, and one place that used the field.

The message reads like a sentence because the type is built that way. mirrors turns each difference into the name of a property that is missing.

There is a check at run time as well. An answer of another shape becomes a visible "contract drift", and no undefined somewhere in a page.

If somebody forgets make openapi, the openapi gate generates the files again, compares, and fails. The operator's client has the same gate.

Sources: `frontend/console/src/lib/api/mirrors.ts`, `.dagger/openapi.go`, `Makefile`
-->

---

# A service imports the library, never the reverse

![](assets/13-imports-1.svg)

<!--
The library holds what two or more services share. What one service alone uses lives in that service.

19 contracts say who may import whom: 14 in .importlinter, 4 in the catalog, 1 in maintenance. import-linter reads the whole import graph, imports inside functions included.

Another contract keeps engines out: ray, lance_ray and lancedb may not be imported by any chain, and no workflow engine directly.

That the two services do not import each other is so today, but no contract says it.

Turned down: a package for each part of the library. Every moved file would then be a release.

Sources: `.importlinter`, `services/catalog/pyproject.toml`, `services/maintenance/pyproject.toml`, `docs/adr/0224-the-library-holds-what-two-services-share.md`
-->

---

# One import would tie permissions to the store

![](assets/13-imports-2.svg)

<!--
Tried in a copy on 2026-12-29. One line was added to lakehouse/naming.py: from catalog.services import warehouses. It looks harmless.

Two contracts broke. The first is the one we just saw. The second is a chain that no reviewer would see:

governed.door_caller imports naming, naming now imports catalog.services.warehouses, and that imports storage.client. So the code that decides who may do what would depend on the code
that talks to the store.

The tool prints that chain with its line numbers. "Contracts: 12 kept, 2 broken", out of 14, over 532 files.

Exceptions are possible and written down: a contract names each import it lets through.

Sources: `.importlinter`, `packages/lakehouse/src/lakehouse/naming.py`, `services/catalog/src/catalog/services/warehouses.py`
-->

---

# One function gives both services the same parts

![](assets/13-factory.svg)

<!--
build_service_app is the only way a service is made. The six columns are what each gets from it. The list is longer: logging, metrics of the process, no-store on every answer, the answer when the
object store is away, a net under crashes in native code, and the end on SIGTERM.

The body limit and the deadline have no default. A service that forgets one does not start. The audit trail is a switch, and has to be set too.

Maintenance has no doors but its probes, and gets the same parts all the same. Its loops run beside the app.

Turned down: a template that each service copies. It is right on the day it is copied. Clients do not get the factory either; they use the doors.

Sources: `packages/lakehouse/src/lakehouse/service_app/factory.py`, `services/catalog/src/catalog/main.py`, `services/maintenance/src/maintenance/worker.py`
-->

---

# The size is judged before anybody asks who is calling

![](assets/13-walls.svg)

<!--
The factory also fixes the order, and the order decides the answer. A body is held in memory, so a caller without a token must not be able to fill it.

300 MB declared: refused on the header, before a byte is read. The limit is 256 MiB for a door that takes rows and 8 MiB for the others.

A small body without a token: refused from the headers too. FastAPI would read the body first and check the token afterwards, so judge_before_the_body does it the other way round.

The two refusals were captured on 2026-12-27. Where the chart runs separate pods for rows, those pods judge the size of a write of rows with the same layers.

Outside these three lie the trace, the outage answers and the deadline. The docstring of build_service_app lists every layer in order.

Sources: `packages/lakehouse/src/lakehouse/service_app/factory.py`, `packages/lakehouse/src/lakehouse/service_app/body_limit.py`, `packages/lakehouse/src/lakehouse/governed/admission.py`, `chart/values.yaml`
-->

---

# An integration test drives the real catalog

![](assets/13-tests.svg)

<!--
Such a test starts the catalog with a real Postgres, a real OpenFGA server and real Lance, and sends it a request as a client would. A bug starts as a test of this kind that fails.

Three things are replaced. moto speaks S3 over HTTP, the bus is a fake that remembers what was published, and the issuer is a small one that signs tokens.

A stand-in can mislead. moto accepts a session policy and does not enforce it. So whatever the store must refuse is tested in lanes of its own, against a real RustFS.

Turned down: a mock of the store in each test. It answers what its author believed, and that belief was often the bug. The exception is a group of tests about routing and errors, which run the app
on a mocked namespace.

Sources: `conftest.py`, `tests/integration/conftest.py`, `.claude/skills/sjobod-testing/SKILL.md`, `.dagger/storage.go`
-->

---

# The folder for unit tests is the smallest

![](assets/13-counts.svg)

<!--
5,669 Python tests, counted with pytest --collect-only on 2026-12-29. One file of chart tests could not be collected on that machine, since it needs the subcharts. 537 of them need a running cluster.

Read it with care: a service's own folder has both kinds, so the bars do not divide unit tests from integration tests.

The rule behind it: a unit test earns its place only for a pure function with branches of its own. If an integration test covers the same thing, the unit test is deleted. Each commit
states its balance, such as "tests: +9 -0".

The console has unit tests and a browser suite of its own, and the operator has Go tests. They are not in here.

Sources: `pyproject.toml`, `CLAUDE.md`, `.claude/skills/sjobod-testing/SKILL.md`
-->

---

# One file gives the tools their versions

![](assets/13-tools.svg)

<!--
14 command-line tools have their version here. mise.lock beside it has the address and the digest of every download, and a tool without a digest is not installed.

make, the scripts, the git hooks, the Dagger lanes and CI all take them from there and never the one your computer has. So a check cannot pass at home and fail in CI because helm differs.

The checks are the same as well. Every dagger call in ci.yml has a make target, and make lint and the lint gate run one script. In that script the house rules are programs too:
one refuses a client's name in a file of the lakehouse, one refuses names the repository must not hold, and one finds a tool that has two versions.

Not in the file: a tool that a single lane runs, such as a scanner. It is an image pinned by digest in .dagger.

Sources: `mise.toml`, `mise.lock`, `scripts/tools.sh`, `scripts/lint.sh`, `scripts/refused_names.py`, `scripts/one_version_each.sh`, `docs/adr/0242-mise-holds-the-version-of-every-command-line-tool.md`
-->

---

# A pin in git names the commit to run

![](assets/13-journey-1.svg)

<!--
Now one real change, all the way. On 2026-12-28 at 18:53 a fix was committed: the catalog refuses filters that Lance would have misread. Its id starts with e6c5532f9.

At 19:02 a second commit put those nine characters into deploy/values-live-pins.yaml. That is the only thing a person decides about a deployment.

This is the development estate. In production the release workflow builds, scans and signs the images and the chart. Git holds the chart's version and
the values, and Argo CD applies them. Deck 11 has that way.

Sources: `deploy/values-live-pins.yaml`, `scripts/k3s-pins.sh`, `Makefile`
-->

---

# The image is built from the commit the pin names

![](assets/13-journey-2.svg)

<!--
make k3s-build reads the pins. For each image the registry lacks, it takes the files of that commit out of git and builds them with Dagger. What lies uncommitted on somebody's disk cannot get in.

If the pin names something that is no commit of the clone, the script stops and says so.

The build has gates of its own. One imports every module without a network, so a missing package fails the build and not the pod.

The catalog and maintenance are one image with two commands. They cannot be of different versions.

Sources: `scripts/k3s-build.sh`, `scripts/dagger-image.sh`, `.docker/rest-catalog.dockerfile`, `.docker/import-gate.py`
-->

---

# From a running pod you find its source

![](assets/13-journey-3.svg)

<!--
make k3s-up upgrades the release and then checks that each pod runs what the file pins. The commit from 19:06 records that this was done, as release 11.

An old pod serves until a new one is ready, since maxUnavailable is 0. A reader asked the catalog for 90 seconds around that release: 1,628 of 1,628 questions were answered.

If something is wrong, read the tag on the pod and run git show. With a tag called latest you would have to guess.

A value set by hand on the cluster is gone after the next upgrade: git wins. And going back has a limit, which is the database's schema. Deck 10 has that rule.

Sources: `Makefile`, `scripts/k3s_pods_run_the_pinned_images.py`, `chart/templates/_helpers.tpl`, `deploy/upgrade-from.yaml`
-->

---

# What this does not give you

![](assets/13-limits.svg)

<!--
A reload loses the tokens, so the browser goes to the issuer. That is the price of not storing them.

Injected CSS is not stopped, because the components set styles inline.

Work lands on main without a pull request. CI judges a commit that is already there, so the checks on your own machine are the ones that protect the others.

moto accepts what a real store would refuse. The lanes with RustFS are for that.

And one more: nothing notices that a page under docs/, or a slide, no longer tells the truth. The build finds a dead link or a source that is gone, no more.

If you change something: a failing test first, then the fix, make openapi if a door changed, the page that describes it, make check, make test, one commit. Read the skill for
that part in .claude/skills first. They are the shortest description of each part, for people too.

Sources: `docs/contributions/CONTRIBUTING.md`, `CLAUDE.md`, `frontend/console/vite.config.ts`, `.github/workflows/ci.yml`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
