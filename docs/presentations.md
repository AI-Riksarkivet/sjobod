---
title: Presentations
description: "Decks on how Sjöbod works, to present or to read."
---

# Presentations

A deck opens in the browser as a presentation: the arrow keys move, ++f++ fills the screen and ++p++ opens the speaker's
notes, which hold the exceptions and the reasons. The PDF is for reading.

The first deck stands alone. Each of the others opens one part, and assumes that you have seen the first.

| | Deck | What it covers | Open |
| --- | --- | --- | --- |
| 1 | **Sjöbod: a governed lakehouse** | The whole in one sitting: what Sjöbod is and is not, its four parts and what they stand on, names, signing in, rights, keys that expire, lineage, the commit feed, upkeep, and one table followed from its first row to what was made from it | [slides](slides/01-a-governed-lakehouse.html) · [PDF](slides/01-a-governed-lakehouse.pdf) |
| 2 | **Bring your own pipeline** | Connecting, the two ways to write, naming a run and its inputs, refusals, safe retries, many workers, blobs, following the feed, tags, data contracts and DuckDB | [slides](slides/02-bring-your-own-pipeline.html) · [PDF](slides/02-bring-your-own-pipeline.pdf) |
| 3 | **Lance, underneath** | The files of a table: fragments, manifests, how a commit wins, conflicts, row ids, indexes, blobs, branches, clones, and the flag that locks older libraries out | [slides](slides/03-lance-underneath.html) · [PDF](slides/03-lance-underneath.pdf) |
| 4 | **The catalog: one door to every table** | Lance Namespace, the life of a request, names and ids, how an ordinary Lance client commits, how a key is made and what it cannot do, limits, and every request one `write_dataset` sends | [slides](slides/04-the-catalog-one-door-to-every-table.html) · [PDF](slides/04-the-catalog-one-door-to-every-table.pdf) |
| 5 | **A write, end to end** | The run rule, reserved names, data contracts, labels, how a commit gets announced when the process dies, races, and one append followed into every place it leaves a trace | [slides](slides/05-a-write-end-to-end.html) · [PDF](slides/05-a-write-end-to-end.pdf) |
| 6 | **Who may do what** | Identity and permission, the model and its ladder, how a grant flows down, grants that end, filtered lists, classified columns, the audit record, and one grant followed until it expires | [slides](slides/06-who-may-do-what.html) · [PDF](slides/06-who-may-do-what.pdf) |
| 7 | **Provenance and events** | What a commit records, the graph up and down, what is hidden from whom, the feed and its cursor, one event opened, signatures, and telling people | [slides](slides/07-provenance-and-events.html) · [PDF](slides/07-provenance-and-events.pdf) |
| 8 | **How a table ages** | What doing nothing costs, what Sjöbod cleans and what your jobs rebuild, the due list, policies, old versions, the trash, clones, stray files, and one table followed for a week | [slides](slides/08-how-a-table-ages.html) · [PDF](slides/08-how-a-table-ages.pdf) |
| 9 | **Erasing a person** | Where one row can live, why a delete is not an erasure, obligations and their deadline, how the catalog verifies on the bytes, tables made from the first, tags in the way, and what stays out of reach | [slides](slides/09-erasing-a-person.html) · [PDF](slides/09-erasing-a-person.pdf) |
| 10 | **The catalog's records** | What Postgres holds and why, one statement that checks and changes, a change across three systems and who finishes it, logins that expire, migrations, and one drop that stops halfway | [slides](slides/10-the-catalogs-records.html) · [PDF](slides/10-the-catalogs-records.pdf) |
| 11 | **Installed from git** | What the platform brings, the pods and the way in, values and what is refused before the install, the operator and its resources, pods that have a name and no password, upgrades, and an install from an empty cluster | [slides](slides/11-installed-from-git.html) · [PDF](slides/11-installed-from-git.pdf) |
| 12 | **When things break** | What happens when each part goes away, the drills and their results, overload, telemetry, alerts, a page at night, backup, and what is not proven | [slides](slides/12-when-things-break.html) · [PDF](slides/12-when-things-break.pdf) |
| 13 | **The console and the code** | The browser app and its sign-in, the three languages and the contract between them, who may import whom, Dagger, the gates, the tests, a release, and one change followed to the cluster | [slides](slides/13-the-console-and-the-code.html) · [PDF](slides/13-the-console-and-the-code.pdf) |

## Which ones to take

| | Decks, in this order |
| --- | --- |
| I write pipelines | [1](slides/01-a-governed-lakehouse.html) · [2](slides/02-bring-your-own-pipeline.html) · [3](slides/03-lance-underneath.html) · [7](slides/07-provenance-and-events.html) · [8](slides/08-how-a-table-ages.html) |
| I run the platform | [1](slides/01-a-governed-lakehouse.html) · [6](slides/06-who-may-do-what.html) · [11](slides/11-installed-from-git.html) · [12](slides/12-when-things-break.html) · [10](slides/10-the-catalogs-records.html) |
| I answer for the data | [1](slides/01-a-governed-lakehouse.html) · [5](slides/05-a-write-end-to-end.html) · [6](slides/06-who-may-do-what.html) · [7](slides/07-provenance-and-events.html) · [9](slides/09-erasing-a-person.html) |
| I will change the code | all of them, as they are numbered |
