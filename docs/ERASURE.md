# Erase a person's rows

Deleting a row hides it. Lance keeps the older versions of the table, so the person's data stays in the files until
something removes it. An **erasure** is the catalog's record that it must go, with a deadline, and its proof that it has gone.

The work is shared. Your own job deletes and rewrites, on your own compute. The catalog says what is still left, removes the
old versions, and alone decides that the erasure is done.

## The steps

| | Who | What |
|---|---|---|
| 1 | You (`can_request_erasure`) | Record it: `POST /management/v1/table/{id}/erasure` with a `predicate` that finds the person's rows. The answer holds an `obligation_id` and the deadline. Nothing is deleted yet. **Keep the predicate**: the catalog keeps only a digest of it, and step 4 needs the same text. |
| 2 | Your job (`writer` and `maintainer`) | On main and on every branch: find the row ids of the rows and delete by them, `_rowid IN (...)`. |
| 3 | Your job | On each of those, drop the table's indexes, then compact with the deleted rows materialised, so that the files no longer hold them. |
| 4 | You (`can_maintain`) | Ask for the proof: `POST /management/v1/table/{id}/erasure/{obligation_id}/verify` with the same predicate. It removes the old versions that held the person, and the tags on them, and names whatever is left. |
| 5 | Your job | Do what the answer names, and verify again. Build the indexes again once the obligation is released. |

Recording one has two effects at once: deleted branches that could still be restored are gone for good, and Lance's own
cleanup settings (`lance.auto_cleanup.*`) are removed from the table.

## Is it done?

**A `200` does not say so.** Read two fields of the answer's `report`:

- `complete` is true when no version on any branch holds the person. Only then tell them that their data is erased.
- `settled` is true when nothing but the tags and branches in `pinned_by` still holds something. The obligation is then
  released. The catalog tells the requester and the table's owners, and after `catalog.erasure.releaseGraceDays` (7) it
  deletes those tags and makes those branches anew from main. Until then they still hold the person's data.

`GET /management/v1/erasures` lists the obligations of the tables you may maintain, the earliest deadline first, each with
what is still owed.

## When it stays open

`report.surfaces` names each place with what to do. The ones met most:

| The answer says | Why | Do |
|---|---|---|
| still answers the predicate | rows were missed, often on a branch | delete them there, by row id |
| holds the rows behind a deletion vector | they were deleted, and the files were not rewritten | compact with the deletions materialised |
| made by a delete whose filter names the subject | a version keeps the filter of the delete that made it, so `name = 'alice'` is itself a trace of Alice | commit once more on that branch, by updating one row for example, then verify again. Deleting by row id avoids it. |
| old values of a column that was retyped or dropped | they stay in the data file, where no query returns them | update the rows of the fragments it names, which writes them anew, then compact |
| keeps index segments nothing proves free of the subject | an index holds values of its own | drop every index, and build them after the release |
| `derived:<uuid>` | a table was made from this one, and the person may be in it too | record an erasure on that table, with this obligation's id in `follows` |
| held by retention | you asked for `retain_days` | verify again once they have passed |

## Write the predicate so that it finds the old rows too

- Name every column that holds the person, by the name it has now.
- Allow for null where a column was added later. Older versions have nothing in it:
  `name = 'alice' AND (city = 'Y1' OR city IS NULL)`.
- Look at `report.absent_columns` and `report.unasked_columns`: they name the columns that could not be asked everywhere. If
  one of them held the person, update the rows there and verify again, or record another erasure.
- A table with packed structs takes no delete. Drop that column first, or replace the table.

## What it does not reach

- **Copies and backups, and a bucket that keeps old versions of its objects.** They hold the rows until the platform lets them
  expire ([What the platform brings](OPERATORS.md)). Count that time in the date you promise the person.
- **A data file younger than seven days that no version names.** It may belong to a write that is still running.

The exact rules of each request stand in [the API](API.md), and the decision in
[ADR 0163](adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md).
