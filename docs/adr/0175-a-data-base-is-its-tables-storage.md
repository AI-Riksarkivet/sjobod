# 0175. A data base is its tables' storage: reached under the catalog's own identity, and reclaimed by maintenance (2026-10-24)

**Status:** accepted, amended by [ADR 0230](0230-the-catalogs-governance-records-live-in-postgres.md): base records and
data directories are rows.

## Context

A table may spread its fragments across approved data bases (`catalog.multibase.dataBases`), each table in its own
directory beneath a base. Lance lets a base carry credentials of its own (`base_<id>.<key>` options,
`lance_docs/lance/guide/object_store.md`), and its cleanup is root-scoped: measured on pylance 13.0.0,
`cleanup_old_versions` after an overwrite removes every superseded version and none of a base's files.

## Decision

- **A data base on the estate's store is its tables' storage, reached under the catalog's own identity**, as a table's root
  is. No base carries a credential of its own. A vend's one session grants the table's own directory in each base,
  read-only at every tier, plus delete at the maintain tier.
- **A base on another store or account is out of scope.**
- **Files in a data directory are deleted for a table only while the table's row holds the directory and no other base
  record needs it. The last record that names a directory ends it.** Another record needs a directory when a data directory
  it names, or its own location, equals it, contains it or lies beneath it. The record counts without a table's row too,
  because a deregister keeps the bytes and the table can be registered again. An external blob base is the operator's, and a
  clone's source is kept by the clone's tag, so an entry of either kind does not count.
- **A delete there lists first, and asks before each request to the store whether the table's row still stands.** Once the
  row has ended, another table may claim the directory. What it writes then is in no earlier listing, since Lance names each
  data file by a UUID.
- **No data base lies inside another**, and the catalog refuses to start with such a setting. A directory in one could
  otherwise hold a directory of the other, and the rest of it would stay when both tables ended.
- **Maintenance reclaims each table's data directories.** The expiry pass lists each directory the table's base record
  names as its own, subtracts every file a retained version of main or of any branch references, and deletes the rest once
  it is older than Lance's unverified-file age, 7 days. It deletes nothing in a directory that another record needs. A
  reclaim is audited and announced.
- **A deleted row's bytes on a base are reported, not rewritten.** pylance's `CompactionOptions` has no target base, so a
  rewrite would move the table's rows into its root, and the compaction gate refuses such a table.
- **Every path that ends a table with its bytes deletes its data directories before the record that names them goes.**
  Which directories go is settled in one transaction, once the table cannot come back: when its drop is released from the
  trash, when a table without data is dropped for good, and when a warehouse is deleted with its bytes. The table's row
  first claims each directory that its record names and no other table's row overlaps. Each one that another row holds or
  another record needs is then struck from the record and logged. So when two tables that name one directory end at the
  same moment, one of them still has it and deletes it.
- **A warehouse's purge also ends each base record in its bucket that no table's row holds, its data directories first.**
  Such a record gets a row for that time, so that no table is registered over a directory while its files go. A table that
  still has its row there, because a change of it is unfinished, stops the purge before the bucket is emptied when its
  record names a data directory, and the purge is sent again.

## Consequences

- The store must grant the catalog's and maintenance's identities on every data base's bucket.
- A writer that stages fragments on a base and commits more than 7 days later loses them, as Lance's own reclaim of `data/`
  would have it.
- An erasure keeps naming a deleted subject's bytes on a base until a compaction can rewrite them there.
- A registration can claim a directory and then fail while another table that names the directory ends. The files in it then
  stay, and no record names them.
