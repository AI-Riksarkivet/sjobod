---
title: Locks
description: "What a lock on a table is, what it does to owners, writers, readers and administrators, how somebody is let past it, and what it does not do."
---

# Locks

Access is given table by table, and whoever owns a table reads it. Some data needs more than that: *these rows are
confidential, and only the people named for them may read them, wherever they lie in the project.* A **lock** says so.

A lock has a name, such as `confidential`. It lies on a table, or on a namespace (a folder of tables) and then on everything
in it. Beside the lock stands a list of people and programs who are let past it. They are **cleared**.

## Two yeses

To reach the rows of a locked table you need both:

- **a grant**, the ordinary right to read or write the table, and
- **a clearance** for every lock on it. Under two locks you need two.

```mermaid
flowchart LR
    P["A person<br>or a program"] --> G{"A grant<br>for the table?"}
    G -- yes --> L{"Cleared for<br>every lock on it?"}
    L -- yes --> R["The rows"]
    G -- no --> N["Refused"]
    L -- no --> N
```

A lock only takes away. Somebody who is cleared and has no grant still gets nothing.

## What it does to you

| You are | Under a lock that has not cleared you |
| --- | --- |
| **a reader** | You cannot read or count the rows. |
| **a writer** | You cannot read, add, change or delete rows, change columns, or make a table in a locked namespace. |
| **the owner** | The same as a writer, and you cannot restore or delete an old version. You still decide who gets a grant, change the table's settings, rename it within its namespace and drop it into the trash. You can neither take the lock off nor move the table out from under it. |
| **an administrator of the project** | The same as an owner. You cannot clear anybody, yourself included. |
| **the administrator of the whole lakehouse** | No rows either. You appoint the lock managers. |

Once you are cleared you work as your grants allow, with one difference. **Being cleared gives you no key to the files of the
table**, so you read and write through the catalog alone. Then a clearance taken away counts from your next request. A program that
opens the files itself, as `lance.dataset(...)` in pylance does, is refused by the object store. Use the catalog's own
requests: query, count, insert, merge, update and delete.

An agent that works under your [permit](getting-started/agents.md) needs a clearance for its own account, and you need yours.

## When you are refused

The answer is a 403 that names the right you lack, such as `can_read_data`, and mostly does not say that a lock is the reason.
The console says it for you: a locked table carries the mark **Locked** beside its name, with each lock, where it lies and
whom to ask. Where your rights tell that a lock is the reason, and not a missing grant, the preview says so.

To ask the catalog yourself, ask for the table's labels: the answer lists the locks on the table and above it, with the project of
each.

```bash
curl -X POST "$LAKEHOUSE/api/catalog/management/v1/table/research%24raw%24interviews/labels/describe" \
  -H "Authorization: Bearer $YOUR_TOKEN"
```

Then ask a **lock manager** of that project to clear you. If you do not know who that is, ask whoever administers the
lakehouse. The table's owner and the project's administrators cannot help, and asking the lakehouse again changes nothing.

If the message says that the project waits for the locks it expects, nobody gets rows there until those locks are in place.
That is for a lock manager or whoever runs the lakehouse ([more](OPERATORS.md#a-project-that-waits-for-its-locks)). The console
shows that message in place of the rows, and a program knows this answer by its `type`,
`https://lance.org/problems/projectwaitsforlockserror`.

![A locked table in the console, whose rows are refused to somebody who is not let in](assets/console/refused.webp)

*A table under the lock `confidential`. The reader has access to the table and is not cleared. The console says "let in"
for cleared.*

## Who decides

**A lock manager**, and nobody else. A project can have several, and they look after all of its locks. The administrator of the
lakehouse appoints them, which raises an alarm each time, or they are [declared in git](OPERATORS.md#locks-in-git). Managing a lock
is no clearance: a lock manager sees what the tables are called and no more, until they are cleared and have a grant.

Lock managers and the cleared are always people or accounts by name, never a role, because a project's administrator decides who
is in a role. While a lock lies in the project, its last manager cannot be removed.

### Lock a table, step by step

These are a lock manager's requests. A person's key looks like `dex~alice`, a program's like
`kubernetes~system:serviceaccount:jobs:reporter`.

```bash
LOCKS="$LAKEHOUSE/api/catalog/management/v1/projects/research"
ask() { curl -X "$1" "$LOCKS/$2" -H "Authorization: Bearer $YOUR_TOKEN" -H "Content-Type: application/json" -d "$3"; }

# 1. Give the lock a name.
ask POST labels/define '{"name": "confidential", "kind": "marker", "scope": ["table", "namespace"], "locked": true}'

# 2. Clear who needs the rows, here until a date. Without "ends_at" it has no end.
ask PUT locks/confidential/holders '{"role": "cleared", "principal": "dex~alice", "ends_at": "2027-06-30T00:00:00Z"}'

# 3. Lay it on a namespace, or on a table with "kind": "table".
ask PUT locks/confidential/places '{"kind": "namespace", "id": "research$raw"}'
```

Each request answers once the change holds. To take a clearance back, send `DELETE` to `holders` with the same `role` and
`principal`. The person's next request is refused. To lift the lock, send `DELETE` to `places` with the same `kind` and `id`.
`GET locks/confidential` shows where the lock lies, who is cleared and until when.

Before you lock a table that is in use, see [what reads it](#pipelines).

The console does the same on the project's page **Locks**.

![The Locks page of a project: where a lock lies, whom it lets in, and who the lock managers are](assets/console/locks.webp)

*The Locks page as a lock manager sees it: where the lock lies, whom it lets in and until when, and the lock managers.*

## What can still be seen

A lock hides rows, not the table. Whoever may see the table still sees its name, its columns, its size, its history and the
locks on it. Two things in the history can hold values of rows, so they are left out for whoever may not read the rows: the
condition of a delete or an update, and the notes a program gave its write.

The audit trail holds every refusal by a lock, and every change to a lock, its managers and its clearances. It also shows which
tables somebody was let in to read.

## Copies

- **A copy you write** is a table of its own, and the lock does not follow the rows into it. So a write that says which tables it
  read must go to a table under the same locks. Otherwise it is refused, unless a manager of those locks sends it.
- **A shallow clone**, a table that reads the files of another, stays under the locks of that other table, also those placed
  later. The clone's own list of locks shows them as coming from what it reads.
- **A table that ends.** If a locked table ends, its clones and the files it leaves stay locked until a lock manager lifts
  the lock there.
- **A lock of another project** can hold for a table of yours in these ways. If you may not see the labels of that project, the
  table's list of locks says only that such a lock holds, without its name.
- **A table that is dropped and restored** has its locks back.
- **A locked namespace that is dropped and made again** is locked from the start.
- **A namespace ends after its tables.** While the trash still holds a table that was dropped from it, nobody can end the namespace for
  good, with a lock or without: the lock reaches the table and its clones through the namespace. Restore the table, or wait until the
  trash lets it go.

## Pipelines

A pipeline that reads a locked table needs its account cleared, and has to write to a table under the same lock.

1. **Lock the target first**, or the namespace its tables are made in.
2. Clear the pipeline's account, and the people who read the result.
3. Lock the source last. The other way round, the pipeline's next write is refused.

The pipeline must [name the tables it read](getting-started/python.md#name-the-run-and-its-inputs). Give the target's namespace
[the run rule](WRITE-GOVERNANCE.md#what-the-catalog-enforces), and a write that names none is refused. Without a key to the
files, the pipeline reads in pages through the catalog's query, which limits how large one answer may be.

## Files and upkeep

Small files have to be merged and indexes kept up to date, which takes a key to the files. So a lock manager can name a machine
account for **upkeep**. It alone is given such a key for the lock's tables, where every lock on the table names it and its own
grants let it read and maintain the table. Each key is in the audit trail. The account can merge files and update the indexes a
table has ([maintenance jobs](MAINTENANCE-JOBS.md)). With the key it can read the files and write over them, but delete none. So
trust it as you trust somebody cleared.

The lakehouse's own housekeeping goes on under a lock, and shows nobody a row.
[Erasing a person's rows](ERASURE.md) works too: whoever asks for it and deletes the rows must be cleared. An upkeep account can
rewrite the files and ask for the proof.

## What a lock does not do

- **It does not watch somebody who is cleared.** They can copy what they read and pass it on. The audit trail says which tables they
  read, not what became of it.
- **It does not catch a writer who names no source.** The catalog cannot know where rows came from. The run rule makes a write
  name its tables, but nobody can check that it named all of them.
- **It does not reach back.** Tables made from the data before it was locked stay open. Lock them too.
- **It does not take back a key given before.** A key to a table's files works until it ends, 15 minutes by default.
- **It does not cover files outside the lakehouse.** A table can point at pictures or recordings that lie elsewhere. Another
  table may point at the same files. Once a warehouse keeps its data in the same bucket, the lakehouse refuses a table that points
  there, so nobody reads a locked table's files that way.
- **It does not keep old versions.** Whoever decides for the whole project, or for a namespace above the lock, how long old
  versions are kept also decides it for the locked tables that have no rule of their own. That shows nobody a row.
- **It does not stop whoever runs the lakehouse.** The administrator can appoint themselves lock manager, which raises an alarm.
  Whoever holds the object store's own administrator keys reads the files. The platform's own maintenance opens them too, to
  remove old versions. Only the installation names its account: no administrator can give that right, and whoever got it past the
  lakehouse loses it within about five minutes, which raises an alarm.

What the platform can do about these is in [What the platform adds](PLATFORM-SECURITY.md). Every request and answer is in the
[API](API.md#locks).
