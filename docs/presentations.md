---
title: Presentations
description: "Decks on how Sjöbod works, to present or to read."
---

# Presentations

A deck opens in the browser as a presentation: the arrow keys move, ++f++ fills the screen and ++p++ opens the speaker's
notes, which hold the exceptions and the sources. The PDF is for reading.

The decks are for engineers. They show the code, the SQL, the requests and the files, and what was captured from a running
catalog. A line at the bottom of a slide says where in the repository to look. Each mechanism is explained in one deck, and the
others name that deck.

The first deck stands alone. Each of the others opens one part, and assumes that you have seen the first.

| | Deck | What it covers | Open |
| --- | --- | --- | --- |
| 1 | **Sjöbod: a governed lakehouse** | The whole in one sitting: every part and the identity behind every call, one table as files and as rows, what a client needs, a traced append, refusals word for word, lineage, the feed, and what happens when a platform service goes away | [slides](slides/01-a-governed-lakehouse.html) · [PDF](slides/01-a-governed-lakehouse.pdf) |
| 2 | **Bring your own pipeline** | A complete pipeline in code that runs: the feed, reading at a version, naming the run, saving the place, crash points, which errors to send again, ten million rows from four workers, credentials that expire, and running it in Kubernetes | [slides](slides/02-bring-your-own-pipeline.html) · [PDF](slides/02-bring-your-own-pipeline.pdf) |
| 3 | **Lance, underneath** | The files of a table, measured: a manifest decoded, why its name counts down, data files, two writers at once, which operations conflict, row ids, blobs, indices, tags, branches, and the flags that lock a library out | [slides](slides/03-lance-underneath.html) · [PDF](slides/03-lance-underneath.pdf) |
| 4 | **The catalog: one door to every table** | Lance Namespace, from a name to a credential, a rename that stops half-way, how an ordinary Lance client commits, the credential's policy and what it opens, errors, limits, and the pods that handle rows | [slides](slides/04-the-catalog-one-door-to-every-table.html) · [PDF](slides/04-the-catalog-one-door-to-every-table.pdf) |
| 5 | **A write, end to end** | One append call by call, the judge, the run rule, the two ways to commit, two writers racing for a version, data contracts, every point where a process can die, and the reconciler | [slides](slides/05-a-write-end-to-end.html) · [PDF](slides/05-a-write-end-to-end.pdf) |
| 6 | **Who may do what** | What is read of a token, the OpenFGA model and one check resolved through it, what a check costs, 403 or 404, handing on rights, grants that end, what a revoke stops and when, and the audit record | [slides](slides/06-who-may-do-what.html) · [PDF](slides/06-who-may-do-what.pdf) |
| 7 | **Provenance and events** | The three records of a commit, the provenance tables, the walk and its cost, the event opened, what is signed and how to check it, changing the key, the feed and its cursor, and control events | [slides](slides/07-provenance-and-events.html) · [PDF](slides/07-provenance-and-events.pdf) |
| 8 | **How a table ages** | What small appends and old versions cost, measured; a maintenance pass as it ran, which versions stay, a tag racing a cleanup, the due list and doing a job from it, the trash, and files no version names | [slides](slides/08-how-a-table-ages.html) · [PDF](slides/08-how-a-table-ages.pdf) |
| 9 | **Erasing a person** | What a delete leaves in the files, obligations and their states, how the catalog verifies on the stored bytes, tags and branches in the way, tables made from this one, and two known gaps | [slides](slides/09-erasing-a-person.html) · [PDF](slides/09-erasing-a-person.pdf) |
| 10 | **The catalog's records** | The schema, claims that cannot overlap, one statement that checks and changes, row locks, a drop and a rename that died half-way, timers across replicas, idempotency keys, migrations, and logins that expire | [slides](slides/10-the-catalogs-records.html) · [PDF](slides/10-the-catalogs-records.pdf) |
| 11 | **Installed from git** | What one install renders and what it refuses, how a commit reaches the pods, four tokens and no stored password, database logins, the network, stopping a pod, and the operator's loop on a grant written in git | [slides](slides/11-installed-from-git.html) · [PDF](slides/11-installed-from-git.pdf) |
| 12 | **When things break** | Each dependency taken away and what callers were told, timeouts and the circuit, overload, probes, shutdown, a catalog killed among four writers, alerts, a night call, and a restore | [slides](slides/12-when-things-break.html) · [PDF](slides/12-when-things-break.pdf) |
| 13 | **The console and the code** | Signing in request by request, what the browser holds, one factory for every service, the order of the layers, who may import whom, what is tested where, and one change from a commit to a pod | [slides](slides/13-the-console-and-the-code.html) · [PDF](slides/13-the-console-and-the-code.pdf) |

## Which ones to take

| | Decks, in this order |
| --- | --- |
| I write pipelines | [1](slides/01-a-governed-lakehouse.html) · [2](slides/02-bring-your-own-pipeline.html) · [3](slides/03-lance-underneath.html) · [7](slides/07-provenance-and-events.html) · [8](slides/08-how-a-table-ages.html) |
| I run the platform | [1](slides/01-a-governed-lakehouse.html) · [6](slides/06-who-may-do-what.html) · [11](slides/11-installed-from-git.html) · [12](slides/12-when-things-break.html) · [10](slides/10-the-catalogs-records.html) |
| I answer for the data | [1](slides/01-a-governed-lakehouse.html) · [5](slides/05-a-write-end-to-end.html) · [6](slides/06-who-may-do-what.html) · [7](slides/07-provenance-and-events.html) · [9](slides/09-erasing-a-person.html) |
| I will change the code | all of them, as they are numbered |
