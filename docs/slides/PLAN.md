# The decks on how Sjöbod works

Thirteen decks cover every part of Sjöbod, from what it is to how it is released. They follow the shape of the decks in
[htrflow-batch](https://github.com/AI-Riksarkivet/htrflow-batch/tree/main/docs/slides): Marp Markdown, one idea per slide,
drawn diagrams, and the depth in the speaker notes. Deck 1 stands alone; every other deck assumes only deck 1, plus what
its row in the table names.

## The series

| # | Deck | The one claim it proves | For | Needs |
| --- | --- | --- | --- | --- |
| 1 | **Sjöbod: a governed lakehouse** | Bring any compute; the catalog decides, records and announces every write | Everyone | none |
| 2 | **Bring your own pipeline** | A pipeline is an ordinary client: read, write, name the run, follow the feed | Pipeline authors | 1 |
| 3 | **Lance, underneath** | A table is files, and one conditional write is the commit | Pipeline authors, contributors | 1 |
| 4 | **The catalog: one door to every table** | The ordinary Lance library works, and every commit passes the catalog | Contributors, platform | 3 |
| 5 | **A write, end to end** | A write is judged before it counts and announced after it | Contributors, data owners | 3, 4 |
| 6 | **Who may do what** | Every request is checked first, and every grant is a relationship | Platform, data owners | 1 |
| 7 | **Provenance and events** | The commit, its provenance and its event cannot disagree for long | Pipeline authors, data owners | 5 |
| 8 | **How a table ages** | Sjöbod decides what is due and cleans up; your compute does the heavy jobs | Platform, pipeline authors | 3 |
| 9 | **Erasing a person** | The catalog reads the stored rows itself, and names whatever still holds them | Data owners, legal, contributors | 3, 7, 8 |
| 10 | **The catalog's records** | One SQL statement is the judgement, and a stopped request leaves a step somebody finishes | Contributors, platform | 4, 5 |
| 11 | **Installed from git** | The estate is what git declares, and a pod signs in with its own name | Platform | 1, 6 |
| 12 | **When things break** | Each dependency can disappear; writes stop or wait, and nothing committed is lost | Platform, on call | 5, 8, 11 |
| 13 | **The console and the code** | Three planes, one library, one build, and gates that keep them that way | Contributors | 1 |

A deck has 16 to 22 slides and takes 40 to 60 minutes. What a deck covers, slide by slide, is the deck itself; its notes name
its sources.

**Each mechanism is explained once**, in the deck that owns it. Another deck that needs it says so in half a sentence and names
the deck.

| Deck | Owns |
| --- | --- |
| 1 | what Sjöbod is, the parts, ours and the platform's, one write in outline |
| 2 | the client's code: connecting, naming a run, following the feed, retrying |
| 3 | fragments, manifests, version names, branches, tags, indices, blobs, how Lance rebases |
| 4 | the namespace doors, names and uuids, managed versioning, vended credentials, errors, the two Deployments |
| 5 | the judge, the run rule, the stamped commit, the commit turn, the contract, the reconciler, an event's states |
| 6 | tokens, the OpenFGA model, grants, roles, audit |
| 7 | the event's envelope and signature, the provenance tables, the lineage doors, the feed's cursor |
| 8 | compaction, indices, cleanup, the due list, holds on history, trash, orphans, the drift report |
| 9 | obligations, which rows and versions hold a person, releases |
| 10 | the schema, locks, leases, timers, migrations, idempotency keys, database credentials |
| 11 | the chart, the operator, workload identity, secrets, the network |
| 12 | what each outage does, timeouts, shedding, alerts, recovery |
| 13 | the console, the workspace, the gates, the build |

**Four tracks**, for people who will not sit through all of it:

- **I write pipelines:** 1, 2, 3, 7, 8
- **I run the platform:** 1, 6, 11, 12, then 10
- **I answer for the data:** 1, 5, 6, 7, 9
- **I will change the code:** all, in order

## The style, as rules

| Rule | How |
| --- | --- |
| For engineers | The slide shows the mechanism itself: code, SQL, a request and its answer, a manifest, rows, a state machine, a call sequence, a race on a time axis, a measurement. A sentence about a mechanism does not replace it |
| One idea per slide | A short title, one or two exhibits, a **bold claim** that the exhibit proves, then one to three plain sentences |
| Names are the real ones | Functions, tables, columns, settings, metrics and alerts by the names they have in the code. A line at the bottom left says where to look |
| Why, and why not | A choice comes with what it cost, what was measured, and the obvious alternative that was turned down |
| Failure is part of the mechanism | For each: what happens if the process dies here, if two do it at once, if the other side does not answer |
| Depth in the notes | Exceptions, limits and what to say aloud go in an HTML comment under the slide. The main point never stands only there |
| A term is explained where it first appears | No glossary slide. Terms and their wording come from `CONTEXT.md` |
| Ours and theirs look different | One colour marks what Sjöbod is, another what it stands on |
| Real values | Requests, refusals, rows, traces and logs are captured from a running stack, never invented. Code is the repository's, shortened where … stands |
| Forms vary | No more than two slides in a row of the same form, and at most a third of a deck is tables |
| Say what it does not do | Each deck states its limits on a slide, not only in the notes |

**The skeleton:** a cover with its one claim; the guarantees or questions the deck answers; the mechanism, with its races and
failures; the limits; questions. Deck 5 is the model for the others.

**One example runs through the series**, so that a listener meets the same table thirteen times: project `research`,
warehouse `research`, table `research$bronze$recordings`, and `research$silver$segments` derived from it by a job of the
user's. It is audio on purpose, and one slide in deck 1 swaps it for images to show that nothing else changes.

**Two things differ from htrflow-batch:** the theme is called `sjobod` and carries Sjöbod's own mark
(`docs/assets/sjobod.svg`), with no crest and no unit in the footer. This repository names no institution, and
`scripts/the_repository_names_no_institution.py` fails a file that does. Layout, typography, the magenta and the diagram
style stay the same.

## How the decks are built and kept true

**Files**

```text
docs/slides/
  01-a-governed-lakehouse.md … 13-the-console-and-the-code.md
  theme/             the stylesheet and its fonts
  diagrams/          the drawing kit, its icons, and one Python file per deck
  build.py           draws, and lays each deck out beside its files
  overflow.js        finds what does not fit a slide
docs/presentations.md   the index: deck, what it covers, slides, PDF
```

**Build.** `dagger call slides` renders HTML and PDF, and `dagger call docs` puts them in the site at `site/slides/` in place of
their sources. A deck that does not build fails the site as a page does.

**Diagrams are code.** A small kit draws cards and arrows, call sequences, states, time axes and bars as SVG, and refuses text that does not fit its
card. The build draws them, so none is committed and none can be older than its code.

**What the build refuses:**

1. A deck that names a file or a source that does not exist.
2. A diagram whose text does not fit its card.
3. A slide whose content does not fit or runs into its source line, measured in the browser.
4. A picture of the console from anywhere but `docs/assets/console/`, which `make docs-pictures` writes.

Captured answers cannot be checked that way: the first note of a deck says when and from what they were taken.

**Numbers go stale first.** Counts, timings and limits stand in the notes with their source beside them, and on a slide only
where the number is the point.

**Decks change with the code.** A change to a part updates its deck in the same commit (`docs/contributions/CONTRIBUTING.md`
§ Documentation). A search for a changed file's name in `docs/slides/` finds the slides about it, since the notes name their
sources.
