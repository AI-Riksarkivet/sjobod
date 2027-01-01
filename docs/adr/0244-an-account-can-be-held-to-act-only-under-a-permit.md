# 0244. An account can be held to act only under a permit (2027-01-01)

**Status:** accepted and built, with the doors that read open to permits: describe and exists, the lists of namespaces and of
tables, a table's versions, its rows, the credential that reads its files, and the question what the permit allows; and two
that write, insert and merge-insert. No other door accepts one yet. Adds a header to those
[ADR 0067](0067-the-three-mesh-headers-stay-in-the-spec-document-and-the.md) counts.

## Context

A program that works for people under a machine account of its own holds what the account was granted, whoever it works for
at the moment. The catalog cannot tell one person's task from another's, and the account must be granted the sum of what
all of them may reach. Handing the program the person's own token is worse: it then holds everything the person holds.

A permit narrows this. A person lets one machine account act for them, on named tables or namespaces, at a named rung, for
a limited time.

## Decision

1. **The rule is the account's, and git declares it.** `auth.permitOnly` names the machine accounts that act only under a
   permit. The catalog refuses each of their requests that presents none, whatever the account was granted, with one 403 at
   every door, before the body is read. An account that also works on its own needs a second account.
2. **The declaration is read at each request of a machine account.** A changed list holds at the next request once the kubelet
   has refreshed the mounted file, with no restart. Where the file cannot be read, every machine account is answered 503,
   since nobody can tell which of them the list names. People are not affected, and no request asks the database or OpenFGA
   anything more.
3. **A permit is a row of the catalog's database, and its id travels in one header, `x-lance-permit`.** The name follows
   `x-lance-originator`. The Lance Namespace spec defines no such header, so it stays in the published OpenAPI as ADR 0067
   requires, at the open doors. The id proves nothing about who calls: the account's own token does, and a permit counts
   only for the account it names. An account the declaration does not name may present one too, and is then held to it.
4. **Under a permit the answer is the AND of three:** the permit covers the object at the rung asked, the account holds the
   right, and the person holds it at that moment. What the permit covers is told from its row and the uuids of the
   namespaces above the object; the two principals are asked in one batch at OpenFGA. `can_get_metadata` needs the rung
   `describer`, `can_read_data` `reader` and `can_write_data` `writer`. Every other relation, a project, a warehouse and the
   estate are covered by no permit.
5. **A door is closed to permits until it is listed as open**, by method and route template
   (`catalog.api.permit_gate.OPEN_DOORS`). A closed door refuses without reading the permit.
6. **Who asks is one typed value** (`lakehouse.governed.asker.Asker`): the principal and the permit it acts under. Every
   question about a caller takes it in place of a principal's key, so a call that forgets the permit does not type-check.
   A question that no permit narrows, as a list of objects, refuses under one.
7. **A refusal tells the account about its own permit alone.** A permit that does not exist and one of another account are
   answered alike, 403 code 15, after the same database statement. The account's own permit that no longer stands is 403
   code 15 with the `type` of `PermitEndedError` and the member `permit_state`, `ended` or `expired`: the spec has no code
   for it, and ADR 0226 lets an error subclass the spec's own and carry members. An object that the permit does not cover,
   the account may not see or the person may not see is answered as a hidden name is. Which of them it was stands in the
   audit record, which names the account as subject and the permit and the person beside it. The record of the sign-in, a
   refused one too, names the permit presented.
8. **A storage credential given under a permit reads one table for at most 900 seconds.** The store knows nothing of a
   permit, and a credential it gave cannot be taken back. So a describe gives one only where the permit, the account and the
   person all reach the table's rows, for the shortest time a store gives one, whatever `vending.ttlSeconds` says, and for
   reading also where all three hold `writer`. Where less than that is left of the permit, a describe that asks for a
   credential is refused and one that does not ask is offered none. The permit is read once more right before the store is
   asked, since opening the table comes between. A permit ended before its time leaves a credential already given working for
   what is left of its 900 seconds. No credential opens another table, with a permit or without. One for a clone would open its
   whole source where an entry of `catalog.multibase.dataBases` holds the source's root, so a clone's rows are read through the
   catalog.
9. **Time and an outage tell no more than the words do.** Under a permit a name that holds nothing is asked about as an object
   without grants in its place would be, so a hidden and an absent name put the same questions to OpenFGA, and both are
   answered 503 while it is down. An absent table's row is looked for as a hidden one's is, so the two also cost the same
   number of database statements. Names of as many parts are alike, and a longer one costs more whatever it names. That holds
   for every object the permit does not itself name. One it names is asked about by its uuid, so an outage answers 503 where the object stands and 403 where it is gone: whoever holds such a permit was given
   that object by name. A table or namespace that no uuid identifies counts as absent there: its own 409 would
   tell that it exists.
10. **A request whose `Connection` names a header that it carries is refused, 400 code 13**, unless the header is one of the
    connection's own (RFC 9110 § 7.6.1, and `HTTP2-Settings`). Every hop drops such a header, and the catalog is one before
    its rows pods (ADR 0239): without the permit the request would be judged by all that its account holds. The rule is for
    every header and not for a list of those the catalog reads, since a header added later would be missing from the list
    unnoticed. It holds at every door and in every pod. What a proxy in front has dropped the catalog cannot see, so an
    account that must be held to permits is named in `auth.permitOnly`.
11. **An answer remembered under an `Idempotency-Key` stays with the permit it was made under.** A key is held to its caller by a
    digest of the caller's name, and under a permit that digest is keyed by the permit's id. So a key used under one permit is
    unknown under another and under none, and a resend under a new permit writes again.
12. **A list under a permit starts from the permit.** It names at most 20 objects, so a list looks those up and asks about
    them, and never asks OpenFGA what the account or the person sees in the whole estate. What a covered namespace holds
    is listed from that namespace. The warehouse and the namespaces above a covered object are listed too, as they are to a
    person who reads that object alone. An answer says nothing of what it left out. A page token is sealed with the permit
    it was made under, and is refused, 400, under another permit or none.
13. **Some doors that read stay closed.** `GET /management/v1/tables` also answers deletion protection and filters by
    label, which no rung of a permit covers; `GET /v1/table` gives the same names. The question about many objects at once
    (`POST /management/v1/access/my-permissions`) asks nothing about an absent name, so under a permit it would tell a
    hidden name from an absent one.
14. **Every record of a write names the account, the person and the permit.** The account stays the author. The commit carries
    the other two as the transaction properties `sjobod.person` and `sjobod.permit`, the provenance row in `person` and
    `permit`, the lineage event in `sjobod_lance.originator` and `sjobod_lance.permit`, and the audit records as at every door.
    The row that holds the author of a commit (ADR 0187) keeps both, so an event made later from it names them too. All come
    from the permit's row: `x-lance-originator` is ignored under a permit. A client's own commit that carries either property is
    refused, 400 code 13, and without a permit no record holds one, so a claimed person is never taken for a proven one.
15. **A request is judged when its body has arrived, and a write also when its turn comes.** The permit is read at the headers,
    and at every door that takes a body again once the body is in, before the grants are asked (`route_guard.authorize`). So one
    that ends while a long body arrives reads and writes nothing. A write then waits for its turn and tries up to ten versions,
    and the permit is read before each try: one that ends after that read stops the next try and not the one begun. The
    grants of the account and the person are not asked again, so a grant taken back while a write waits does not stop it. Such a
    write can land until the request is answered 503, after `LANCE_REQUEST_DEADLINE_SECONDS` (300 by default), and a commit that
    Lance has begun by then can still land.
16. **The tables a write says it read are asked about as the table it writes is**: the permit, the account and the person must all
    reach their rows. One of them that any of the three may not read is refused in the words of one that does not exist.

What a request costs, counted at `POST /v1/table/{id}/exists` for a machine account:

| Request | Database statements | Calls to OpenFGA |
| --- | --- | --- |
| without a permit, before and after this change | 2 | 1 check |
| under a permit | 4 | 1 batch of 2 checks |

Two of the four read the permit, before the body and after it.

A refused name costs more, counted at a table's describe and exists where the permit covers the namespace and the account sees
it through another table alone:

| Refused request | Calls to OpenFGA before | Calls now |
| --- | --- | --- |
| without a permit, hidden | 1 check, 2 batches and the lists | 1 check, 1 batch and the lists |
| without a permit, absent | 1 batch and the lists | the same |
| under a permit, hidden | 3 batches and the lists | 2 batches and the lists |
| under a permit, absent | 1 batch and the lists | 2 batches and the lists |

The doors that read, each for one allowed request of an account under a permit on the namespace, which holds two tables and
no namespace:

| Request | Without a permit, before and after: statements, calls | Under a permit: statements, calls |
| --- | --- | --- |
| a table's versions | 3, 1 check | 4, 1 batch |
| a table's row count | 2, 1 check | 4, 1 batch |
| a table's describe with a credential | 2, 2 checks and 1 batch | 5, 2 batches |
| what the caller may do with a table | 1, 1 check and 1 batch | 2, 2 batches |
| the warehouses (`GET /v1/namespace/$/list`) | 1, 1 list | 2, 1 batch |
| the namespaces in a namespace | 0, 1 check | 2, 1 batch |
| the tables in a namespace | 1, 1 check and 1 batch | 3, 2 batches |
| the tables of the estate (`GET /v1/table`) | 1, 1 list and 1 batch | 2, 1 batch |
| an insert or a merge-insert of two rows | 9, 1 check | 12, 1 batch, and 1 statement for each further try |

So an absent name under a permit costs one batch more than it did; the other way to make the two alike is to ask about the
namespaces above in the first batch, which every allowed request would pay for. Without a permit a hidden name still costs one
check more than an absent one, and time can tell them apart: asking it of absent names would add that check to each of them,
at every door.

## Consequences

- An account named in `auth.permitOnly` can read what its permit covers and add rows to it. It makes, changes and drops no table
  until more doors open.
- An insert with `mode=overwrite` replaces a table's rows, and asks the rung `writer` as it does without a permit.
- While a release that brings this is rolled out, a pod of the release before can announce a commit whose own pod stopped. Its
  event names the person without the permit, and its provenance row neither. The commit itself holds both.
- A query is judged once, before its rows are read, in the pod that reads them. Its answer begins within
  `LANCE_REQUEST_DEADLINE_SECONDS` (300 by default) or is a 503, and an answer that has begun runs on past the permit's end.
- A list under a permit on a namespace reads that namespace's warehouse, so it fails while the warehouse's bucket cannot be
  read.
- A door added later refuses every permit until it is listed, and a test walks the mounted routes to hold that.
- An unreadable declaration also stops maintenance's and the operator's requests until the file reads again.
- A request of a machine account reads one small file more.

## Alternatives considered

- **A mark on each grant.** One grant made without the mark would be a way past the rule, and `owner` and `manage_grants`
  take no condition in the OpenFGA model.
- **Not ready while the declaration is unreadable.** That would stop people too, and a fault in a file they do not depend on
  would take the whole catalog out of service.
- **Admitting machine accounts while it is unreadable.** An account held to a permit would be let in by a broken file.
- **A task as a principal in OpenFGA**, with a grant on each object that expires, as
  [OpenFGA's page on agents](https://openfga.dev/docs/modeling/agents/task-based-authorization) models it. What a permit
  gives is the same: nothing at first, named objects for a time, one account, and a check of the person beside the account's.
  The permit is a row instead, so that the offboarding of its person or its account ends it in the same transaction, a list of
  permits is one query, and no grant is left behind in OpenFGA to clean up. OpenFGA still answers what the two principals hold.
