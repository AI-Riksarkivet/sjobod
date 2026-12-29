---
marp: true
theme: sjobod
paginate: true
lang: en
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 3 of 13" -->

# Lance, underneath

## A table is files, and one conditional write is the commit

<!--
What a Lance table is on disk, and how it changes. Sjöbod adds nothing to the format. The deck assumes deck 1 only.

The listings, sizes and errors were captured on 2026-12-29 with pylance 15.0.0. The files are those of one small table of recordings on a local disk. The
races against a store ran on the test suite's stand-in for S3 (moto). Where a number needs a larger table, the note says so.
-->

---

# A version is a file that lists files

![](assets/03-overview.svg)

<!--
The whole format in one picture. The directory is the table; no server and no database stands beside it. A reader opens one file, the manifest of
the newest version, and it names every other file the reader needs.

A manifest groups the files by fragment. A fragment is some rows: one or more data files, and at most one deletion file that says which of its rows to
skip.

The manifest also holds the schema, the fragments' row ids, the indices and the flags that say what a library must understand to open the table.

A table format on top of Parquet usually keeps the pointer to its newest version in a catalog's database. Here the store's listing is the pointer.

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/format/table/layout.md`
-->

---

# A create writes the rows, then the list

![](assets/03-changes-1.svg)

<!--
From here on, this directory is the stage. At the top the versions, below them the files, and an arrow for each file a version names.

Three recordings, one data file of 855 bytes, one manifest of 564. The rows are written first and the list last, on purpose.

"The list" is the manifest. Two things are left out of the picture. Each commit also writes a small file to `_transactions/`, which says what the operation was. And on a local
disk Lance keeps `_versions/latest_version_hint.json`, which only saves a listing.

The real names are random: the data file is called `1101100100….lance`.

Sources: `lance_docs/lance/format/table/layout.md`, `lance_docs/lance/format/table/transaction.md`
-->

---

# An append adds a file, and version 2 names both

![](assets/03-changes-2.svg)

<!--
Two more recordings. The first data file was neither read nor written. Version 2 is a complete list, not a difference from version 1: whoever opens it needs no
other version.

Version 1 is still there and still names one file: the pale arrow. In each of the next pictures the pale arrows are those of the version before.

Each append makes at least one new fragment. That is cheap now and costs later, which comes near the end.

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/format/table/transaction.md`
-->

---

# A delete writes down which rows to skip

![](assets/03-changes-3.svg)

<!--
delete("recording = 'r-002'"). One new file of 634 bytes in `_deletions/`, and a new manifest. The data file is untouched, and r-002 is still in it.

The deletion file holds positions in the fragment, counted from 0. Here it is [1]. Its name says which fragment it belongs to and which version was read:
`0-2-9910015342815943168.arrow`. When many rows are gone it is a compressed bitmap instead, with the ending `.bin`.

So a delete does not erase. How a person's rows really leave the store is deck 9.

A delete that takes every row of a fragment writes no deletion file: the new version leaves the fragment out.

Sources: `lance_docs/lance/format/table/index.md`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# An update skips the old row and writes a new one

![](assets/03-changes-4.svg)

<!--
update({"station": "'quay'"}) for r-003. The whole row is written again in a new fragment, also the columns that did not change. A row with a vector in it
takes the vector along: in a table of 200,000 rows with 128 floats each, changing one string in 202 rows wrote 120 kB.

The fragment gets a new deletion file with both rows, [1, 2]. The earlier one stays, because version 3 names it.

The format can also rewrite one column in place of whole rows. pylance's `update` did not do so here.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/format/table/index.md`
-->

---

# A compaction writes one clean file and removes nothing

![](assets/03-changes-5.svg)

<!--
compact_files(). Four living rows from three fragments, in one new file with nothing to skip. The table is now one fragment, and the disk holds both copies.

Version 5 is pale because it changes nothing: the compaction reserves the number of its new fragment in a commit of its own, and that version
names the same files as version 4.

Compaction is the one change here that costs what the table costs. On 200,000 rows, 104 MB, it wrote 106 MB, and the directory then held 213 MB.

Who decides that it is time, and who removes the old files, is deck 8.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/guide/performance.md`
-->

---

# Version 1 still opens, since its file never changed

![](assets/03-old.svg)

<!--
lance.dataset(uri, version=1) gives three rows, with r-002 in them and r-003 as it was. All six versions open, with 3, 5, 4, 4, 4 and 4 rows.

This needs no copy and no log to play back. No operation writes over a data file, a deletion file or a manifest, so an old list stays true for as long as its
files are there.

It also means that a reader in the middle of a long scan is not disturbed. Whatever is committed meanwhile, its version names the same files.

What ends it is a clean-up of old versions, or somebody with the bucket's key who puts other bytes at a used name. Lance's own names are random.

Sources: `lance_docs/lance/format/table/versioning.md`, `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`
-->

---

# A writer that dies leaves a file that no version names

![](assets/03-dead.svg)

<!--
This is why the list comes last. The job wrote r-006 and was killed before version 3. A reader opens version 2 and sees five rows. Half a write is never visible,
and there is nothing to repair.

Nobody finishes the job's work either. It has to send its rows again, and the lost file is litter until somebody sweeps it: deck 8.

A reader never finds rows by listing `data/`. So litter costs space and gives no wrong answers.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# Names count down, so the newest version is listed first

![](assets/03-names.svg)

<!--
S3 lists names in alphabetical order. Named by its number, version 10 comes between 1 and 2, and a reader must fetch the whole listing to know that it is the
newest. So Lance takes the largest 64-bit number and subtracts: the newest has the smallest name, and one request finds it, however many
versions there are.

There is no "current" pointer that a writer would have to move, and so nothing that can point to the wrong place.

The upper row is Lance's older scheme, V1. pylance writes the lower one, V2, and Sjöbod reads both.

Not every store lists in order; a local disk does not. There the reader looks through the listing, or starts from the hint file.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/format/table/layout.md`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`
-->

---

# Two appends meet only at the version's name

![](assets/03-appends-1.svg)

<!--
Alice and Bob both read version 2 and both append. Their data files have random names and cannot collide. Nothing is locked, and neither knows of the other.

They meet at one point: both lists are to be version 3. The put of a manifest carries `If-None-Match: *`, so the store creates that name once.

A store without such a condition needs something else that decides, such as a rename that does not replace, or an external manifest store.
Sjöbod's catalog is one of those and still puts the final name with the same condition: deck 4.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/guide/object_store.md`
-->

---

# The loser writes a new list and keeps its rows

![](assets/03-appends-2.svg)

<!--
Bob got 412. Captured at the store: he read Alice's manifest, listed the versions again, and put his transaction file and a new manifest, number 4. His data
file was not sent a second time. For a gigabyte of rows this is the difference that matters.

The new list names Alice's file too, and Bob's fragment and rows get their numbers only now: his row got row id 4 and not 3.

This is called a rebase. A commit tries it up to 20 times before it gives up.

It works because Alice's transaction says what she did. For an append it hardly matters. For other pairs it does, and those are next.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# Two deletes in one fragment write one file each

![](assets/03-deletes-1.svg)

<!--
Both read the same version. Alice deletes r-001, Bob r-003. A fragment has at most one deletion file in a version, so these two files cannot both be named.

If the second commit simply replaced the first, r-001 would be back.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/format/table/index.md`
-->

---

# Both land, because the loser writes a third

![](assets/03-deletes-2.svg)

<!--
Bob's commit finds Alice's transaction, sees that it touched his fragment, reads her deletion file and writes one with both rows. Afterwards three deletion files lie in
the directory, [0], [2] and one with both, and only r-002 is left.

An update beside a delete works the same way, since an update deletes the old row.

On the same row it does not: there is no merge of two opinions. The second starts over on the new version, up to 10 times (`conflict_retries`). Two updates
of one row therefore both succeed, and the later one stands.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# While a compaction copies, Alice deletes a row

![](assets/03-copies-1.svg)

<!--
The other kind of pair. A compaction reads its fragments and writes all living rows to a new file, which can take long. It began before Alice's delete, so
r-002 is in its copy.

Alice's delete is small and is committed at once.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# If the copy landed, the deleted row would come back

![](assets/03-copies-2.svg)

<!--
So Lance refuses it: "This Rewrite transaction was preempted by concurrent transaction Delete at version 3. Please retry." The copied file stays behind as litter,
and the compaction has to be run again from the start.

The other way round, with the compaction first, Alice's `delete` reads the new version and finds the row again by itself. Both land.

An append beside a compaction lands in both orders, because it touches no old fragment. So a table that only grows can be compacted at any time, and one that
is updated all day can starve its compaction.

An added column conflicts with nearly everything, since it touches every fragment. An overwrite lands after anything, and an append that lost to an overwrite
is not retried: "incompatible".

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# A row moves, and its id stays

![](assets/03-moves.svg)

<!--
r-003, followed through the versions from before. Its address is the fragment and the position in it, and each rewrite changes that: by the update, then by the
compaction. Its row id is 2 in all of them. The manifest keeps the list of ids for each fragment.

That is what a stored reference needs. It also lets Lance say which rows changed since a version: each row has the version that made it and the one that last
changed it, and a compaction changes neither. In the catalog that is the door `changes`.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `lance_docs/lance/guide/row_ids.md`, `docs/API.md`
-->

---

# Without stable row ids, a compaction renumbers the rows

![](assets/03-unstable.svg)

<!--
Without them `_rowid` is the address. 8589934593 is fragment 2, row 1: two times 2^32, plus one. Somebody who had noted 2 gets an error, "belongs to
non-existent fragment: 0", or no row from a filter.

The setting is `enable_stable_row_ids=True`, on the first write. pylance leaves it off by default, and later is too late: an append that asked for it left the
table without, and gave no error.

Sjöbod's catalog sets it when it creates a table, and refuses to register one without it. Such a table has to be written anew.

Sources: `lance_docs/lance/guide/row_ids.md`, `lance_docs/lance/format/table/row_id_lineage.md`, `services/catalog/src/catalog/services/table_bases.py`, `services/catalog/src/catalog/services/tables/creation.py`
-->

---

# A new column is a new file beside each fragment

![](assets/03-grid.svg)

<!--
add_columns({"minutes": "seconds / 60"}). Fragments cut the table by rows, and files cut a fragment by columns. So a table grows in both directions without a rewrite.

This is what makes features cheap. In a table of 200,000 rows, 98 percent of it vectors, the new column wrote 1.6 MB and did not read the vectors.

A field that no file of a fragment holds reads as null, so an empty new column costs a manifest. A dropped column costs a manifest too, and its
bytes stay in the file.

The price is on the previous slides: this commit lists every fragment, so it loses to an append that came first, and Lance does not retry it for you.

Sources: `lance_docs/lance/guide/data_evolution.md`, `lance_docs/lance/format/table/index.md`
-->

---

# A large value gets a file of its own

![](assets/03-blobs.svg)

<!--
A blob column, `lance.blob_field("audio")`. The row holds a descriptor: which kind, which file, where and how long. The size decides where the bytes go. The limits
are Lance's defaults, and each column can set its own.

Reading all four rows read 185 bytes and no audio. `take_blobs` then gives a file object, and 1,000 bytes from the middle of the 6 MB cost one read of
512 KiB.

In a plain binary column the bytes lie in the data file, and every rewrite of the row copies them.

A value can also point at bytes outside the table. Then the catalog has to have approved the place.

Sources: `lance_docs/lance/guide/blob.md`, `lance_docs/lance/format/table/blob.md`
-->

---

# An index leads straight to the row

![](assets/03-index-1.svg)

<!--
A BTREE on `id`, in a table of 200,000 rows with a vector of 32 floats in each. The question `id = 150000` read 73 KB in 15 reads. Without the index it
read 2 MB.

An index is more files, under `_indices/`, and one entry in the manifest. The entry says which fragments it was built on.

Other kinds: BITMAP for few values, INVERTED for full text, and the IVF family for vectors.

Sources: `lance_docs/lance/format/index/index.md`, `lance_docs/lance/guide/scalar_indexing.md`
-->

---

# It knows nothing of fragments that came later

![](assets/03-index-2.svg)

<!--
Two appends of 20,000 rows. Neither waited for the index. The answer is still right, since Lance reads the uncovered fragments itself, and that read all their
columns: 5,652 KB instead of 73.

After `optimize_indices()` it is 73 KB again. A vector search does the same: it asks the index, scans the new fragments, and merges.

So a slow search after a busy week is often this. `index_stats` counts it: num_unindexed_rows, here 40,000.

Sjöbod builds no index and answers 406 to a request for one. A job of yours builds it, and maintenance says which has fallen behind: deck 8.

Sources: `lance_docs/lance/format/index/index.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# A tag keeps a version and every file it names

![](assets/03-tag.svg)

<!--
A tag is a file of 175 bytes, `_refs/tags/vetted.json`, with the number of a version in it. It copies nothing.

Here old versions have been cleaned up. Version 4 stays because of its tag, and with it its three data files and its deletion file. Only what no kept version names is
gone.

pylance's `cleanup_old_versions` stops with an error when it meets a tagged version, unless it is told `error_if_tagged_old_versions=False`. Then it
does what the picture shows.

A pipeline that has checked a version tags it, and its readers open the tag. A tag can be moved, so it is a name and no proof.

Sources: `lance_docs/lance/format/table/branch_tag.md`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# A branch reads the old files and writes beside them

![](assets/03-branch.svg)

<!--
create_branch("try", version 4) wrote a manifest of 705 bytes and no rows. An append on the branch became version 5 there and put its data file under the
branch's directory. The main line has a version 5 of its own and saw nothing.

Commits on a branch race only with each other. So a job that rewrites much can work on a branch while others append to main.

Lance has no merge as git has. Good rows are written to main as an ordinary write.

Sources: `lance_docs/lance/format/table/branch_tag.md`, `lance_docs/lance/format/table/layout.md`
-->

---

# Cleaning up a source can break a clone it cannot see

![](assets/03-clone.svg)

<!--
A shallow clone is a branch in another directory: one manifest that names the source's files. Nothing is written at the source, so the source does not know.

Here version 2 was cloned, then the source was compacted and cleaned up. The source is fine. The clone still opens and then fails at the first read: "Not found".

It takes both steps. A compaction or an overwrite makes the source's newest version stop naming the cloned files, and a clean-up then deletes them. After appends
or a small delete the newest version still names them, and the clone reads on. Tried on pylance 15.0.0.

A tag on the source's version prevents it. For a clone that is registered in Sjöbod, the catalog puts that tag there and releases it when the clone ends.

A branch does not have this problem: it lies in the table's own directory, where a clean-up can see it.

Sources: `lance_docs/lance/format/table/layout.md`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# One append at another file version marks the table forever

![](assets/03-flag.svg)

<!--
A manifest carries flags for what a library must understand before it may read the table. A library that meets a flag it does not know must stop. That is good: one that had
never heard of deletion files would give out deleted rows.

2 is stable row ids. 256 is data files of mixed versions, and it came from one append with `data_storage_version="2.1"` to a table at 2.2. pylance commits it
without a word. An update, a merge and a compaction that name another version do the same.

Nothing takes the flag away: not a compaction back to 2.2, a clean-up, an overwrite, or a restore of version 1, which never had it. All tried on pylance 15.0.0.
The way out is a new table.

Older libraries can no longer open the table; pylance 11 is one. Sjöbod's maintenance leaves such a table alone.

So name the file version at create and never afterwards. An append that names none takes what the table has. The catalog answers 400 to a commit that would set the flag.

Sources: `lance_docs/lance/format/table/versioning.md`, `lance_docs/PROVENANCE.md`, `packages/lakehouse/src/lakehouse/lancekit/features.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# Each version repeats the whole list, so tiny appends add up

![](assets/03-lists.svg)

<!--
One thousand appends of one row. Each white-edged step stands for about eighty versions, and the two areas are to scale. The first append's manifest has 580
bytes, the last one's 121,838, about 121 bytes for each fragment. Together the lists are a hundred times the rows.

It is the price of opening a table with one read. A chain of differences would make commits cheap and opening slow.

Reading suffers too: a scan of the 1,001 rows took 1,001 reads, and after a compaction one.

So collect rows and append them in batches. If you cannot, compact often.

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/guide/performance.md`
-->

---

# With the bucket's key, anyone can commit

![](assets/03-key.svg)

<!--
Lance keeps one table whole. It does not know who you are. Mallory drops a column that others rely on and writes Alice's name into the transaction, and to the
format this is a good version 7.

Other things it leaves to somebody else: a commit covers one table, so two tables cannot change together. A deleted row's bytes stay in the old files.
And a data file is put without a condition, so whoever has the key can put other bytes at a used name.

In Sjöbod no client gets a credential that can put a final manifest. How the ordinary library still works is deck 4.

Two tables at once is not solved in Sjöbod either.

Sources: `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `lance_docs/lance/format/table/transaction.md`
-->

---

# What to remember

![](assets/03-keep.svg)

<!--
If you take one habit home, list a table's directory before and after a write. Everything in this deck is visible there.

Three kinds of file are written over: the hint for the newest version, a tag that is moved, and the transaction file of a commit that lost and is sent again.
None of them holds rows.

A row keeps its id only in a table created with stable row ids, which every table the catalog creates is.

Sources: `lance_docs/lance/format/table/layout.md`, `lance_docs/lance/format/table/row_id_lineage.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?
