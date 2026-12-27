---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Who may do what"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 6 of 13" -->

# Who may do what

## Every request is checked first

<!--
For people who run the platform and people who answer for the data. It assumes deck 1: a table has a name such as
research$bronze$recordings, and every request goes to the catalog.

Sources: `docs/AUTHZ.md`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`

The requests, answers and audit records in this deck were captured on 2026-12-27 from the catalog itself, with a real
Postgres and a real OpenFGA behind it, a stand-in sign-in service and a stand-in object store. Long ids and answers are
shortened with ... where a slide shows them. The picture of the console shows its own made-up project.
-->

---

# Two questions, kept apart

![w:1080](assets/06-two-questions.svg)

**Who you are and what you may do are answered in two places.** Your sign-in service answers the first. The second is a set of grants that the catalog keeps in OpenFGA.

<!--
Keeping them apart has a practical effect. A token says nothing about tables, so a new grant works at once with the token
somebody already has, and a revoked one stops at the next request.

A refusal is 403 or 404. A caller who can see nothing around the object gets 403. One who sees the folder, and not the
table in it, gets 404, the same answer as for a table that does not exist.

Sources: `services/catalog/src/catalog/api/authz/decisions.py`, `packages/lakehouse/src/lakehouse/governed/oidc.py`
-->

---

# Signing in with OpenID Connect

![w:1080](assets/06-oidc.svg)

**The catalog never sees a password.** OpenID Connect is the standard way for one service to say who somebody is. A signature it can check is all the catalog needs.

<!--
"Whom it is meant for" is the audience: a token issued for another service is refused here, even when the signature is
good. The clock may differ by up to 60 seconds. Only signatures made with a private key are accepted, never a shared
secret and never an unsigned token.

The keys are fetched again every 300 seconds, or sooner when a token names a key that is not among them. When a fetch
fails the catalog goes on with the keys it has.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/auth_lifespan.py`
-->

---

# A person and a program sign in the same way

<table class="plain">
<tr><td></td><td></td><td><strong>a person</strong></td><td><strong>a program in the cluster</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-fingerprint.svg" alt=""></td><td>who vouches</td><td>your sign-in service</td><td>Kubernetes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>what it holds</td><td>a token, after signing in</td><td>a token Kubernetes puts in a file and renews</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-send.svg" alt=""></td><td>what it sends</td><td>the token, in the header</td><td>the token, in the header</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>what it may do</td><td>what it was granted</td><td>what it was granted</td></tr>
</table>

**Neither has a way around the check.** Being inside the cluster gives a program nothing, and no program shares one key with the others.

<!--
A program outside the cluster signs in as a client of your sign-in service, for itself. It is a third kind of caller and
is granted access in the same way.

Sign-in can be turned off for a trial on a laptop, and then nobody is checked. The catalog refuses to start that way unless
it is told that this is meant, and the chart always turns sign-in on.

Sources: `packages/lakehouse/src/lakehouse/governed/principal.py`, `packages/lakehouse/src/lakehouse/governed/settings.py`, `chart/templates/_helpers.tpl`
-->

---

# A principal: who vouched, then who

<p class="filename">Three callers, as grants and records name them</p>

```text
dex~alice                                                   a person
kubernetes~system:serviceaccount:research:split-recordings  a program in the cluster
dex-client~audio-pipeline                                   a program signed in for itself
```

<p class="filename">Alice grants to an e-mail address, and is refused</p>

```json
{"title": "InvalidInputError", "status": 400, "code": 13,
 "detail": "'bob@example.com' is not a principal: 'bob@example.com' names no identity provider:
            a principal is '<idp-id>~<subject>'"}
```

**A grant names a principal, and never an e-mail address.** An address can pass to another person. The provider's own id for somebody does not.

<!--
Idp is short for identity provider, the sign-in service. Its short name comes first, so the same id from two providers is
two principals. In production the second part is often a long id and not a readable name.

The three names are examples in the documented form. The refusal is captured; its long line is broken here.

Sources: `packages/lakehouse/src/lakehouse/governed/principal.py`
-->

---

# Permissions as relationships

![w:1060](assets/06-relationships.svg)

**A grant is one fact: this person, this relation, this thing.** The rest follows from how the things hang together. Nobody wrote down that Alice owns recordings.

<!--
A list of roles with a list of permissions would need a line for each table, or a rule in code for how folders work. With
relationships, "may Alice drop recordings?" is a walk: Alice owns bronze, bronze is the parent of recordings.

A stored fact is called a tuple. OpenFGA is the service that stores tuples and does the walk. Its design comes from the
system Google described for its own products.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# The model

![w:1080](assets/06-model.svg)

**Four kinds of thing hold each other, and a role holds people.** A right given on one of them reaches what it holds, and never crosses into another project.

<!--
Three more kinds exist. The estate is the root of everything: its admins make projects and look after the installation,
and it gives no right to read a table. A materialized view stands where a table stands. A classification value, such as
pii, says who may put that mark on a column.

A project has rights of its own. An admin owns every warehouse in it. A member is in the project and reads nothing by that
alone. A security admin governs access without reading the data.

The picture leaves out one line: a role can be given a right on the project as well.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0206-the-tenant-stays-above-the-warehouse-names-belong-to-the-warehouse-and-the-catalog-converges-what-git-declares.md`
-->

---

# The ladder

![w:1040](assets/06-ladder.svg)

**Five rungs, and each holds the ones below it.** Most people need reader, and most jobs need writer on what they write and reader on what they read.

<!--
The step between owner and modifier matters most. A modifier can drop a table and restore an old version, and cannot let
anybody else in.

A describer sees that a table is there, its columns, its versions and where it is stored. They read no row and get no key
to the files.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0227-a-describer-sees-without-reading-and-a-modifier-runs-the-lifecycle-without-granting.md`
-->

---

# Beside the ladder: one job each

<table class="plain">
<tr><td></td><td></td><td><strong>may</strong></td><td><strong>may not</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-folder-tree.svg" alt=""></td><td>creator</td><td>make tables and folders</td><td>open a table somebody else made</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-archive.svg" alt=""></td><td>registrar</td><td>take in a table whose files are already in the bucket</td><td>do it in a folder they are no modifier of</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-tag.svg" alt=""></td><td>tagger</td><td>put a tag on a version, and move it</td><td>delete the tag</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-brush-cleaning.svg" alt=""></td><td>maintainer</td><td>rewrite how a table is stored</td><td>read or change a row</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>classifier</td><td>mark a column as sensitive</td><td>write the table</td></tr>
</table>

**A side rung lets a program do its one job without the rest.** An owner holds all five.

<!--
A creator owns what they make, so they can go on working with their own tables.

A classifier also needs the right to use the value itself, such as pii. A writer and a modifier do not hold classifier:
the person who writes a column is not automatically the one who may say that it is no longer sensitive.

Registrar exists on a warehouse only. The registrar on a warehouse and the modifier on the folder are asked for together.

Tagger, maintainer and classifier do not show the table by themselves. Give describer beside them where the program
needs to see it.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/rungs.py`, `docs/adr/0225-a-classifier-labels-a-tables-columns-without-holding-its-write-rights.md`
-->

---

# A grant flows down

![w:1080](assets/06-flows-down.svg)

**Grant on the smallest thing that covers the need.** Erin writes every table in silver, including those made next year, and nothing in bronze.

<!--
A grant on a warehouse reaches every folder and table in it. A grant on one table reaches that table.

There is no "deny" grant to take one table out again. If one table in a folder must be closed to those who read the
folder, it belongs in another folder.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# You can see the way to what you hold

![w:1080](assets/06-way-up.svg)

**Bob was given one table, and can find it.** The folder, the warehouse and the project around it show their own record. What stands beside it does not appear.

<!--
Captured, with one grant on recordings and two tables in bronze:

- listing the tables of research$bronze gives Bob ["recordings"] and Alice ["recordings", "stations"]
- listing research gives Bob ["bronze"] and Alice ["bronze", "silver"]
- opening stations gives Bob 404, "table 'research$bronze$stations' not found"
- opening research$bronze$nothing, which does not exist, gives the same words

In the list of projects Bob sees research, and the field for its admins is null: that is not shown to them.

The cards with a grey icon are what Bob is not shown.

Sources: `docs/adr/0240-a-grant-shows-its-holder-the-project-around-it-and-who-wrote-its-tables.md`, `services/catalog/src/catalog/api/authz/decisions.py`
-->

---

# Roles hold people

![w:1060](assets/06-role.svg)

**One grant, many people.** When somebody joins the team they are added to the role, and no table is touched. A role may also hold another role.

<!--
The model has no built-in roles such as "data engineer". A project makes its own.

A project's role is refused as the holder of a grant in another project. A role that belongs to no project is for the
whole estate. It has owners of its own, who add and
remove people. Those owners do not get what the role holds, unless they are in it too.

In the capture Erin was put in audio-team, audio-team was made writer on silver, and Erin's insert into segments was
accepted as version 2.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/v1/endpoints/roles.py`
-->

---

# A grant that ends by itself

<p class="filename">An estate admin gives Carol four hours: POST /management/v1/access/tuples</p>

```json
{"user": "dex~carol", "relation": "reader", "object": "table:cb0861b8-...",
 "condition": {"name": "non_expired_grant",
               "context": {"grant_time": "2026-12-27T10:10:34.417944+00:00", "grant_duration": "4h"}}}
```

<p class="filename">The rule in the model that decides it</p>

```text
condition non_expired_grant(current_time: timestamp, grant_time: timestamp, grant_duration: duration) {
  current_time < grant_time + grant_duration
}
```

**The end is part of the grant, so no job has to remember to remove it.** Every check compares the clock with it.

<!--
Asked about Carol three hours later, the same catalog answers allowed: true; five hours later, allowed: false. The
question can carry another time, so this was asked at once and not by waiting.

This is the estate admin's door only. The door where an owner gives access to a table takes a person and a rung, and no
time. Owner itself, and the two rights to pass access on, cannot be given for a time.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/raw_tuples.py`
-->

---

# Who may give access

<table class="plain">
<tr><td></td><td></td><td><strong>may give</strong></td><td><strong>may take away</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-building-2.svg" alt=""></td><td>a project's admin</td><td>anything in the project</td><td>yes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td>an owner</td><td>any rung on what they own</td><td>yes</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-send.svg" alt=""></td><td>somebody given <code>pass_grants</code></td><td>a rung they hold themselves</td><td>no</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-lock.svg" alt=""></td><td>an owner under <strong>managed access</strong></td><td>nothing</td><td>no</td></tr>
</table>

**Managed access is a switch on a folder or a warehouse.** Owners beneath it keep their data and stop deciding who else gets in. The project's admins decide, and so does the folder's own owner.

<!--
Captured: Gina made research$bronze$notes and could give Bob access to it. Alice then turned managed access on for bronze.
Gina's next grant was refused with 403, "can_grant_reader required on table:research$bronze$notes", and Gina could still
read the table.

Holding a rung does not let you hand it on. Bob, a reader, tried to give Carol reader and got the same refusal.

The owner of the warehouse is different: with the switch on the warehouse itself, that owner stops deciding as well, and
the project's admins are left.

A right called manage_grants gives the power to grant without giving the data. It still works under managed access.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/grant_authority.py`
-->

---

# The code only asks `can_…`

<div class="cols">
<div>

<p class="filename">services/catalog/…/authz/rungs.py</p>

```python
"drop": "can_drop",
"deregister": "can_deregister",
"restore": "can_restore",
"tags/create": "can_create_tag",
"contract/set": "can_set_contract",
```

</div>
<div>

<p class="filename">…/governed/auth/model.fga</p>

```text
type table
  define can_read_data: reader_effective
  define can_write_data: writer_effective
  define can_drop: modifier_effective
  define can_restore: modifier_effective
```

</div>
</div>

**A door names the act, and the model says which rung may do it.** Changing who may drop a table is one line in the model, and its tests run on their own.

<!--
On the left, a table from the last part of an address to the right it asks for. On the right, the answer. Nobody is
granted can_drop: grants name rungs, and doors name acts.

"Effective" means the rung on the thing itself, or a higher one, or one that flows down from above.

A door of a table that is missing from that list is not served: it answers an internal error to everybody. The few doors
outside the list check the caller in their own code.

The excerpts are shortened: other lines stand between these. `make fga-test` runs the model's own tests.

Sources: `services/catalog/src/catalog/api/authz/rungs.py`, `services/catalog/src/catalog/api/authz/route_guard.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# A list is a permission question too

![w:1080](assets/06-listing.svg)

**The answer is filtered in the catalog, before it is sent.** A page that hid rows in the browser would already have told Bob their names.

<!--
Every listing works this way: projects, warehouses, folders, tables. The rung asked for is the one that lets a caller see
a name, can_get_metadata.

One request judges at most 1000 names. A caller who may see very little in a very large folder can therefore get a short
page and a token for the next.

The answer does not say how many were left out. The audit record does, for those who read the trail.

Sources: `services/catalog/src/catalog/api/authz/visible_pages.py`
-->

---

# When OpenFGA does not answer

![w:1080](assets/06-no-answer.svg)

**With OpenFGA away the catalog says "not now".** It never lets the request through, and never says that a right is missing when it could not ask.

<!--
Captured by stopping OpenFGA under a running catalog: 503, code 17, after about two seconds of trying.

The difference between 503 and 403 matters to a program. 503 means try again. 403 means that somebody has to give access.
Mixing them up sends people looking for a grant that was there all along.

After five failures in a row the catalog stops asking for 15 seconds, so that a queue of waiting requests does not build
up. The answer in that time is the same 503.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_resilience.py`, `docs/RESILIENCE.md`
-->

---

# From a permission to a key

![w:1060](assets/06-tiers.svg)

**The rung decides which key you get, and the store enforces it.** A key opens one table and stops working after 15 minutes.

<!--
The writer's key can add data files and prepare a commit. It cannot write the file that makes a version current: the
session carries a rule that denies exactly that, so the commit has to go through the catalog.

No rung gives the maintain key, not even owner. Alice, who owns the table, asked for one and got 403,
"can_vend_maintain required". It can delete a table's files past every check, so only Sjöbod's own worker has it.

15 minutes is LANCE_VENDING_TTL_SECONDS, 900 by default.

Sources: `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`, `docs/adr/0197-maintenance-writes-only-under-a-vend-and-no-workload-holds-a-store-key.md`
-->

---

# Classified columns

![w:1060](assets/06-classified.svg)

**A mark on a column stops the keys, and does not hide the column.** Whoever may read the table still reads it, one request at a time, where each request is checked and recorded.

<!--
A key opens files, and a file holds every column. The store cannot tell one column from another, so a table with a marked
column gives out no reading or writing key at all.

Captured: before the mark Bob's request for a key answered mode "direct" with a key. After Alice marked speaker as pii,
the answer to Bob and to Alice was mode "server_mediated" and no key. Bob's query through the catalog still returned
speaker.

So this is not column-level security. A column that some readers of a table must not see belongs in a table of its own.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `services/catalog/src/catalog/core/vending.py`
-->

---

# Every decision leaves a record

<p class="filename">Bob, a reader, tried to insert</p>

```json
{"audit.action":   "authz",
 "audit.outcome":  "deny",
 "audit.subject":  "dex~bob",
 "audit.relation": "can_write_data",
 "audit.table":    "research$bronze$recordings",
 "audit.resource": "table:cb0861b8-227e-4466-9f4b-99d4643f7a53",
 "audit.route":    "POST /v1/table/{id}/insert",
 "audit.trace_id": "1846d9a6033ff29ad9af7b5a916ca218",
 "audit.id":       "01a2b6fb-05d6-70c9-a3f6-d4fd6b111928",
 "audit.format":   "2.2"}
```

**Who, what, on which table, and the answer.** Allowed requests are recorded as well as refused ones. The table's id stays the same when somebody renames it.

<!--
The outcomes are allow and deny for a decision, success and failure for something that was done. A check that could not be
made is a failure with the reason authz_unavailable.

The fields are put in an order for reading here; the record itself has them in another.

The trace id ties the record to everything else that request did. The caller got the same id in the refusal, in the field
"instance", so a person who reports a problem can give it to you.

The record travels as a log line to your platform's log store. How long it is kept is decided there. The fields are
published as a schema.

Sources: `packages/lakehouse/src/lakehouse/governed/audit.py`, `packages/lakehouse/src/lakehouse/governed/audit_records.py`, `docs/audit-records.schema.json`
-->

---

# Who can reach this table, and through what?

<div class="shot wide">

![](assets/access.webp)

</div>

**An owner can ask about anybody.** The page shows who reaches the table and the path that gives it. Anyone who sees the table can ask about themselves.

<!--
This is the page to open when somebody says "I was refused". Open the person's row, and read which grant is missing.

Behind it are doors a program can use. An owner asks about one person and one right, and gets allowed: true or false; for
Bob after the reader grant, can_read_data was true and can_write_data was false. Anybody who sees the table can ask for
their own rights: Bob's list held three, to see it, to read it and to be notified about it.

A service that has to decide for others uses a third door, /management/v1/decisions/check. It must be named as a decider
first, and a table outside its reach is answered "not allowed", the same as one that does not exist.

Sources: `services/catalog/src/catalog/api/authz/decisions.py`, `docs/getting-started/console.md`, `packages/lakehouse/src/lakehouse/governed/decider.py`
-->

---

# The console hides; the catalog refuses

<table class="plain">
<tr><td></td><td></td><td><strong>what it does</strong></td><td><strong>if you get past it</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-layout-dashboard.svg" alt=""></td><td>the menu</td><td>greys out the pages you cannot use</td><td>you reach the page's own guard</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-eye.svg" alt=""></td><td>the page</td><td>shows a 403 page instead of an admin view</td><td>every request it sends is refused</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-shield-check.svg" alt=""></td><td>the catalog</td><td>checks the request</td><td>there is no way past it</td></tr>
</table>

**Only the third is security.** The first two run in your browser, where you can change them. They are there so that people do not click on things that will be refused.

<!--
The console has no backend and no rights of its own. It sends the request with the token of the person who is signed in, so
it can do nothing that person could not do with a script.

Sources: `docs/AUTHZ.md`, `docs/adr/0193-the-inbox-is-retired-and-the-console-joins-the-product.md`
-->

---

# Follow one grant

![w:1080](assets/06-follow.svg)

**Nobody took the access away; it ran out.** The trail shows who gave it, each time it was used, and the first time it no longer worked.

<!--
Six seconds is only so that it could be watched; hours or days are usual. The times are from the captured records. The end
of the grant is its start plus six seconds, and is no event: nothing is written at that moment.

One detail is worth pointing out. The key Dave got at 10:10:34 was good until 10:25:34, 15 minutes. It outlived the grant.
The next slide comes back to that.

Sources: `packages/lakehouse/src/lakehouse/governed/audit_records.py`, `services/catalog/src/catalog/core/vending.py`
-->

---

# What this does not do

<table class="plain">
<tr><td class="icon"><img class="ticon" src="assets/icon-key-round.svg" alt=""></td><td><strong>Call back a key</strong></td><td>A key already handed out works until it ends, up to 15 minutes after access was removed.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td><strong>Hide columns or rows</strong></td><td>A reader of a table reads all of it.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-clock.svg" alt=""></td><td><strong>Let an owner give a time limit</strong></td><td>Only an estate admin can, for now.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-tag.svg" alt=""></td><td><strong>Read rights from labels</strong></td><td>A label describes a table and opens nothing.</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-scroll-text.svg" alt=""></td><td><strong>Guarantee every audit record</strong></td><td>Records travel as logs, and a pod that dies can lose the last few.</td></tr>
</table>

**A copy is out of reach too.** What somebody read while they were allowed, they have.

<!--
Sjöbod has no door that ends a key early. The 15 minutes are also the shortest the chart accepts
(vending.ttlSeconds, 900 to 43200).

Each audit record is also counted, so a gap between the count and the records that arrived can be seen.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `docs/adr/0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md`, `packages/lakehouse/src/lakehouse/governed/audit.py`
-->

---

<!-- _class: lead -->

# Any questions?

<!--
Where to go next: deck 7 for who wrote what, deck 9 for erasing a person, deck 11 for grants declared in git, and deck 12
for what happens when OpenFGA or the sign-in service is away.

Sources: `docs/AUTHZ.md`
-->
