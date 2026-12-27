# 0163. An erasure is an obligation a bring-your-own job fulfils and the catalog verifies (2026-10-15)

**Status:** accepted, amended by
[ADR 0178](0178-an-erasure-is-held-until-every-table-derived-from-it-has-an-obligation.md) (the obligation is also held
until every derived table has one of its own) and by
[ADR 0230](0230-the-catalogs-governance-records-live-in-postgres.md) (obligations and releases are rows).

## Context

Rewriting a table to remove a subject is table-sized work, which the lakehouse does not run
([ADR 0162](0162-the-lakehouse-builds-nothing-maintenance-decides.md)). What the catalog must keep is the proof. An
erasure that reports success while a branch, a tag, a deletion vector or an index segment still holds the subject has not
erased it, and only the catalog reads every ref's history on bytes.

## Decision

1. **The erasure door records an obligation and commits no data.** `POST /management/v1/table/{id}/erasure` plans the
   predicate on main, so one Lance refuses answers 400 with nothing recorded. It disarms auto-cleanup on every ref, since
   `version/create` refuses a commit that arms it, records the obligation and answers 202. The obligation holds the
   table, the SHA-256 of the predicate's exact text, `retain_days`, each ref with its head version, the requester and a
   deadline (`catalog.erasure.deadlineDays`, 30 days, GDPR's month). The predicate itself is never stored, because it
   names the subject.
2. **A bring-your-own job rewrites**, holding `writer` and `maintainer`. On each ref, branches included, it deletes the
   subject's rows by row id, so the history records ids and never the identifier; compacts every fragment that held them;
   updates the rows of every fragment whose files keep old values of a retyped or dropped column, which writes them anew;
   and drops every user index. It rebuilds its indexes once the obligation is released.
3. **The catalog verifies, and only its own reading releases the obligation.**
   `POST /management/v1/table/{id}/erasure/{obligation_id}/verify` takes the predicate and refuses one whose digest is
   not the obligation's, since a predicate nothing matches would verify clean. It then:
   - judges every ref's head on bytes: rows that still answer, rows behind a deletion vector, old values of a retyped or
     dropped column, and index segments nothing proves free of the subject. Every probe reads the data and never a scalar
     index, because an index rebuilt after the delete hides a row the deletion vector still covers;
   - takes no index segment committed after the obligation was recorded as proof. Its provenance is written by whoever
     commits it, so a job could commit a copied segment as freshly built;
   - drops the tags pinning the subject once every head is clean, reclaims each clean ref with the obligation's
     `retain_days`, and verifies every retained version of every ref. A tag on a damaged version is dropped too, since the
     version may hold the subject. A store that does not answer says nothing of a version, so it costs no tag.
   The obligation is released when every head is clean and only the refs it names hold a residual. Those refs are released
   after the notice of [ADR 0138](0138-an-erasure-rebases-a-pinning-branch-after-a-seven-day-notice.md). Otherwise it
   stays open with every open surface named.
4. **A missed deadline is visible, and nothing acts on it.** `GET /management/v1/erasures` lists the obligations a caller
   may maintain, with `overdue` set on one open past its deadline. The catalog never does or retries the job's work.

## Alternatives considered

- **The catalog keeps the rewrite.** Table-sized work on the pods that serve every request.
- **Release a branch that holds the subject** by deleting and recreating it. It loses every row the branch wrote, not only
  the subject's.
- **Store the predicate for the catalog to verify with on a clock.** The identifier would sit in the catalog's own
  records.
- **Prove a job's index segment by reading its keys.** It needs a reader per index type and index-sized reads on a catalog
  pod, and every type without a documented file layout would still need dropping.

## Consequences

- An erasure needs the owner's own compute. A table no job erases is listed overdue once the deadline passes.
- The table's queries run without its user indexes from the job's drop until the rebuild.
- What a query of a version returns is the requester's to name in the predicate, so a renamed column is looked for
  only under the name it has now. What no query returns is the verification's to find, by the ids and names in the
  data files. A dropped or renamed column that nothing shows to be another one is asked the predicate too, so a chance
  match can cost a clean version its tag, and so can more old columns than the check tries in one fragment, and a list,
  struct or map that lost a field, had one retyped or renamed, or had its values updated in place, a dropped or renamed one
  of a type that Lance can have changed into today's included. Not found are an old
  value that cannot be cast to the type the column has now, and a row that matched while a column was null and whose
  files have a value for it now. Nor is a value in a packed struct that lost a field, since every read of it returns
  another field's values (pylance 15.0.0).
  Two more things no file shows, and they are not found: that a column had the predicate's name at another time than
  when its file was written (a compaction writes files anew with the names of that day), where the newest version
  still has it or the predicate's own column stands beside it, and which column an overwrite moved. The report names
  the old columns in which the subject was not looked for, so that whoever knows the table's past can act on one.
- A column that a version does not have counts as null there. A predicate that asks it for a value finds no row of that
  version, and the report names the column. The verification does not guess which condition names the person: the requester
  allows for null in the predicate where a column was added later.
- A residual the requester's `retain_days` window keeps leaves the obligation open; a verification after the window
  releases it.
