---
marp: true
theme: sjobod
paginate: false
lang: en
title: "The console and the code"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 13 of 13" -->

# The console and the code

## Three languages, one build, and checks that keep them apart

<!--
The website, how the repository is laid out, and what a change passes before it runs. For whoever will change the code.
It assumes deck 1.

Sources: `docs/getting-started/console.md`, `docs/architecture/layout.md`, `docs/contributions/CONTRIBUTING.md`

The two refusals (an import, a client's name) and the console's headers were captured on 2026-12-27 from the repository's
own tools, run on a copy with a mistake put in. The settings are from the chart, rendered the same day. The pictures of the
console are the documentation's. The change that is followed at the end is a real commit, and its numbers are from the
commit messages. Nothing here was run with Dagger or on a cluster for this deck.
-->

---

# An app with no server

![w:1040](assets/13-no-server.svg)

**The console is a set of files, and your browser is where it runs.** It asks the catalog as you, so it can show you nothing the catalog would refuse you.

<!--
The console is Sjöbod's website. Its pod runs a small file server, `serve.ts`. It has no database, no session and no token
of its own, and it dials nobody.

What this buys: there is no second place that decides who may see what, and nothing in the console's pod worth stealing.
What it costs: the browser makes each request itself, so every page's reads are the catalog's own public requests.

Without the one address, the browser would need permission to call from one site to another.

Sources: `frontend/console/serve.ts`, `chart/templates/console.yaml`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# Signing in from a browser

![w:1040](assets/13-sign-in.svg)

**The token lives in the page's memory and nowhere else.** Reload the page, and the browser gets a new one from the sign-in service.

<!--
This is OpenID Connect with PKCE. A website cannot keep a secret of its own, because anybody can read its files. So it
makes one up for each sign-in, and a stolen code is worth nothing without it.

What the browser does store, for the length of the redirect, is that made-up secret and the page you were on.

A token is renewed shortly before it ends. If that fails, the page stays as it is and offers to sign in again, so that
nothing you typed is lost.

The step where the catalog checks the token is in deck 6.

Sources: `frontend/console/src/lib/auth.svelte.ts`
-->

---

# Built once, told where it is at start

<p class="filename">GET /config.json, as the chart writes it</p>

```json
{
  "clientId": "sjobod-console",
  "issuer": "https://login.internal",
  "scopes": ["openid", "profile", "email", "groups", "offline_access",
             "audience:server:client_id:sjobod-lakehouse"]
}
```

**One image serves every installation.** The first thing the page does is to read this file. Without a usable one it says so, and runs nothing.

<!--
Rendered from the chart with a made-up address, with the lines broken for the slide.

The last scope asks the sign-in service for a token that names the lakehouse. The catalog refuses any other, so the chart
adds the scope itself and no value can leave it out.

There is no secret in the file: anybody who can open the console can read it.

In development the same file is `frontend/console/dev/config.json`.

Sources: `chart/templates/console.yaml`, `frontend/console/dev/config.json`, `frontend/console/src/lib/auth.svelte.ts`
-->

---

# The browser is told what to refuse

<p class="filename">what comes with every page</p>

```text
Content-Security-Policy:
    default-src 'self'; script-src 'self' …; style-src 'self' 'unsafe-inline';
    img-src 'self' data: blob:; …
    connect-src 'self' https://login.internal;
    object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'
```

**The page may run its own scripts, and talk to two places: this address and the sign-in service.** A script that somebody smuggled into a table's text does not run.

<!--
Captured from `serve.ts`, run with a one-line page in the place of the app, because the design system could not be fetched
here. In the real page `script-src` also holds the fingerprint of the one small script that starts the app; the first …
stands for it.

`'self'` is the address the page came from. `frame-ancestors 'none'` means that no other site can put the console in a
frame of its own.

The rule binds us too: a library that builds code while it runs breaks under it. That is why the repository carries a patch
for one library, `apache-arrow`.

Styles may be written inline, which is a small opening. The components set positions that way.

Sources: `frontend/console/vite.config.ts`, `frontend/console/serve.ts`, `frontend/TOOLING.md`
-->

---

# A project

<div class="shot wide">

![](assets/project.webp)

</div>

**Everything lies in a project.** The menu on the left is about the one that is open, and the box above it moves to another.

<!--
The picture shows a made-up project, the same one in every picture of the documentation.

Somebody who was given one table and is no member of the project can open the project too, and sees that table and the way
to it.

Sources: `docs/getting-started/console.md`, `docs/adr/0236-the-console-lives-inside-a-project.md`
-->

---

# A table and its versions

<div class="shot wide">

![](assets/versions.webp)

</div>

**Each write, who made it and with which job, and what it read.** An older version can be opened, named or gone back to.

<!--
The columns, the rows and dropping the table are behind one button, Settings. Naming a version, going back to one and
starting a branch are done here, on this tab.

A button you may not use is grey and says why, or is not there. That is a courtesy: the catalog checks again when the
request comes, whatever the page showed.

Sources: `docs/getting-started/console.md`
-->

---

# The workbench

<div class="shot wide">

![](assets/workbench.webp)

</div>

**Rows, versions and lineage of one table, side by side, arranged as you like.** A panel can be moved, fill the page, or open in a window of its own.

<!--
The dock is an existing library, horizon-layout, chosen because it can be used from the keyboard and is small enough to
take over if its one maintainer stops.

Your arrangement is kept in this browser, and does not follow you to another. It holds the names of panels and no data.

Sources: `docs/adr/0200-the-workbench-dock-is-horizon-layout.md`, `frontend/console/src/lib/dock/panels.ts`
-->

---

# The design system lives elsewhere

![w:1040](assets/13-design-system.svg)

**Buttons, tables and colours come from another repository, fixed at one commit.** To change a button, change it there, and move the line here.

<!--
A design system is the set of components and colours that several websites share. A copy in this repository would drift
from the others.

The line is in `frontend/console/package.json` and holds a full commit id, never a branch. So two builds of the same commit
of ours get the same buttons.

It is Svelte source and is compiled together with the console. Nothing has to be built first.

Sources: `frontend/console/package.json`, `docs/adr/0223-the-console-takes-its-design-system-from-the-ui-repository.md`
-->

---

# The pictures in the documentation

![w:1040](assets/13-pictures.svg)

**One command takes every picture of the console again.** A picture that differs afterwards is a page that changed.

<!--
The command is `make docs-pictures`. The three pictures you just saw are its work.

A page that does not show what its picture is about fails the command by name, and the old picture stays.

What it does not do is run by itself: whoever changes a page runs it, in the same commit. No check in CI compares the
pictures.

Sources: `frontend/console/playwright.pictures.config.ts`, `frontend/console/e2e/pictures/console.pictures.ts`, `docs/contributions/CONTRIBUTING.md`
-->

---

# Three languages, side by side

![w:1040](assets/13-planes.svg)

**Each language has a corner of its own, with its own tools.** None of the three reaches into another's folder.

<!--
Each corner is a workspace of its own: uv for Python, Bun for TypeScript, a Go module for the operator. A new Python
library is found by its folder, which works only because nothing else lies there.

Why three: the lakehouse is Python because Lance's library is; a website is TypeScript; and the tools for Kubernetes
operators are Go's.

Beside them lie the chart, the scripts, the documentation and the build. The build is written in Go too, in `.dagger/`.

Sources: `docs/architecture/layout.md`, `pyproject.toml`, `frontend/package.json`, `operator/go.mod`
-->

---

# The contract between them

![w:1040](assets/13-contract.svg)

**They share a document, and no code.** If the catalog drops a field that the console or the operator uses, their checks fail in the same commit.

<!--
The document is `docs/catalog-openapi.json`, in the OpenAPI format. `make openapi` writes it from the catalog's routes and
the console's types from it; `go generate` writes the operator's client, for the requests it uses.

CI writes them again and fails if anything differs from what was committed.

A program that uses the ordinary Lance libraries needs none of this. Those speak the Lance Namespace API, which the catalog
serves as it is written, and which is part of the same document.

Sources: `docs/catalog-openapi.json`, `scripts/gen_openapi.py`, `operator/internal/catalog/doors/oapi-codegen.yaml`, `.dagger/openapi.go`
-->

---

# Inside the Python corner

![w:1040](assets/13-python.svg)

**Two services, one library, one image.** What both need is in the library. What one alone needs stays with that one.

<!--
The library is grouped by job: who is asking (`governed`), the store (`storage`), the events (`events`), the shared records
(`records`), how an error is answered (`problems`), and what a running process does (`process`).

One image means that the two are always of the same version. The commands are `uvicorn catalog.main:app` and
`python -m maintenance.worker`; a third pod runs the catalog again, for the requests that move rows.

No client imports the library. A pipeline talks to the catalog's doors like everybody else.

Sources: `docs/adr/0195-the-three-kits-fold-into-one-lakehouse-library.md`, `docs/adr/0224-the-library-holds-what-two-services-share.md`, `.docker/rest-catalog.dockerfile`
-->

---

# One factory makes every service

![w:1000](assets/13-factory.svg)

**A request passes the same layers in the same order, in every service.** Nobody has to remember them for a new one.

<!--
The function is `build_service_app`. A service hands it its routes and its start and stop, and may add layers of its own at
named places. The catalog adds four kinds, among them the limit on how much is written at once.

The order is part of the design. The size limit, for example, lies inside the deadline, so a body that arrives very slowly
also runs out of time. A request that moves rows is passed on before the deadline, to the pods that do such work. They run
the same app, and hold it to a deadline of their own.

Who is asking is not one of the layers. The catalog checks the token before it reads the body, on the routes that need one.

Maintenance has no doors. It uses the same factory only to answer whether it is alive.

Sources: `packages/lakehouse/src/lakehouse/service_app/factory.py`, `services/catalog/src/catalog/main.py`, `services/maintenance/src/maintenance/worker.py`
-->

---

# Who may import whom

<p class="filename">the library imports a service: one line in naming.py</p>

```python
from catalog.services import warehouses
```

<p class="filename">make lint-imports</p>

```text
ADR 0224: the lakehouse library imports no service BROKEN
…
Contracts: 12 kept, 2 broken.
…
lakehouse is not allowed to import catalog:
-   lakehouse.naming -> catalog.services.warehouses (l.3)
```

**The shape of the code is written down, and a tool checks it.** It follows the imports through every file, and prints the way it found.

<!--
Captured, and shortened. We put the line in a copy of the repository. The second rule it broke is that the part which
decides who may do what must not reach the store: it did, through this one line and two files between.

The rules are in `.importlinter`, each with the decision it comes from. Each service has rules of its own too, first of all for
the order of its layers: in the catalog `api` may use `services`, and never the other way.

Sources: `.importlinter`, `services/catalog/pyproject.toml`, `docs/adr/0224-the-library-holds-what-two-services-share.md`
-->

---

# The lakehouse knows no client

<p class="filename">somebody names a viewer in the chart's values</p>

```text
chart/values.yaml:944: 'services/viewer'
1 place(s) where a lakehouse file names a client; the lakehouse names no client (CLAUDE.md)
```

<table class="plain">
<tr><td><strong>a client needs</strong></td><td><strong>it gets</strong></td></tr>
<tr><td>to read and write tables</td><td>the doors, like any other program</td></tr>
<tr><td>to hear of changes</td><td>the feed of commits, which it reads itself</td></tr>
<tr><td>a role</td><td>a grant to its own identity</td></tr>
<tr><td>settings</td><td>its own repository, which hands them to the install</td></tr>
</table>

**Delete every client, and no file here changes.** That is the aim, and a script looks for client names on every push.

<!--
Captured from `scripts/lakehouse_names_no_client.py`, on a copy with such a line added. The script looks
for the clients that once lived here, by name, and for any other program in this repository that is not part of the lakehouse. It
reads the chart, the services, the console and their tests. It cannot know the name of a client that never lived here.

Why it matters: a lakehouse that knows its search engine or its pipeline has to be released when they change, and cannot be
installed without them.

Two more scripts of the same kind refuse the name of an institution anywhere but in an address, and the names of the products
we compare ourselves with in the code.

Sources: `scripts/lakehouse_names_no_client.py`, `scripts/the_repository_names_no_institution.py`, `scripts/code_names_no_reference_product.py`
-->

---

# Dagger

A tool that runs each step of a build in a container, from a program and not from a list of shell lines.

<div class="cols">
<div>

**Here it:**

- builds every image, from the dockerfiles in `.docker/`
- runs most checks, on your machine as in CI
- starts a real store or bus beside a test
- makes and signs a release

</div>
<div>

**It can also:**

- take its program in Python or TypeScript
- remember each step, and skip what did not change
- hand one step's result to the next without a registry

</div>
</div>

**Why:** `dagger call lint` is the same command on a laptop and in CI, so a red check can be repeated at your desk.

<!--
CI is what GitHub runs on every push.

The program is `.dagger/`, in Go, one function per check: `dagger functions` lists them. Its version is pinned in
`dagger.json`, and `scripts/dagger.sh` runs that one.

Not everything goes through it. The console's browser tests, the test of the authorization rules and the tests on a whole
cluster are steps of their own in CI, and each has a `make` target or a bun script.

Sources: `dagger.json`, `scripts/dagger.sh`, `.dagger/images.go`, `.github/workflows/ci.yml`
-->

---

# Before you push

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-type.svg" alt=""></td><td>format, lint</td><td>one style, no known mistakes, no client named</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-git-merge.svg" alt=""></td><td>imports</td><td>nothing reaches where it must not</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scale.svg" alt=""></td><td>types</td><td>the parts fit together, in Python as in Go; a warning fails too</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>unused code</td><td>nothing in the console that nobody uses</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>the rules</td><td>who may do what still passes its own tests</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-check.svg" alt=""></td><td>generated files</td><td>the chart's docs, the event models and the audit schema are current</td></tr>
</table>

**`make check` runs them all, and `make test` runs the tests.** The console's types and its own tests are in neither: run `make frontend-check` for those.

<!--
`make check` is `fmt`, `lint`, `lint-imports`, `typecheck`, `knip`, `fga-test`, `go-fmt`, `operator-check`,
`chart-docs-check`, `openlineage-models-check` and `audit-schema-check`. It changes files: the first step formats them.

After a change to a route, run `make openapi` as well.

One check has no tool behind it that can be complete: a comment says why, and never what it used to be. A script finds the
usual phrases in the lines a change adds, and the rest is for whoever reads it.

Sources: `Makefile`, `prek.toml`, `scripts/comment_history_gate.py`
-->

---

# Which test earns its place

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>keep</td><td>a test that asks the real app something a user would, and reads the answer</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>keep</td><td>a test of one small function, if it has cases that nothing above it reaches</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>delete</td><td>a test of a part that a bigger test already covers</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>delete</td><td>a test that reads the source code or a sentence in it</td></tr>
</table>

**A test has to fail when the thing it is about is broken.** So take the fix out once, and see it go red.

<!--
Two habits keep the number down. A change adds at most one test for each thing it promises, and that test takes the place of
the one that was there. And the commit says how many came and went: the change at the end of this deck says "tests: +18 -8".

A rule about the shape of the code belongs in the linter or in the import rules, where it holds for the next file too.

Sources: `.claude/skills/sjobod-testing/SKILL.md`, `docs/contributions/CONTRIBUTING.md`
-->

---

# Real things in the tests

![w:1040](assets/13-real.svg)

**The app is tested against a real database, real permissions and real tables.** A made-up database agrees with whatever its author believed.

<!--
"Offline" means that no cluster is needed. `make test` first fetches the pinned programs, among
them Postgres 19 and OpenFGA, which needs the network once, and the tests start them; each test gets a database and a store of its own.

The S3 stand-in is moto. The sign-in stand-in signs tokens with a key of its own and publishes it, so the catalog's check of
a signature is the real one.

What the stand-ins cannot show is how a real store behaves under two writers, or a real bus that goes away. That is what the
next slide's lanes are for.

Sources: `conftest.py`, `tests/bus_double.py`, `tests/postgres_server.py`, `.claude/skills/sjobod-testing/SKILL.md`
-->

---

# From your machine to a whole cluster

![w:1040](assets/13-lanes.svg)

**From left to right it gets slower, and closer to a real installation.** A lane is one set of tests with what it needs around it. A mistake should be caught by the first that can.

<!--
The small stacks are Dagger's, one question each: `governance-chain` (sign-in, OpenFGA and the catalog), `nats-auth` (what
each program may send), `rustfs-lifecycle` (tables on a real store), `operator-lane`, `gitops-from-empty`,
`upgrade-from-previous`.

The whole cluster is made for the run with kind, `make e2e-ci`. CI makes two, side by side. One ends with the console in a
browser: two people sign in, and one gives the other a table. On the other a pipeline runs, and then the parts Sjöbod
needs are stopped on purpose, one by one.

At night the finished images are searched for known holes, and one test waits a quarter of an hour for an old version to
expire. A restore from a backup is tried then too, and on a push that touches it.

Sources: `.github/workflows/ci.yml`, `.claude/skills/sjobod-testing/references/lanes.md`, `scripts/e2e_stack.sh`
-->

---

# Decisions are kept

<p class="filename">docs/adr/0201, shortened</p>

```text
# 0201. The console holds its API client and graph views (2026-11-11)

Status: accepted, amended by ADR 0223

Context       A frontend package with one consumer costs a manifest that drifts …
              and, where it has a build step, a build that every gate pays for.
Decision      Code with one consumer lives in that consumer. …
Consequences  Nothing builds before the console's check, test, dev server or image build.
              A client's own frontend takes its own copy of the API client.
Considered    A package per concern: one consumer each, a manifest each, …
```

**Why something is as it is stands in a file, with what was turned down.** So the next person can disagree with the reason, and need not guess it.

<!--
Quoted from the file; the headings are set beside the text here, and … marks what is left out.

An ADR is a record of one decision. A new decision is a new file with the next number. One that a later decision changes is
corrected and says so, and one that is replaced is deleted, with a row left in the index that says where it can still be
read.

Every deck in this series names the ones it stands on, in its notes.

Sources: `docs/adr/README.md`, `docs/adr/0201-the-console-holds-its-api-client-and-graph-views.md`
-->

---

# A release

![w:1040](assets/13-release.svg)

**What was scanned is what is signed, and what the chart installs.** An image is named by a checksum of its content, so nobody can swap it under the same name.

<!--
The images are the catalog's, the console's and the operator's; the charts are the product, the operator and the operator's
resource definitions. Each image is built for two kinds of processor, amd64 and arm64.

A scan refuses the release when an image has a serious known hole and a fixed version exists. One without a fix does not
stop it.

Between the scan and the signature only that checksum is passed on, never a tag, because a tag can be moved.

Signing uses a certificate that GitHub's own identity for the run is traded for. It lives for minutes. Anybody can check it
with `cosign verify`. A list of what is inside each image is signed the same way.

`dagger call release-dry-run` goes through all of it and publishes nothing.

Sources: `.github/workflows/release.yml`, `.dagger/release.go`, `scripts/commit_passed_ci.sh`, `docs/architecture/deployment.md`
-->

---

# Where does my change go?

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-door-open.svg" alt=""></td><td>only the catalog needs it</td><td><code>services/catalog</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>both services need it</td><td><code>packages/lakehouse</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-layout-dashboard.svg" alt=""></td><td>a page</td><td><code>frontend/console</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-sparkles.svg" alt=""></td><td>how a button looks</td><td>the <code>ui</code> repository, then move the line</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>something git should declare</td><td><code>operator/</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-file-text.svg" alt=""></td><td>a setting</td><td><code>chart/values.yaml</code>, with a line that says what it does</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-workflow.svg" alt=""></td><td>it moves or makes data</td><td>your own repository</td></tr>
</table>

**Code lives with the one who uses it, until two do.** What moves or makes data is a client, and a client lives outside.

<!--
A change to what somebody sees or does brings its page of the documentation along, in the same commit. The table in
`docs/contributions/CONTRIBUTING.md` says which page.

A first question for anything in a shared part: would this be right for sound as well as for pictures? If not, it belongs to
the pipeline that needs it.

Sources: `docs/architecture/layout.md`, `docs/contributions/CONTRIBUTING.md`, `.claude/skills/sjobod-architecture/SKILL.md`
-->

---

# Follow one change

![w:1000](assets/13-follow.svg)

**A person given one table was told there was no such project.** One commit put that right in all three languages, with its page and its reason.

<!--
A real commit, `089581d` of 2026-12-26: "a grant shows the project and who wrote its tables". The numbers are from its
message and from the one that put it on the development installation, `a6971c8`, twelve minutes later.

It changed 159 files. The rules are `model.fga`; the operator's Go client changed only because the document did. A database
migration, number 49, came along, and a step that brings what OpenFGA already holds up to date.

The whole cluster was tried twice: once upgraded from the version before, and once taken down and started again on its old
disks.

The last step is part of the work. A change is done when somebody has seen it run, not when it is merged.

Sources: `docs/adr/0240-a-grant-shows-its-holder-the-project-around-it-and-who-wrote-its-tables.md`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/getting-started/console.md`, `deploy/values-live-pins.yaml`
-->

---

# What this does not give you

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-layout-dashboard.svg" alt=""></td><td>A console for a phone</td><td>The pages are designed and tested for a desktop's width, from 1280 pixels.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-rss.svg" alt=""></td><td>News of what others did</td><td>The bell lists what you changed in this tab. Telling people is for a program you add, which reads the events.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>A library to build on</td><td>A client gets the doors, the events and the document. It writes its own client, or generates one.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>Proof for your store</td><td>The lanes run on RustFS. How another S3 store behaves is seen only where you install it.</td></tr>
</table>

**A green check says that what we thought of still holds.** It says nothing about what nobody has thought of yet.

<!--
The bell's list is kept in the tab, at most 100 entries and none older than a day, and is emptied when you sign out.

The catalog tries a store when a warehouse is made on it, and refuses one that does not keep the rule its commits stand on.
That is a check of the store at one moment, and no test of everything else.

Sources: `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`, `.claude/skills/sjobod-frontend/SKILL.md`, `.dagger/storage.go`
-->

---

<!-- _class: lead -->

# Any questions?
