---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 6 of 13" -->

# Who may do what

## A verified name, a stored grant, a question on each request

<!--
Assumes deck 1: a project owns a warehouse, a warehouse holds namespaces and tables, and every request goes through the catalog.

Tokens, answers and audit records were captured on 2026-12-27 from the catalog running on real Postgres 19 and a real OpenFGA 1.23.1. The object store, its credential
service and the bus were the test suite's stand-ins. The graph with Alice and Bob was asked of the same OpenFGA on 2026-12-29.
-->

---

# The catalog asks who you are, and what you may do

![](assets/06-overview.svg)

<!--
The whole deck in one picture. Alice's token says who they are, and the catalog checks it with the identity provider's public keys. What Alice may do lies in
OpenFGA, as stored grants, and the catalog asks for it on each request.

The two are kept apart on purpose. The provider knows people and nothing about tables. OpenFGA knows grants and never sees a token.

Outside this are the probes, the metrics, and a few routes that need a caller and no grant, such as /management/v1/me, which answers only about the caller.

No answer is never a yes. If OpenFGA is away, or an issuer's keys never arrived, the answer is 503. Deck 12 has the outages.

Sources: `services/catalog/src/catalog/api/authz/route_guard.py`, `services/catalog/src/catalog/api/authz/rungs.py`, `services/catalog/src/catalog/api/authz/decisions.py`
-->

---

# A signature and four claims decide whether a token counts

![](assets/06-token-1.svg)

<!--
A token is signed text. Anybody can read it, and nobody can change it without breaking the signature. This one is Bob's, from the test suite's stand-in for Dex, which is
why the issuer is on loopback.

kid names the key that signed it. iss must be an issuer this deployment names, and it also picks the key set. aud must be this catalog, so a token for another
application is refused. Both times are checked, with 60 seconds for clocks that differ. A token without an end is refused, and not read as endless.

All of it happens in memory. The keys are fetched every 300 seconds, and in between only for a key id the catalog does not know, at most once in 30 seconds for each issuer in each pod. So a
flood of made-up key ids does not become a flood of requests to the provider.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/auth_lifespan.py`
-->

---

# The person's name comes from the provider's own id

![](assets/06-token-2.svg)

<!--
Dex brokers several providers, so it says which connector signed the person in, and the id they have there. The deployment maps the connector local to dex, and the
principal is dex~bob.

With a plain provider the name is sub, under the id the deployment gave that issuer. So bob at one issuer and bob at another are two people, and the catalog refuses to
start if two issuers share an id.

The e-mail is kept to be shown beside the name. It is no identity here, since an address can be given to somebody else later. A deployment can name another claim
than sub, for a provider whose sub is not a stable id.

A pod signs in with its ServiceAccount and is named under kubernetes. A client that signs in as itself gets dex-client.

Sources: `packages/lakehouse/src/lakehouse/governed/idp_identity.py`, `packages/lakehouse/src/lakehouse/governed/principal.py`, `packages/lakehouse/src/lakehouse/governed/machine_identity.py`, `packages/lakehouse/src/lakehouse/governed/settings.py`, `docs/adr/0208-a-person-is-named-by-their-issuer-and-subject-at-any-openid-provider.md`
-->

---

# No claim says what Bob may do

![](assets/06-token-3.svg)

<!--
Many systems put groups or roles in the token. If a token carries them here, nobody reads them.

A right in a token is as old as the token. Take Bob out of a group, and the token goes on saying that they are in it until it ends. Here the right is asked for on each request, so a
revoke does not wait for the token.

The price is a question to OpenFGA for every request, and that OpenFGA must be up.

Sources: `packages/lakehouse/src/lakehouse/governed/idp_identity.py`, `services/catalog/src/catalog/api/authz/decisions.py`
-->

---

# The public key cannot be used to sign a token

![](assets/06-forged.svg)

<!--
This is a known attack. The provider signs with RS256: a private key signs, and a public key checks. HS256 has one secret for both. Mallory takes the public key, which anybody
can fetch, uses it as that one secret, and writes HS256 in the header. A checker that believes the header would find the signature correct.

Two things stop it. The catalog accepts only RSA and ECDSA: never HS256, and never none. And it hands PyJWT the whole key, which carries its own algorithm, so a
header that names another is refused.

The answer is 401, with bad_signature in the audit record. The capture used an HS256 token under the issuer's own key id, signed with another secret. A token signed with the public key itself was tried against
PyJWT alone, with the key and the algorithms as the catalog passes them, and was refused too.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`
-->

---

# The caller gets one answer, the audit record the reason

![](assets/06-one-answer.svg)

<!--
Whoever tries forged tokens would otherwise learn how far they got. So a token from a known issuer gets one sentence, whichever check failed, and the reason goes to
the audit record.

There are other sentences where they help nobody to forge. No token at all: Missing bearer token. An issuer nobody configured: Unrecognized token issuer. And a token
whose signature has passed but which names no connector is told to ask for the scope federated:id, because its sender is a developer with a wrong client.

Captured: one describe request for each kind of token.

Sources: `packages/lakehouse/src/lakehouse/governed/oidc.py`, `packages/lakehouse/src/lakehouse/governed/door_caller.py`, `packages/lakehouse/src/lakehouse/governed/idp_identity.py`
-->

---

# May Alice write here? The table names nobody

![](assets/06-alice-1.svg)

<!--
Now the second question. An arrow is one stored grant, a tuple: a user, a relation, an object. Its label is the relation's name in the model. OpenFGA holds nothing but these
arrows, and the model, which says how they combine.

Alice sends an insert to research$silver$segments. The door for insert asks can_write_data on the table. No grant can name a can_ relation: the model derives it from
writer, modifier and owner.

None of the three is on this table. A pipeline made it, signed in as itself, and a machine owns nothing it makes. When a person creates a table, they become its
owner, and the walk ends here with a yes.

These tuples were loaded into OpenFGA 1.23.1 with the repository's model, and asked: Alice yes, Bob no. The way back down, called child, is left out of the drawing. It lets somebody see the
containers above what they may read.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/rungs.py`, `services/catalog/src/catalog/api/authz/object_grants.py`
-->

---

# So the question moves up, to its namespace

![](assets/06-alice-2.svg)

<!--
The model has one line for it: writer_effective on a table is writer or modifier or owner, or writer_effective from parent. From parent means: follow that arrow and ask the
same there.

Nothing was copied to the table when the grant was made. That is why a table that is created tomorrow needs no new grant.

We follow one branch at a time. OpenFGA tries them side by side and stops at the first yes.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# The namespace names a role as its writer

![](assets/06-alice-3.svg)

<!--
The grant says role:audio-team#assignee, which reads: whoever is in that role. The namespace does not know who that is.

A role belongs to a project, and the grant doors refuse with 400 a role of one project on another project's objects. Otherwise the other project's managers would decide who gets
in here.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/grant_authority.py`
-->

---

# Alice is in the role, so the answer is yes

![](assets/06-alice-4.svg)

<!--
Three arrows make the yes, and none of them names both Alice and the table. Take Alice out of the role, and the next insert is refused on every table of the namespace.

A role can hold other roles, ten deep at most. Past some depth OpenFGA refuses to answer at all, so the catalog refuses the nesting instead.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/services/project_admins.py`
-->

---

# Bob asks the same, and is not in the role

![](assets/06-bob-1.svg)

<!--
The same graph and the same way up. The role holds Alice alone, so this branch ends. A single dead end is no answer yet: the namespace has a parent too.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# Further up only the admin may write, so Bob gets 403

![](assets/06-bob-2.svg)

<!--
The warehouse names nobody. The project has two relations that would do: admin and modifier. Harry is the admin, and there is no modifier.

Bob does have an arrow to the project, but it says member, and member gives no right to data. The walk to can_write_data does not even look at it. It lets Bob see that the project
is there.

Now every path has ended, and that is a no.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# A no looks everywhere, so it costs the most

![](assets/06-reads.svg)

Reads of OpenFGA's database for one check.

<!--
A yes stops at the first grant that is found. A no has looked at every rung on every level.

So the model is written for the no. Each level reads its own plain rungs, and asks the parent once. In the version where each rung asked the next one up, refusing one question on a table three namespaces deep
took 965 reads. It takes 67 now (OpenFGA 1.18.3).

The bars are medians of 30 checks of can_read_data on a table in one namespace, from OpenFGA 1.23.1's own log, with no cache, before the merge of December. The yes
varies, 4 to 10 for the first bar. The no was 36 every time.

Each check is sent with HIGHER_CONSISTENCY, past OpenFGA's caches. With the default it went on saying yes to a reader whose grant was gone.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/tests/test_each_level_adds_the_same_reads_to_a_refusal.py`
-->

---

# One grant on the warehouse opens every table beneath it

![](assets/06-reach.svg)

<!--
One tuple is stored: Alice, reader, warehouse research. The tables are not touched, and the one that is created tomorrow is open as well.

The other side of it: the higher the grant, the less you know of what it opens. And there is no way to except one table beneath it. To close one off, grant lower down.

A project has no reader rung. It gives its admin everything, and beside that two data rungs, modifier and describer. Reading a whole project's data should be a decision for each
warehouse.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0227-a-describer-sees-without-reading-and-a-modifier-runs-the-lifecycle-without-granting.md`
-->

---

# Each rung holds the ones below it

![](assets/06-ladder.svg)

<!--
Five rungs. A describer sees the name, the columns and the history, and no row. An owner is the one who grants.

A door asks for the act, can_drop, and not for the rung, modifier. So the model can change what a rung includes, and no door has to change.

Beside the ladder stand rungs that give one thing each, such as creator, maintainer, classifier and tagger. A pipeline that marks the version it vetted needs tagger, not modifier. An
owner has all of those, and still not can_vend_maintain: the credential that may delete old files goes to the maintenance account alone.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `docs/adr/0227-a-describer-sees-without-reading-and-a-modifier-runs-the-lifecycle-without-granting.md`
-->

---

# A grant follows the table, and not its name

![](assets/06-rename.svg)

<!--
In OpenFGA a table is its uuid. The catalog looks the name up on each request and asks about the uuid it finds.

So a rename writes no grant and loses none. And whoever makes a new table under the old name does not get Bob as a reader by accident. That is the
case that hurts when grants are held by name.

A move into another namespace does change something: the table's own grants stay, and what it inherits now comes from the new parent. That is why such a move asks for the right to grant, too.

Sources: `services/catalog/src/catalog/services/object_uuids.py`, `services/catalog/src/catalog/api/authz/object_grants.py`, `services/catalog/tests/test_a_grant_is_held_by_the_objects_uuid.py`
-->

---

# A stranger gets 403 for any name, real or not

![](assets/06-hidden-1.svg)

<!--
Two tables exist, and nothing is only a name somebody guessed. The stranger holds no grant in the warehouse, and gets the same sentence for all three: can_get_metadata required on table, and then the name they sent.

It tells them nothing about whether it exists. The operator can tell: in the audit record the name that holds nothing has the reason no_such_object.

Sources: `services/catalog/src/catalog/api/authz/decisions.py`, `packages/lakehouse/src/lakehouse/governed/audit_records.py`
-->

---

# For Bob, a hidden table and no table look the same

![](assets/06-hidden-2.svg)

<!--
Bob is a reader of recordings, so they see the namespace, and its listing shows them that one table. Had stations answered 403 and nothing 404, Bob could find each hidden table by
guessing names. So both get 404, in the same words.

On a table that Bob can see, the refusal says what is missing. An insert into recordings gets 403, can_write_data required.

The rule: 404 for whoever sees something above the name and not the object itself. A dropped table of that name counts too, if they could see it. If OpenFGA does not answer that second round of questions, the 403 stands.

Sources: `services/catalog/src/catalog/api/authz/decisions.py`, `services/catalog/src/catalog/api/authz/visible_pages.py`
-->

---

# With pass_grants, Bob hands on only what Bob holds

![](assets/06-pass-on.svg)

<!--
Bob is a reader and holds pass_grants on this table. The model says it in one line: can_grant_reader is manage_grants, or reader_effective and pass_grants.

Bob cannot take it back again. A revoke asks manage_grants, because a tuple does not record who made it. If Bob could revoke, Bob could revoke anybody's.

pass_grants is not inherited. On a warehouse it is about the warehouse's own grants, and makes nobody a delegate on the tables.

Captured, with the same roles.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/authz/grant_authority.py`
-->

---

# Frank grants to others, and cannot raise their own access

![](assets/06-own-access.svg)

<!--
Frank administers grants and has no right to the data. They may make Erin a reader. When they try the same for themself, the answer is 403: a grant may not raise your own access.

The model cannot say this, since no relation can express that the grantee is not the caller. So the catalog asks it in code after the check, also for a role that Frank is in.

Frank can still make a friend a reader. The rule stops one person acting alone, and the audit trail shows the pair.

An owner has manage_grants as well, unless managed access is switched on above. Then an owner keeps the data and loses the granting.

Sources: `services/catalog/src/catalog/api/authz/grant_authority.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# A timed grant stops counting, and nobody has to end it

![](assets/06-timed.svg)

<!--
The tuple holds when it was made and for how long. Each question brings the time it is asked at, and OpenFGA compares. No timer runs and nothing is deleted.

Captured: the same question with the clock three hours on, and five hours on.

A tuple that held the current time itself would never end, because the stored value wins. The catalog refuses to write one.

Today only an estate administrator makes a timed grant. The grant doors of a table, a namespace, a warehouse or a project take no time limit.

Sources: `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `packages/lakehouse/src/lakehouse/governed/fga_writes.py`, `services/catalog/src/catalog/api/v1/endpoints/access_admin.py`
-->

---

# Four hours of writing cannot be handed on for good

![](assets/06-for-good.svg)

<!--
Here is the trap. Erin may write for four hours, and holds pass_grants. If Erin could make Bob a writer now, Bob would still be one next year.

So the question for a grant is asked with the clock at the end of the year 9999. By then every timed right has ended, and what is still a yes is held for good. Erin gets 403, can_grant_writer
required.

For the same reason owner, manage_grants and pass_grants cannot be timed at all. Whoever held one for an hour could make a grant that lasts.

The axis is not to scale.

Sources: `packages/lakehouse/src/lakehouse/governed/fga_reads.py`, `services/catalog/src/catalog/api/authz/grant_authority.py`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`
-->

---

# Two admins remove each other, and each saw two admins

![](assets/06-admins-1.svg)

<!--
In this one Alice is an admin of the project as well. A project must keep one, or nobody could grant on it or delete it. Each request reads the admins, counts two, and finds nothing wrong with removing one.

The way out is the third line. A tuple holds a revision number, which gives nobody any right. Each change of the admins deletes the number it read and writes the next.

Why not a lock in Postgres? The admins are in OpenFGA, and the store that holds the truth has to decide. And no relation in a model can say "at least one".

Sources: `services/catalog/src/catalog/services/project_admins.py`, `docs/adr/0213-a-projects-administrators-are-everyone-its-admin-reaches-through-its-roles.md`
-->

---

# OpenFGA takes one: the other deletes a revision that is gone

![](assets/06-admins-2.svg)

<!--
OpenFGA applies a write whole or not at all, and refuses to delete a tuple that is not there. Alice's write came first, so revision:2 is gone, and Harry's whole write fails, with the removal of Alice in it.

The catalog reads again for Harry. Now Alice is the last one, and Harry gets 409: grant another admin first.

It counts people and not tuples. A project whose admin is an empty role has none, so changes to a role that holds admin move the same number.

Traced on two requests sent at once.

Sources: `services/catalog/src/catalog/services/project_admins.py`, `packages/lakehouse/src/lakehouse/governed/fga_writes.py`
-->

---

# After a revoke, the next request is refused

![](assets/06-revoked-1.svg)

<!--
Bob's token is still valid and still says who they are. It no longer opens this table, because the question goes to OpenFGA each time, past its caches.

A request that had already passed its check finishes.

Captured: the revoke, and right after it 403 on describe and 403 on a new credential. The axis is to scale. The five minutes before the revoke are an example.

Sources: `services/catalog/src/catalog/api/v1/endpoints/access.py`, `packages/lakehouse/src/lakehouse/governed/fga_reads.py`
-->

---

# A credential Bob already holds works until it ends

![](assets/06-revoked-2.svg)

<!--
A client that reads files directly gets a credential of its own, for one table (deck 4). The object store checks its signature and its end, and asks nobody. So it cannot be called back.

The default is 15 minutes, which is the shortest such an exchange gives. A deployment can set up to 12 hours, and pays for it here.

A writer's credential goes on in the same way, but the files they put there are not a commit. The commit asks the catalog, which says no.

If 15 minutes is too long, classify a column of the table. Then no client gets a credential for it, and every read passes the catalog.

That the old credential still opens files was not tried: it follows from how such a credential works.

Sources: `services/catalog/src/catalog/core/vending.py`, `services/catalog/src/catalog/api/v1/endpoints/credentials.py`, `chart/values.yaml`
-->

---

# A refusal leaves a record: who, what, where, answer

![](assets/06-record.svg)

<!--
This is Bob's refused insert, with four of its fields. The record also has the door it came through, the table's uuid, and the trace id that the caller got in the answer. By the uuid, one query finds a table's grants and refusals through all its
renames.

A yes is recorded too, and so are each tuple that is written and each read of rows. A listing says how many it left out, and not which.

A record travels as a log line, and a line can be lost. So each one is also counted, in the metric audit.records, and an alert compares that with what arrived. Writing the record in the same transaction as the act is not possible: the
tuple is in OpenFGA, and the rows are in the object store.

Sources: `packages/lakehouse/src/lakehouse/governed/audit.py`, `packages/lakehouse/src/lakehouse/governed/audit_records.py`, `docs/audit-records.schema.json`, `deploy/alerting/rules.yml`
-->

---

# What these rights do not cover

![](assets/06-limits.svg)

<!--
A reader reads every column. Classifying one decides how the bytes leave the store. It does not hide the column from a reader. There are no rights on single rows either. Put what must stay apart in a table of its own.

A branch has no rights of its own: who writes main writes every branch.

A token holds until it ends, since nobody asks the issuer about it. That is one more reason why it carries no rights.

Bob's grants stay when Bob's right goes, because a tuple does not say who made it. When somebody leaves, the estate administrator deletes the principal, which revokes every grant to that person. Those they made to others have to be looked up
in the audit trail.

Sources: `docs/adr/0148-classification-governs-delivery-not-column-reads.md`, `packages/lakehouse/src/lakehouse/governed/auth/model.fga`, `services/catalog/src/catalog/api/v1/endpoints/access_admin.py`, `packages/lakehouse/src/lakehouse/governed/oidc.py`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
