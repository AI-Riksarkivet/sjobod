---
title: Presentations
description: "Decks on how Sjöbod works, to present or to read."
---

# Presentations

A deck opens in the browser as a presentation: the arrow keys move, ++f++ fills the screen and ++p++ opens the speaker's
notes, which hold the exceptions and the sources. The PDF is for reading.

The decks are for engineers. A slide makes one claim and shows it: the files, the rows, two writers in a race. Its notes hold the
rest: the exceptions, what was measured, why it is so, and the files in the repository to look in. Each mechanism is explained in
one deck, and the others name that deck.

The first deck stands alone. Each of the others opens one part, and assumes that you have seen the first.

| | Deck | What it covers | Open |
| --- | --- | --- | --- |
| 1 | **Sjöbod: a governed lakehouse** | The whole in one sitting: a table as files, one append from the door to the event, who gets in, the key to one table, lineage, the feed, the parts and the services they stand on, and what happens when one goes away | [slides](slides/01-a-governed-lakehouse.html) · [PDF](slides/01-a-governed-lakehouse.pdf) |
| 2 | **Bring your own pipeline** | A pipeline's loop in four steps: the feed, reading at a version, naming the run, saving the place. Then what goes wrong: a crash between two steps, which errors to send again, four workers and one commit, a lost answer, and keys that expire | [slides](slides/02-bring-your-own-pipeline.html) · [PDF](slides/02-bring-your-own-pipeline.pdf) |
| 3 | **Lance, underneath** | The files of a table through a create, an append, a delete, an update and a compaction; why a version's name counts down, two writers at once, row ids, large values, indices, tags, branches, and the flag that locks a library out | [slides](slides/03-lance-underneath.html) · [PDF](slides/03-lance-underneath.pdf) |
| 4 | **The catalog: one door to every table** | From a name to a place to a credential, why a grant is held on the uuid, a rename that stops half-way, what the credential opens and for how long, how an ordinary Lance client commits, errors, and the pods that handle rows | [slides](slides/04-the-catalog-one-door-to-every-table.html) · [PDF](slides/04-the-catalog-one-door-to-every-table.pdf) |
| 5 | **A write, end to end** | The questions before the first byte, the run rule, two writers racing for a version, a retry that finds its own key, data contracts, every point where a process can die, and who finishes what it left | [slides](slides/05-a-write-end-to-end.html) · [PDF](slides/05-a-write-end-to-end.pdf) |
| 6 | **Who may do what** | What is read of a token, one check walked through the relationships, what a no costs, 403 or 404, handing on rights, grants that end, two admins who remove each other, what a revoke stops and when, and the audit record | [slides](slides/06-who-may-do-what.html) · [PDF](slides/06-who-may-do-what.pdf) |
| 7 | **Provenance and events** | The three records of a commit, a crash between them, the walk from table to table, who sees how much of it, the event opened, what is signed and how a change shows, changing the key, and the feed and its cursor | [slides](slides/07-provenance-and-events.html) · [PDF](slides/07-provenance-and-events.pdf) |
| 8 | **How a table ages** | What small appends cost, compaction file by file, who does which part of the work, what happens when others write meanwhile, which versions stay, a tag racing a cleanup, the trash, and files no version names | [slides](slides/08-how-a-table-ages.html) · [PDF](slides/08-how-a-table-ages.pdf) |
| 9 | **Erasing a person** | What a delete leaves in the files, everything that keeps them, how the catalog checks the stored bytes, an obligation's states, tables made from this one, releasing what will not go, and the known gaps | [slides](slides/09-erasing-a-person.html) · [PDF](slides/09-erasing-a-person.pdf) |
| 10 | **The catalog's records** | One statement that checks and changes, claims that cannot overlap, a drop and a rename that died half-way, timers across replicas, idempotency keys, migrations with old pods still running, logins that expire, and a restore | [slides](slides/10-the-catalogs-records.html) · [PDF](slides/10-the-catalogs-records.pdf) |
| 11 | **Installed from git** | How a commit reaches the pods, a change by hand put back, a grant written in git and taken out again, how a pod with no password signs in at every service, the network, and stopping a pod | [slides](slides/11-installed-from-git.html) · [PDF](slides/11-installed-from-git.pdf) |
| 12 | **When things break** | Six services taken away one by one and what callers are told, what a silent one costs, the circuit, too many writes at once, a catalog killed among four writers, shutdown, an alert at night, and a restore | [slides](slides/12-when-things-break.html) · [PDF](slides/12-when-things-break.pdf) |
| 13 | **The console and the code** | Signing in and a stolen code, what the browser holds, a page hidden and a request refused, one contract for three languages, who may import whom, what is tested where, and one change from a commit to a pod | [slides](slides/13-the-console-and-the-code.html) · [PDF](slides/13-the-console-and-the-code.pdf) |

## Which ones to take

| | Decks, in this order |
| --- | --- |
| I write pipelines | [1](slides/01-a-governed-lakehouse.html) · [2](slides/02-bring-your-own-pipeline.html) · [3](slides/03-lance-underneath.html) · [7](slides/07-provenance-and-events.html) · [8](slides/08-how-a-table-ages.html) |
| I run the platform | [1](slides/01-a-governed-lakehouse.html) · [6](slides/06-who-may-do-what.html) · [11](slides/11-installed-from-git.html) · [12](slides/12-when-things-break.html) · [10](slides/10-the-catalogs-records.html) |
| I answer for the data | [1](slides/01-a-governed-lakehouse.html) · [5](slides/05-a-write-end-to-end.html) · [6](slides/06-who-may-do-what.html) · [7](slides/07-provenance-and-events.html) · [9](slides/09-erasing-a-person.html) |
| I will change the code | all of them, as they are numbered |
