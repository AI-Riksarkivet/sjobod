---
title: Give an agent access
description: "How to let an agent work with your tables for a few hours, on what you choose, and take it back at any time."
---

# Give an agent access

An agent is a program that works on a task you give it: it reads some tables, and may write others. In the lakehouse it
signs in with an account of its own, a **machine account**, which whoever runs the agent sets up. You never lend it your
sign-in.

One such account often works for many people. So that it does only what *you* asked for, you give it a **permit**: a note in
the lakehouse that says *this account may work for me, on these tables, until this time*. It lasts at most a day, and you can
end it at any moment.

## What a permit allows

Each request the agent makes needs three yeses at that moment:

```mermaid
flowchart LR
    R["The agent asks<br>for a table"] --> P{"Does the permit<br>cover it?"}
    P -- yes --> A{"Was the account<br>given access to it?"}
    A -- yes --> Y{"Do you have<br>that access yourself?"}
    Y -- yes --> D["It is done, and recorded<br>as the account's, for you"]
    P -- no --> N["Refused"]
    A -- no --> N
    Y -- no --> N
```

So a permit never gives anybody more than they had. If you lose your access to a table, the agent loses it there too. And the
account needs access of its own: if it has none, ask whoever manages access to the table to give it some. Where the table is
under a [lock](../LOCKS.md), the lock has to let in both the account and you.

## Give a permit

Ask whoever runs the agent for the **key** of its account. It looks like `dex-client~reporter` or
`kubernetes~system:serviceaccount:agents:reporter`.

**In the console**, open the menu behind your initials, top right, then **My permits** and **Give a permit**:

1. Paste the account's key.
2. Choose a table or a namespace, a folder of tables, and what the agent may do there. For a namespace that counts for
   everything in it. Add more if the task needs them, up to 20.
3. Choose when it ends: after 1, 4, 8 or 24 hours.

If you may not do something yourself, you cannot give it, and the form says so at that line.

![My permits: the active permits, and the past ones](../assets/console/permits.webp)

**With one HTTP call**, signed in as yourself:

```bash
curl -X POST "$LAKEHOUSE/api/catalog/management/v1/permits" \
  -H "Authorization: Bearer $YOUR_TOKEN" -H "Content-Type: application/json" \
  -d '{
    "account": "kubernetes~system:serviceaccount:agents:reporter",
    "objects": [
      {"kind": "table", "id": "sales$orders$daily", "rung": "reader"},
      {"kind": "namespace", "id": "sales$reports", "rung": "writer"}
    ],
    "ends_at": "2027-01-01T17:00:00Z"
  }'
```

The answer holds the permit's `id`. `rung` is the most the agent may do there:

| `rung` | In the console | The agent can |
| --- | --- | --- |
| `describer` | See it, not its rows | see that the table is there, its columns and its versions |
| `reader` | Read its rows | also read and count its rows |
| `writer` | Read, add and replace rows | also add rows, change rows by merging new ones in, and replace all the rows of a table at once |

## What the agent sends

The console shows the line to copy. The agent signs in as its own account and adds it, as a header, to each request:

```text
x-lance-permit: 0198c3a1-7d52-4e8f-9b06-5f1c2a7e4d30
```

The tool the agent uses must therefore be able to send a header you choose.

The id works only for the account it names, so on its own it opens nothing. But if several people use the same agent, whoever
can talk to it and knows the id can work under your permit. Give a shared agent's id to nobody else, and let only people you
trust reach the agent.

An AI assistant learns the rest from the [guide for assistants](assistants.md#under-a-permit).

## What it can and cannot do

Under a permit an agent can look at tables, read them, and insert or merge rows. It cannot create, rename or drop a table,
change its columns, or give access to anybody, whatever its account may do otherwise. It cannot give a permit either.

It sees only what the permit covers. Anything else is refused, and the answer tells neither why nor whether it exists.

## End a permit

It ends by itself at the time you chose. To end it sooner, press **End** beside it on **My permits**, or send
`POST /management/v1/permits/{id}/end`. The agent's next request is refused. Two things may still finish: a query that is
running, and a key to a table's files that the agent was given just before, which reads for at most 15 more minutes.

Whoever administers a project can also end a permit that reaches into it, on the project's **Access** page. A permit cannot be
changed or made longer: end it and give another.

## What it leaves behind

What the agent wrote stays, and it is recorded as *reporter for Alice, under a permit*. To check what it did:

- **A table's Versions** and **Lineage**, and **the project's Activity**, name the account and the person at each write.
- **My permits** lists the permits you gave, for at least 90 days after they ended.
- **The audit trail**, which an operator reads, has every request with the account, the person and the permit
  (`audit.subject`, `audit.person` and `audit.permit`), reads and refusals too.

## One account for each agent

The lakehouse knows an agent by its account. Give each agent an account of its own when you want to tell two agents apart in
the history, give them different access, or stop one and leave the other. If several share one account, the permit still says
for whom each worked, but not which of them it was.

An agent that always does the same job, such as a nightly copy, works for nobody in particular. Give its account access to just
those tables, and no permit ([for an assistant that runs on its own](assistants.md#give-it-an-account)).

## For whoever runs the lakehouse

**Hold an account to permits.** An account may also work without a permit, with all the access it was given. List the accounts
that must not in `auth.permitOnly`; the catalog then refuses every request of theirs that carries none:

```yaml
auth:
  permitOnly:
    - kubernetes~system:serviceaccount:agents:reporter
```

Do this for each account that works for several people ([more](../OPERATORS.md)).

**The agent itself is the platform's.** The lakehouse decides which tables a request may reach. Where an agent runs, what it may
run there, which tools it has and what it can reach on the network are set where it runs. A permit does not stop an agent from
sending rows it may read to somewhere else.

The exact rules are in [Who can see and do what](../AUTHZ.md#permits), and every door and answer in the
[API](../API.md#catalog-service).
