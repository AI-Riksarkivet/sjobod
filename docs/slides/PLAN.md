# The decks on how Sjöbod works

Thirteen decks cover every part of Sjöbod, from what it is to how it is released. They follow the shape of the decks in
[htrflow-batch](https://github.com/AI-Riksarkivet/htrflow-batch/tree/main/docs/slides): Marp Markdown, one claim and one
picture per slide, and the depth in the speaker notes. Deck 1 stands alone; every other deck assumes only deck 1, plus what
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

A deck has 18 to 30 slides, each readable in seconds, and takes 30 to 45 minutes. What a deck covers, slide by slide, is the
deck itself; its notes name its sources.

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

## The style

How a slide is made, which picture shows which mechanism, and why: the skill `.claude/skills/sjobod-presentations/`. What
follows is what holds for this series besides.

| Rule | How |
| --- | --- |
| For engineers | The mechanism itself is drawn, and its labels are the names in the code: functions, columns, headers, settings, answers |
| Failure is part of the mechanism | What happens if the process dies here, if two do it at once, if the other side does not answer. These are the slides worth most |
| Why, and why not | In the notes: what a choice cost, what was measured, and the obvious alternative that was turned down |
| A term is explained where it first appears | No glossary slide. Terms and their wording come from `CONTEXT.md` |
| Real values | Answers, rows and numbers are captured from a running stack, never invented. The first note of a deck says when and from what |
| Say what it does not do | Each deck states its limits on a slide, not only in the notes |

**The skeleton:** a cover; the whole in one picture; the mechanism, with its races and failures; the limits; questions. Deck 5 is
the model for the others.

**One example runs through the series**, so that a listener meets the same table thirteen times: project `research`,
warehouse `research`, table `research$bronze$recordings`, and `research$silver$segments` derived from it by a job of the
user's. It is audio on purpose, and one slide in deck 1 swaps it for images to show that nothing else changes.

**The people** are the same too. Alice may. Bob may not, or comes second. Mallory means harm, and Erin is new. Deck 6 has two more,
Harry who is a second admin and Frank who holds `manage_grants`, and Carol is in the console's pictures.

**The theme** is called `sjobod` and carries Sjöbod's own mark (`docs/assets/sjobod.svg`), with no crest and no unit in the
footer. This repository names no institution, and `scripts/refused_names.py` fails a file that does.

## How the decks are built and kept true

**Files**

```text
docs/slides/
  01-a-governed-lakehouse.md … 13-the-console-and-the-code.md
  theme/             the stylesheet and its fonts
  diagrams/          the drawing kit, its icons, and one Python file per deck
  build.py           draws, checks what a slide holds, and lays each deck out beside its files
  overflow.js        finds what does not fit a slide
docs/presentations.md      the index: deck, what it covers, slides, PDF
scripts/slides_preview.sh  one deck, checked and pictured in a few seconds
```

**Build.** `dagger call slides` renders HTML and PDF, and `dagger call docs` puts them in the site at `site/slides/` in place of
their sources. A deck that does not build fails the site as a page does.

**Diagrams are code.** The kit, `diagrams/svgkit.py`, draws things as what they are: sheets, buckets, disks, envelopes, people,
rows. The build draws them, so none is committed and none can be older than its code.

**What the build refuses:**

1. A deck that names a file or a source that does not exist.
2. A slide with more than 60 words, 14 words in its title, 10 lines of code or 6 table rows, or with no `Sources:` in its notes.
3. A deck where fewer than four slides in five show a picture.
4. A drawing with text that is too small, does not fit its shape or touches other text, or with a line through text.
5. A slide whose content does not fit, measured in the browser.
6. A picture of the console from anywhere but `docs/assets/console/`, which `make docs-pictures` writes.

Captured answers cannot be checked that way: the first note of a deck says when and from what they were taken.

**Numbers go stale first.** Counts, timings and limits stand in the notes with their source beside them, and on a slide only
where the number is the claim.

**Decks change with the code.** A change to a part updates its deck in the same commit (`docs/contributions/CONTRIBUTING.md`
§ Documentation). A search for a changed file's name in `docs/slides/` finds the slides about it, since the notes name their
sources.
