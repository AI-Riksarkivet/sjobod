# Plan: a series of decks on how Sjöbod works

Status: a plan. No deck is written yet.

Thirteen decks cover every part of Sjöbod, from what it is to how it is released. They follow the shape of the decks in
[htrflow-batch](https://github.com/AI-Riksarkivet/htrflow-batch/tree/main/docs/slides): Marp Markdown, one idea per slide,
drawn diagrams, and the depth in the speaker notes. Deck 1 stands alone; every other deck assumes only deck 1, plus what
its row in the table names.

## The series

| # | Deck | The one claim it proves | For | Needs | Slides |
| --- | --- | --- | --- | --- | --- |
| 1 | **Sjöbod: a governed lakehouse** | Bring any compute; the catalog decides, records and announces every write | Everyone | none | 28 |
| 2 | **Bring your own pipeline** | A pipeline is an ordinary client: read, write, name the run, follow the feed | Pipeline authors | 1 | 22 |
| 3 | **Lance, underneath** | A table is files, and one put-if-absent is the commit | Pipeline authors, contributors | 1 | 24 |
| 4 | **The catalog: one door to every table** | A stock Lance client works, and it never gets past the catalog | Contributors, platform | 3 | 24 |
| 5 | **A write, end to end** | What is refused is refused before the commit; what is committed is always announced | Contributors, data owners | 3, 4 | 23 |
| 6 | **Who may do what** | Every request is checked, every grant is a relationship, and no answer means no | Platform, data owners | 1 | 24 |
| 7 | **Provenance and events** | The commit, its provenance and its event cannot disagree for long | Pipeline authors, data owners | 5 | 22 |
| 8 | **How a table ages** | Sjöbod decides what is due and cleans up; your compute does the heavy jobs | Platform, pipeline authors | 3 | 23 |
| 9 | **Erasing a person** | An erasure is finished when the bytes say so, not when a job says so | Data owners, legal, contributors | 3, 7, 8 | 20 |
| 10 | **The catalog's records** | One SQL statement is the judgement, and a stopped request leaves a step somebody finishes | Contributors, platform | 4, 5 | 22 |
| 11 | **Installed from git** | The estate is what git declares, and no pod holds a long-lived secret | Platform | 1, 6 | 26 |
| 12 | **When things break** | Each dependency can disappear; writes stop or wait, and nothing committed is lost | Platform, on call | 5, 8, 11 | 22 |
| 13 | **The console and the code** | Three planes, one library, one build, and gates that keep them that way | Contributors | 1 | 25 |

That is about 305 slides, at 40 to 60 minutes a deck. A closing deck, **A possible future**, is listed at the end and is
not counted.

**Four tracks**, for people who will not sit through all of it:

- **I write pipelines:** 1, 2, 3, 7, 8
- **I run the platform:** 1, 6, 11, 12, then 10
- **I answer for the data:** 1, 5, 6, 7, 9
- **I will change the code:** all, in order

## The style, as rules

| Rule | How |
| --- | --- |
| One idea per slide | A short title, one visual, a **bold claim**, then one to three plain sentences |
| Depth in the notes | Exceptions, limits, "why not the obvious other way" and what to say aloud go in an HTML comment under the slide |
| A term is explained where it first appears | No glossary slide. Terms and their wording come from `CONTEXT.md` |
| Drawn, not described | At least half the slides carry a diagram; the rest a real config, a request and its answer, a table or a picture of the console |
| Ours and theirs look different | One colour marks what Sjöbod is, another what it stands on |
| Real values | Requests, refusals and logs are captured from a running stack, never invented |
| Every tool gets the same slide | *Here it …* / *It can also …* / *Why this one* |
| Say what it does not do | Each deck states its limits on a slide, not only in the notes |

**Every deck has the same skeleton:** a cover; the problem without this part; the picture of the whole with this deck's
part lit; the mechanism, step by step; *without it / with it*; *where the state lives, and what is lost if it goes*;
**Follow one …**, a real run from start to end; the limits; questions.

**One example runs through the series**, so that a listener meets the same table thirteen times: project `research`,
warehouse `research`, table `research$bronze$recordings`, and `research$silver$segments` derived from it by a job of the
user's. It is audio on purpose, and one slide in deck 1 swaps it for images to show that nothing else changes.

**Two things differ from htrflow-batch:** the theme is called `sjobod` and carries Sjöbod's own mark
(`docs/assets/sjobod.svg`), with no crest and no unit in the footer. This repository names no institution, and
`scripts/the_repository_names_no_institution.py` fails a file that does. Layout, typography, the magenta and the diagram
style stay the same.

## The decks, slide by slide

Visuals: **D** drawn diagram, **S** sequence diagram, **C** code, config or a captured answer, **T** table, **P** picture of
the console. The cover and the closing question slide are left out of the lists and counted in the totals above.

### 1. Sjöbod: a governed lakehouse

Sources: `README.md`, `docs/architecture/index.md`, `docs/FLOW.md`, `docs/getting-started/`, ADR 0154, 0155, 0193.

1. **A folder of files is not a table everyone can trust** (D): who wrote it, from what, and who may read it?
2. **From a bucket to a governed table** (T): the same questions, before and after
3. **What Sjöbod is, in one sentence** (D): any pipeline, on any compute, reads and writes through one catalog
4. **What it is not** (T): no ingest, no scheduler, no engine, no training. Those are yours
5. **Any modality** (D): sound, image, text, vectors. Swap the example and no shared part changes
6. **The rough architecture** (D): clients, the catalog, the store, and what stands around them
7. **What it is made of: ours** (D): catalog, maintenance, console, operator
8. **What it stands on** (D): S3, Postgres, OpenFGA, OIDC, NATS JetStream, OpenBao or Vault, OpenTelemetry, Gateway API
9. **Four facts decide every design** (T): GitOps, cloud native, Lance's own primitives, zero trust
10. **Lance: the table** (T, tool slide): versions, vectors and large objects in one format
11. **The catalog: the door** (D): bytes go straight to the store, decisions go through the catalog
12. **Project, warehouse, namespace, table** (D): people and policy above, storage and names below
13. **Sign in once** (S): the identity provider says who; Sjöbod never stores a password
14. **OpenFGA: who may do what** (T, tool slide)
15. **A credential for one table, for 15 minutes** (S): what the client actually receives
16. **A write names its run and its inputs** (C)
17. **Lineage comes for free** (P: `lineage.webp`)
18. **The commit feed: your pipeline's trigger** (D)
19. **Postgres: the catalog's records** (T, tool slide)
20. **NATS JetStream: the events inside** (T, tool slide)
21. **Maintenance: small files, old versions, trash** (D)
22. **The operator: tenants from git** (C: a `LakehouseProject` and its `LakehouseWarehouse`)
23. **The console** (P: `home.webp`, `table.webp`)
24. **Where the state lives** (T): what holds it, and what is lost if it goes
25. **Follow one table, bronze to silver** (S): sign in, create, write, read the feed, derive, see the lineage
26. **Where to go next** (T): the four tracks

### 2. Bring your own pipeline

Sources: `docs/getting-started/python.md`, `docs/WRITE-GOVERNANCE.md`, `docs/COMMIT-EVENTS.md`, `docs/DUCKDB.md`,
`docs/MAINTENANCE-JOBS.md`, `tests/e2e-py/test_a_bring_your_own_pipeline_runs_end_to_end.py`.

1. **Your pipeline stays yours** (D): any language, scheduler or engine; Sjöbod sees a client
2. **Connect** (C + P: `connect.webp`): one address, one token
3. **Two ways to read and write** (D): through a door, or straight at the store with a vended credential
4. **Which one to use** (T): size of the data, the engine, what each refuses
5. **Create a table with a stock client** (C)
6. **Append, merge, update, delete** (C): the same four verbs at the doors
7. **Name the run** (C): three headers, or three transaction properties
8. **Name the inputs** (C): table and version, which is what makes lineage exact
9. **What a refusal looks like** (C): a status, a code and a sentence that says what to do
10. **Send it again safely** (S): the idempotency key, and what a retry gets back
11. **When two writers meet** (S): which conflict to retry, which to rebuild
12. **Many workers, one commit** (D): workers write fragments, one coordinator commits
13. **Large objects in blob columns** (D): read the row without its bytes
14. **Follow the feed instead of polling tables** (C): cursor in, events and the next cursor out
15. **The same event twice is normal** (S): settle on the event's identity
16. **Vet, then tag** (C): readers open the tag while new versions land
17. **Promise your columns: the data contract** (C)
18. **Run what is due** (D): the list says what, your compute does it
19. **DuckDB** (T): what works today, and what is not proven against the current table format
20. **Follow one pipeline run** (S): the end-to-end test, told as a story

### 3. Lance, underneath

Sources: `lance_docs/lance/format/table/`, `lance_docs/lance/guide/`, `lance_docs/PROVENANCE.md`, `docs/lance/index.md`,
`packages/lakehouse/src/lakehouse/lancekit/`. Each claim about behaviour cites these or is measured on the pinned pylance.

1. **Why not Parquet in folders** (T): random access, vectors, large objects, versions
2. **A table is a directory** (D): `data`, `_versions`, `_transactions`, `_deletions`, `_indices`, `_refs`
3. **A fragment** (D): one slice of rows, one or more data files
4. **The manifest is the table** (D): one file lists everything a version contains
5. **A commit is one put-if-absent** (S): two writers, one winner, no lock server
6. **That is why a commit needs no database** (D): the pointer lives in the store
7. **Nothing is changed in place** (D): old versions stay readable until they are reclaimed
8. **Deletes are marks** (D): a deletion file, not a rewrite
9. **The transaction says what was meant** (T): append, delete, update, rewrite, and so on
10. **Three kinds of conflict** (T): rebase, retry, refuse
11. **Add a column without rewriting the others** (D)
12. **Row ids that survive compaction** (D): stable ids, chosen at create and never later
13. **What changed since version 7** (C): created and updated versions per row
14. **Scalar indexes** (T): which question each kind answers
15. **Vector and text search** (D): where the index files sit, and which rows they cover
16. **Blobs** (D): large values beside the rows
17. **Tags and branches** (D): names for versions, and a line of work beside main
18. **A clone shares the bytes** (D): base paths, and why the source must be held
19. **Feature flags** (T): how an old reader knows to refuse
20. **The trap: mixed file versions** (D): how flag 256 is stamped, who can no longer open the table, and who refuses it
21. **Create with 2.2 and stable row ids** (C): the two choices that cannot be made later
22. **Follow one table through five versions** (D): the directory after each step, listed for real

### 4. The catalog: one door to every table

Sources: `docs/architecture/catalog.md`, `docs/API.md`, `docs/catalog-openapi.json`, `lance_docs/ns_catalog/spec.yaml`,
`services/catalog/src/catalog/core/vending.py`, ADR 0107, 0157, 0170, 0173, 0206, 0239.

1. **What a catalog adds to a directory** (T)
2. **Lance Namespace: a shared contract** (D): 54 operations any Lance client may know
3. **Two families of doors** (T): `/v1` is the spec's, `/management/v1` is Sjöbod's
4. **Why it was built and not bought** (T): the options weighed, and the reason (ADR 0107)
5. **The life of a request** (S): who are you, may you, do it, record the grant
6. **Errors a program can act on** (C): status, code, problem body
7. **A name's first part is its warehouse** (D)
8. **A table is an id, not a path** (D): the uuid the catalog mints
9. **A rename moves a pointer** (S): no byte is copied, and grants stay
10. **One place, one table** (D): no location may hold or sit inside another
11. **Lance only** (T): why one closed format makes the rest possible
12. **How a stock client commits** (S): it stages, the catalog judges and finalizes
13. **Why the client may not finish by itself** (C): the credential's own deny on final manifests
14. **A credential, minted** (S): the pod's token, the store's STS, one table, 900 seconds
15. **Read, write, maintain** (T): what each kind may do to which files
16. **The catalog holds no store key** (D): what a stolen pod can and cannot reach
17. **When no credential is given** (D): classified columns, and stores without STS
18. **Two Deployments, one image** (D): row work cannot starve the permission checks
19. **How large may one request be** (T): the memory rules, and what a refusal tells you
20. **The same write sent twice** (S): idempotency keys, kept a day
21. **Stateless replicas** (T): what is cached, and what is never
22. **Follow one `write_dataset`** (S): every request a stock client makes, captured

### 5. A write, end to end

Sources: `docs/FLOW.md`, `docs/WRITE-GOVERNANCE.md`, `docs/DATA-CONTRACT.md`,
`services/catalog/src/catalog/core/write_judge.py`, ADR 0156, 0176, 0177, 0186, 0205, 0211, 0212.

1. **Three promises about a write** (T): judged before, atomic at, announced after
2. **The whole path in one picture** (D): the map the next slides walk
3. **Judge first: may you, then is it allowed here** (S)
4. **The run rule** (C): `sjobod.requires_run`, declared on a namespace, binding all beneath
5. **What it refuses, and why** (T): the doors that cannot name a run
6. **Where the run is written** (C): inside the commit itself, so it cannot be lost
7. **Names nobody else may use** (C): the reserved `sjobod.` keys
8. **A data contract** (C): columns a reader may rely on
9. **Checked on every commit** (S): additive passes, breaking is refused
10. **No promise nobody keeps** (T): why quality rules and SLAs are refused, not ignored
11. **Labels describe; they authorize nothing** (P + T)
12. **The gap every event system has** (S): committed, then the process dies
13. **The commit is the outbox** (S): the event can always be derived from the table
14. **Announcements are filed before the change** (S)
15. **One event, one id, however often it is made** (D): derived ids
16. **Losing a race politely** (S): the loser gets a turn instead of starving
17. **The fence around history** (D): reclaiming and tagging do not overlap
18. **Files are remembered as they were committed** (D): an overwrite in place is found
19. **Who finishes what a dead request began** (T): the catalog's timers, one row each
20. **Kill it anywhere** (D): the path again, with what happens after a crash at each step
21. **Follow one append** (C): request, manifest, rows, event, all captured from one run

### 6. Who may do what

Sources: `docs/AUTHZ.md`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, ADR 0148, 0206, 0240, 0211.

1. **Two questions, kept apart** (D): who are you, and may you
2. **OIDC in one slide** (S): a signed token, checked against published keys
3. **A person and a program sign in the same way** (T)
4. **A principal** (C): provider and subject, never an e-mail address
5. **Permissions as relationships** (D): why a graph and not a role table
6. **The model** (D): project, warehouse, namespace, table, role
7. **The ladder** (D): owner, modifier, writer, reader, describer; each holds the ones below
8. **The side rungs** (T): creator, registrar, tagger, maintainer, classifier
9. **A grant flows down** (D): from a project to every table in it
10. **You can see the way to what you hold** (D): why a parent shows its name and nothing else
11. **Roles hold people** (D): one grant, many members
12. **A grant that ends by itself** (C)
13. **Who may give access** (T): managed access, and passing on what you hold
14. **The code only asks `can_…`** (C): the model decides what that means
15. **A list is a permission question too** (S): filtered, not hidden in the page
16. **No answer means no** (S): OpenFGA away gives 503, never an open door
17. **From a permission to a credential** (D): the rung decides the vend's tier
18. **Classified columns** (D): what is withheld, and what classification does not promise
19. **Every decision leaves a record** (C): one audit line, field by field
20. **Why was I refused?** (P: `access.webp`): asking the decision door
21. **The console hides; the catalog refuses** (T): three layers, only one is security
22. **Follow one grant** (S): given, used, expired, and its audit trail

### 7. Provenance and events

Sources: `docs/LINEAGE.md`, `docs/COMMIT-EVENTS.md`, ADR 0177, 0191, 0193, 0207, 0231, 0233.

1. **"Where did this row set come from?"** (P: `lineage.webp`)
2. **Provenance is written with the commit** (S): rows, not a later guess
3. **What a commit leaves behind** (D): run, inputs, outputs, versions
4. **Up and down the graph** (C): two doors, bounded depth
5. **A table you may not see** (D): the graph says something is hidden, not what
6. **Why there is no lineage service** (T): what one database transaction gives instead
7. **The commit feed** (C): one call, one cursor
8. **The cursor rule** (S): store it after your work, not before
9. **At least once** (S): what a follower must do to be correct
10. **When the cursor is too old** (S): `reset`, and how to catch up
11. **You only see what you may see** (D)
12. **CloudEvents outside, OpenLineage inside** (C): one real event, annotated
13. **A run and its parent** (D): your scheduler's run appears above the catalog's
14. **The bus is internal** (D): the feed is the contract, the subjects are not
15. **The streams** (T): lineage, control, tasks, and the dead letters
16. **Signed events** (S): Ed25519, published keys, rotation
17. **Telling people is a client's job** (D): and what the event must carry for it
18. **An event that names nobody reaches nobody** (T): decided where it is emitted
19. **Send it to your own graph tool** (D): a follower with an account of its own
20. **Follow one event** (S): commit to row to bus to feed to follower

### 8. How a table ages

Sources: `docs/MAINTENANCE-JOBS.md`, `docs/FLOW.md`, `services/maintenance/`, ADR 0102, 0162, 0184, 0197, 0198, 0229.

1. **Every write leaves something behind** (D): small files, old versions, uncovered rows
2. **What it costs to do nothing** (T): measured on one table, before and after
3. **Two kinds of work** (D): cleaning is Sjöbod's, rebuilding is yours
4. **Why the lakehouse builds nothing** (T): memory, engines and whose compute it is
5. **A commit starts it** (S): a task per table, a pass a few minutes later
6. **One queue, one table at a time** (D)
7. **What one pass does** (S)
8. **What is due, and why** (C): one entry from the due list
9. **The order matters** (S): index, compact, index
10. **Run it on your own compute** (C)
11. **Policies** (T): what an owner may set, and where it inherits from
12. **Reclaiming old versions** (D): what is kept, and what a tag protects
13. **One reclaimer** (D): why Lance's own auto-cleanup is off
14. **A drop is not the end** (S): trash, undrop, deadline, purge
15. **A deleted branch waits too** (D)
16. **Clones hold their source** (D): by a tag nobody else may delete
17. **Files no version names** (D): the orphan check, and why it waits before deleting
18. **Files changed behind our back** (D): found on the next pass, and it pages
19. **Maintenance has no key either** (S): every pass runs under a vend
20. **The hourly audit and the daily scan** (T): what a missed event costs
21. **Follow one table for a week** (D): file count, versions and coverage over time

### 9. Erasing a person

Sources: ADR 0100, 0138, 0163, 0178, `docs/FLOW.md`, `tests/e2e-py/test_an_erasure_is_rewritten_by_a_bring_your_own_job.py`.
Legal wording is checked by somebody who may give it before this deck is shown.

1. **"Delete me" meets a format that never overwrites** (D)
2. **Where one row can live** (D): files, old versions, branches, tags, clones, indexes, derived tables
3. **A delete is not an erasure** (T)
4. **An erasure is an obligation** (C): who, which rows, by when. A record, not a job
5. **We do not store what we were asked to forget** (C): only a digest of the condition
6. **The clock** (D): thirty days, and what happens as it runs out
7. **Your job rewrites, the catalog verifies** (S)
8. **Verified on bytes** (D): heads, deletion files, index segments
9. **What "not yet" looks like** (C): the answer names what is left
10. **Tables made from it** (D): lineage finds them, and each needs its own obligation
11. **Held until the last one is done** (S)
12. **A branch in the way** (S): notice first, then it is moved
13. **Trash, clones and hidden branches** (T): how each is dealt with
14. **What stays outside our reach** (T): backups, object versions, copies a reader made
15. **What is kept as proof** (T): and for how long
16. **Who may ask, who may see** (T)
17. **Where the state lives** (T)
18. **Follow one erasure** (S): two tables, one branch, from request to released

### 10. The catalog's records

Sources: ADR 0230, 0231, 0205, `docs/OPERATORS.md` § 9, `services/catalog/src/catalog/migrations/`,
`packages/lakehouse/src/lakehouse/records/`.

1. **What the store cannot keep** (T): names, owners, promises, deadlines
2. **Two sources of truth, one line between them** (D): the manifest owns the data, Postgres owns the governance
3. **The tables on one page** (D): grouped by what they are about
4. **One row per governed object** (D): location, protection, trash and owed step together
5. **One statement is the judgement** (C): check and change in a single SQL statement
6. **Why not check, then write** (S): the race it removes
7. **A constraint is the last word** (C): two tables in one place cannot be stored
8. **A step in three systems** (S): Postgres, the store, OpenFGA, and no shared transaction
9. **The owed step** (S): write down what is left before doing it
10. **The timer finishes it** (S): and why running it twice is harmless
11. **Events owed to the bus** (D): the row is written with the change
12. **One replica runs a timer** (S)
13. **Three roles that cannot log in** (D): migrator, catalog, maintenance
14. **A database login that expires** (S): issued by the secret store, replaced while serving
15. **What maintenance may touch** (T): table by table
16. **Migrations** (S): every pending revision in one transaction, behind a lock
17. **The floor** (D): which images a schema still serves, and who refuses to start
18. **Pools and replicas** (T): how many connections an estate needs
19. **What is lost with the database, and what is not** (T)
20. **Follow one drop** (C): each row before, during, after a crash, and after the timer

### 11. Installed from git

Sources: `docs/architecture/deployment.md`, `docs/OPERATORS.md`, `chart/README.md`, `docs/runbooks/RUNBOOK-prod-install.md`,
`operator/`, ADR 0153, 0165, 0207, 0228, 0235.

1. **One rule: git is the estate** (D)
2. **What the platform brings, what the chart brings** (D)
3. **Why the chart has no database in it** (T)
4. **The pods** (D): what runs after an install, and what each talks to
5. **The Gateway and the routes** (D): one host, longest prefix wins
6. **The jobs, in order** (S): schema, authorization model, streams, retirement
7. **Values on one page** (C): the ones an operator must choose
8. **Refused at render** (C): a wrong value fails before the cluster sees it
9. **The estate's own grants** (S): declared in the chart, converged every minute
10. **Why tenants are not in the chart** (T)
11. **The operator** (D): Go, four kinds of resource
12. **A tenant in two files** (C)
13. **Reconcile** (S): read, compare, change through the catalog's own doors
14. **Status you can read** (C): `Ready`, `Drifted`, `CatalogAnswered`
15. **Adopt and retain** (T): taking over what exists, leaving what matters
16. **Which namespace may declare what** (C)
17. **Every pod has a name, not a password** (D): projected ServiceAccount tokens
18. **To the store, the secret store, the database, the bus** (S): the same token idea four times
19. **A bus session per pod** (S)
20. **The network says no by default** (D)
21. **An upgrade** (S): migrate, roll, and what refuses to start
22. **Argo CD** (C): the Application, and what drift looks like
23. **The same on a laptop** (D): k3s and the fixtures, and what is only for development
24. **Follow one install from empty** (S): `scripts/gitops_from_empty.sh`

### 12. When things break

Sources: `docs/RESILIENCE.md`, `docs/DURABILITY.md`, `docs/runbooks/`, `deploy/alerting/rules.yml`, `tests/e2e-py/chaos.py`,
`tests/e2e-py/test_object_store_cas_e2e.py`, `docs/load/`, ADR 0203, 0215.

1. **What must never happen** (T): lost commits, half writes, an open door
2. **Which way each part fails** (T): stop, wait, or carry on
3. **Take away the store** (S), and the measured time back
4. **Take away OpenFGA** (S), likewise
5. **Take away the bus** (S): commits go on, events wait
6. **Take away sign-in, then the secret store** (S)
7. **Kill the catalog in the middle** (S)
8. **The drills as one table** (T): what was cut, what a caller saw, time to recover
9. **Many writers, one table** (T): the compare-and-swap test and its count
10. **A pod that tells the truth** (S): ready, live, draining
11. **A loop that dies takes its process with it** (S): why that is the safe choice
12. **Every request gets an answer** (S): one deadline, and why the work behind it is not cancelled
13. **Saying no under load** (C): 429 with a time, and nothing changed
14. **Telemetry goes to the platform** (D): sent as the pod itself, with no key
15. **Which question goes where** (T): logs, traces, figures, audit
16. **Alerts** (C): one rule, its test, and the page it leads to
17. **A page at night** (S): from the alert to the runbook to the fix
18. **Backup: one point in time** (S): the read-only window
19. **What is not proven** (T): no stated recovery targets, and no drilled point-in-time restore
20. **Follow one bad day** (S): a drill replayed from its own telemetry

### 13. The console and the code

Sources: `docs/getting-started/console.md`, `docs/architecture/layout.md`, `docs/contributions/CONTRIBUTING.md`,
`.dagger/`, `.github/workflows/`, ADR 0193, 0195, 0200, 0201, 0223, 0224.

1. **An app with no server** (D): the browser calls the same doors your code does
2. **Sign in from a browser** (S): PKCE, and tokens only in memory
3. **Built once, configured at boot** (C): `/config.json`
4. **A strict content policy** (C): and what it rules out
5. **A tour** (P: `project.webp`, `table.webp`, `versions.webp`)
6. **The workbench** (P: `workbench.webp`)
7. **The design system lives elsewhere** (D): pinned to a commit
8. **The pictures in the docs are made, not taken** (S)
9. **Three planes** (D): Python, Svelte, Go, and nothing shared but contracts
10. **The contract between them** (D): OpenAPI out, three clients in
11. **Inside the Python plane** (D): one library, two services, one image
12. **One app factory** (D): what every service gets without asking
13. **Who may import whom** (C): a rule the linter keeps
14. **The lakehouse knows no client** (T): the removal test
15. **Dagger builds everything** (D, tool slide)
16. **The gates before a push** (T)
17. **Which test earns its place** (T): integration first, units for pure branches
18. **Real things in tests** (D): a real store, a real OpenFGA, a real bus
19. **Lanes** (D): what runs where, and how long it takes
20. **Decisions are kept** (C): one ADR, read aloud
21. **A release** (S): built, signed, listed, pinned by digest
22. **Where does my change go?** (T): by kind of change
23. **Follow one change** (S): red test, fix, gates, build, deploy, read back

### Later: A possible future

htrflow-batch closes with a deck on what may come next. Sjöbod's would take its slides from `docs/architecture/lakekeeper-comparison.md`
§ What is still open, and from what deck 12 lists as unproven. It says on every slide that nothing in it is built, and it is
written last, if at all.

## How the decks are built and kept true

**Files**

```text
docs/slides/
  01-a-governed-lakehouse.md … 13-the-console-and-the-code.md
  theme/sjobod.css
  assets/            icons with their licences, fonts, captured answers
  diagrams/          the drawing kit, and one Python file per deck
docs/presentations.md   the index: deck, what it covers, slides, PDF
```

**Build.** One Dagger function renders HTML and PDF, and `dagger call docs` puts them in the site at `site/slides/`. No
host script. The site's build must leave `docs/slides/` out of its own pages, since it would otherwise publish each source as
one long page. CI runs the same function, so a deck that does not build fails like a page does.

**Diagrams are code.** A small kit draws SVG cards, arrows and groups on one grid, and refuses text that does not fit its
card. The parts of the system are defined once and shared, so a renamed component changes in every deck.

**Five checks**, all in the same build:

1. Every file a deck names exists.
2. Every diagram regenerates to the bytes that are committed.
3. No text overflows its slide, measured in the browser.
4. Pictures of the console come only from `docs/assets/console/`, which `make docs-pictures` writes.
5. Captured answers are marked with the release they were taken from.

**Numbers go stale first.** Counts, timings and limits stand in the notes with their source beside them, and on a slide only
where the number is the point.

**Decks change with the code.** `docs/contributions/CONTRIBUTING.md` § Documentation gets a row per deck, and a change to a
documented part updates its deck in the same commit.

## Order of work

| Step | What | Done when |
| --- | --- | --- |
| 0 | Theme, drawing kit, Dagger function, index page, and three sample slides: a diagram, a sequence, a config | The three build in CI and sit beside htrflow-batch's without looking foreign |
| 1 | **Deck 1**, complete, with notes | Shown once to somebody new to Sjöbod, and corrected after |
| 2 | Decks 3, 4, 5 | The write path is told once, correctly, before others lean on it |
| 3 | Decks 2, 6, 7 | A pipeline author can take their track |
| 4 | Decks 8, 9, 10 | |
| 5 | Decks 11, 12, 13 | The recorded drills and one install from empty are replayed for real values |

Each deck goes through the same loop: re-read its sources, write titles and claims only, agree on those, draw, capture, write
the notes, then have the slides checked claim by claim against the code. The title pass is the cheap place to change one's
mind.

## To decide

1. **Reusing the drawing kit and the theme.** htrflow-batch is EUPL-1.2 and Sjöbod is Apache-2.0. Recommended: the rights
   holder agrees to license `svgkit.py`, `seqkit.py` and the theme's layout under Apache-2.0 too. Otherwise they are written
   again, which adds work to step 0 and changes nothing else in this plan.
2. **Language.** Recommended: English, as this repository's documentation and htrflow-batch's decks are.
3. **How many.** Recommended: approve thirteen, but judge again after deck 1. If fewer are wanted, 9 folds into 8 and 10 into
   5, each losing about half its slides.
