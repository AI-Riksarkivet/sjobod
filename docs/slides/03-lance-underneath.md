---
marp: true
theme: sjobod
paginate: false
lang: en
title: "Lance, underneath"
---

<!-- _class: lead cover -->
<!-- _footer: "How Sjöbod works · 3 of 13" -->

# Lance, underneath

## A table is files, and one conditional write is the commit

<!--
What a Lance table is on disk, and how it changes. Sjöbod adds nothing to this format: every table in it is one that any
Lance library can read. The deck needs deck 1 and nothing else.

The listings, sizes, versions, flags and errors were made on 2026-12-27 with pylance 15.0.0 on a local directory, except the race
on "One conditional write decides", which ran against a stand-in S3 store. File names are shortened with ….

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/format/table/layout.md`, `lance_docs/PROVENANCE.md`, `docs/lance/index.md`
-->

---

# Why not Parquet files in a folder?

<table class="plain">
<tr><td></td><td><strong>files in a folder</strong></td><td><strong>a Lance table</strong></td></tr>
<tr><td>which files are the table</td><td>whatever is there now</td><td>the ones its manifest names</td></tr>
<tr><td>a job stops halfway</td><td>the finished half is read</td><td>none of it is read</td></tr>
<tr><td>two jobs write at once</td><td>nobody notices</td><td>both land, or one is told</td></tr>
<tr><td>one more column</td><td>every file is written again</td><td>one new file beside each old one</td></tr>
<tr><td>one row, or one sound clip</td><td>a block of rows is read and unpacked</td><td>the file is laid out to fetch one</td></tr>
<tr><td>yesterday's table</td><td>gone, unless you made a copy</td><td>an older version you can open</td></tr>
</table>

**Parquet is a file format. Lance is a file format and a table format:** it also says which files make up the table.

<!--
A fair comparison would put a table format on top of Parquet, and several exist. They solve most of these rows. The fifth stays,
because it comes from the file: a Parquet file is cut into row groups, and Lance's file format has none.

Sources: `lance_docs/lance/format/index.md`, `lance_docs/lance/format/file/index.md`
-->

---

# A table is a directory

![w:1040](assets/03-directory.svg)

**There is no server in this picture.** Copy the directory and you have copied the table.

<!--
Each directory appears when it is first needed. A table that nobody has deleted from has no `_deletions/`, and one without
an index has no `_indices/`. The files of a branch lie under `tree/<branch>/`.

On a local disk pylance also writes `_versions/latest_version_hint.json`, which only saves a listing. The format makes it optional.

A copy keeps the table whole only when nothing in it points elsewhere. A clone does, as a later slide shows.

Sources: `lance_docs/lance/format/table/layout.md`
-->

---

# Rows come in fragments

![w:1040](assets/03-fragments.svg)

**A fragment is a set of rows, and each of its files holds some of the columns.** An append makes a new fragment. A new column makes a new file in each.

<!--
This is the table of the last slide of this deck, after its column `minute` was added. The recordings here are 4 KB of
random bytes each.

One append can make several fragments when it is large. Many small appends make many small fragments, and compaction joins
them later.

Sources: `lance_docs/lance/format/table/index.md`
-->

---

# The manifest is the table

![w:1040](assets/03-manifest.svg)

**A version is one manifest.** A reader opens the newest one, and reads the files that it names.

<!--
So a job that dies while writing leaves files that no manifest names. They cost space and can mislead nobody. Finding and deleting them
is upkeep, and deck 8 is about that.

The manifest also holds the feature flags, the table's settings, its list of indexes and any other directories the table
reads from.

Sources: `lance_docs/lance/format/table/index.md`
-->

---

# One conditional write decides

![w:1000](assets/03-two-writers.svg)

**Each writer puts its manifest on one condition: that nobody has that name yet.** The store lets one of them have it, so the two need no lock.

<!--
This is also called a put-if-absent. Captured: two appends held back until each was about to put its manifest. Both sent `If-None-Match: *` for the same key,
and the store answered 200 to one and 412 to the other. Step 3 is several requests: a listing, then reading the manifest the other had put.

The real name of manifest 2 is `18446744073709551613.manifest`: the largest 64-bit number minus the version. The newest
version then sorts first, so finding it takes one listing.

Not every store can refuse a put this way. Lance needs one that can, or another way to rename without replacing.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/guide/object_store.md`
-->

---

# That is why a commit needs no database

![w:1040](assets/03-no-database.svg)

**The store already knows which version is newest.** Iceberg, another table format, keeps that in a catalog, which every commit must then change.

<!--
An Iceberg catalog holds a pointer to the table's current file, usually in a database, so it takes part in every commit.

In Lance a catalog may stay out of the commit altogether. Sjöbod's chooses to be in it, to judge each write, and deck 4 shows how. The
commit itself stays this one put. Sjöbod does have a database, for its own records: who owns a table, what is protected,
what is in the trash.

Sources: `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`, `docs/adr/0230-the-catalogs-governance-records-live-in-postgres.md`
-->

---

# Nothing is changed in place

![w:1040](assets/03-in-place.svg)

**A write adds files and a manifest. It never changes a file that is there.** A compaction writes the live rows into one new file, and version 1 still reads the same.

<!--
From the table at the end of this deck. Version 7 is a compaction, which joins small files and leaves out deleted rows. The
older files stay, because versions 1 to 6 still name them.

That is also the price: space comes back only when old versions are cleaned up, and a deleted row's bytes stay on disk until
then.

A reader that opened version 2 goes on reading version 2, whatever is committed meanwhile.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/guide/compaction.md`
-->

---

# A delete is a mark

![w:1040](assets/03-deletes.svg)

**Deleting a row writes a small file that says which position to skip.** The data file still holds the row.

<!--
Measured: deleting one recording wrote a deletion file of 634 bytes and no data file.

An update does both: it marks the old row and writes the new one in a new fragment. The whole row is written again, its
audio included.

The bytes are gone when the fragment has been compacted and the versions that name the old file have been cleaned up. For
a person who asks to be erased that matters, and deck 9 is about it.

Sources: `lance_docs/lance/format/table/index.md`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

# Each commit says what it meant

<table class="plain">
<tr><td></td><td><strong>the call</strong></td><td><strong>what the commit records</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-table-2.svg" alt=""></td><td>write a new table</td><td><code>Overwrite</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-files.svg" alt=""></td><td>add rows</td><td><code>Append</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-trash-2.svg" alt=""></td><td>delete rows</td><td><code>Delete</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-layers.svg" alt=""></td><td>add a column</td><td><code>Merge</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>change rows</td><td><code>Update</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>compact</td><td><code>Rewrite</code></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-search.svg" alt=""></td><td>build an index</td><td><code>CreateIndex</code></td></tr>
</table>

**The transaction file keeps the intent beside the result.** Two writers need it to find out whether they were in each other's way.

<!--
Read back from the commits of the table at the end of this deck, with `dataset.read_transaction(version)`. A first write is
recorded as an overwrite of nothing. These are seven of the operations; the specification lists the rest.

A commit can also carry properties of the writer's own, as text. Sjöbod uses that: a job writes its run and the tables it
read there, so they are part of the commit and not a second message that can be lost. Deck 7 is about it.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# When two writers meet

<table class="plain">
<tr><td></td><td><strong>what happened</strong></td><td><strong>an example</strong></td><td><strong>what the second one gets</strong></td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-check.svg" alt=""></td><td>no overlap</td><td>two appends</td><td>it lands, as the next version</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-refresh-cw.svg" alt=""></td><td>the same rows</td><td>two updates of one row</td><td>the library does it again on the newest version, and it lands</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-boxes.svg" alt=""></td><td>rows it was moving</td><td>a compaction, after a delete</td><td>"preempted … Please retry": start it again</td></tr>
<tr><td class="icon"><img class="ticon" src="assets/icon-circle-x.svg" alt=""></td><td>the table is another</td><td>an append after an overwrite</td><td>"incompatible": it cannot be saved by trying again</td></tr>
</table>

**Lance compares the two transactions, and refuses what would undo the first.** An update or a delete is then run again for you; other calls you repeat.

<!--
Lance's names for them are rebasable, retryable (the two in the middle) and incompatible. All were made for this deck:

- two appends from version 1 landed as versions 2 and 3, and so do two deletes of different rows in one fragment
- `n + 1` and `n + 10` on one row, both from version 1, gave `n + 11`
- `Retryable commit conflict for version 3: This Rewrite transaction was preempted by concurrent transaction Delete at version 3. Please retry.`
- `Incompatible transaction: This Append transaction is incompatible with concurrent transaction Overwrite at version 2.`

A delete made from before a compaction is refused by the format too. `dataset.delete` hides that: it finds its rows again in the newest
version and commits a new delete. The row was gone, once, with stable row ids and without. `delete`, `update` and `merge_insert` do this up to
10 times (`conflict_retries`). With 0, or when you commit a prepared transaction yourself, you get the error, and nothing has changed.

After a refused compaction the deleted row stays deleted. Adding a column after somebody else's append must be started again too,
because the new rows have no value for it.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# A new column leaves the others alone

![w:1040](assets/03-add-a-column.svg)

**Adding a column writes that column only.** The audio, which is most of the bytes, is not copied.

<!--
Measured: `minute` was computed from `recorded_at` and took 207 bytes in each of two fragments. This is what makes it cheap
to add a transcript, a label or an embedding to a large table later.

It is true for adding. Changing values in a column with an update writes whole rows again.

Sources: `lance_docs/lance/guide/data_evolution.md`
-->

---

# A row keeps its id when it moves

![w:1040](assets/03-row-ids.svg)

**With stable row ids, a row's id says which row it is, and never where it lies.** A compaction moves every row and changes no id.

<!--
Measured on the same table. Recording 3 lies last because it was updated, which wrote it into a new fragment. It kept id 2 then too.
Id 1 belonged to recording 2, which was deleted.

Without the setting a row's id is its address, so an id you kept points at another row, or at none, after a compaction.

You turn it on when you create the table. Afterwards an ordinary write cannot. Lance's documentation describes a migration for
existing tables, which pylance 15.0.0 does not have.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `lance_docs/lance/guide/row_ids.md`, `lance_docs/PROVENANCE.md`
-->

---

# What changed since version 4?

```python
dataset.to_table(
    columns=["id", "station", "_rowid", "_row_created_at_version", "_row_last_updated_at_version"],
    filter="_row_last_updated_at_version > 4",
)
```

```text
{'id': 3, 'station': 'quay', '_rowid': 2, '_row_created_at_version': 1, '_row_last_updated_at_version': 5}
```

**Every row knows the version that made it and the version that last changed it.** A job that remembers one number can ask for only what is new.

<!--
Run on version 5 of the table at the end of this deck. Recording 3 was made in version 1 and moved to another station in version 5.
`_row_created_at_version > 1` answers recordings 4 and 5.

Two things to know. Adding a column counts as a change of every row: the same question with `> 3` answers all four. And a deleted row
answers nothing, because it is not there.

These columns exist only on a table with stable row ids. Sjöbod serves the same question at `POST /management/v1/table/{id}/changes`.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `docs/API.md`
-->

---

# Finding rows by a value

<table class="plain">
<tr><td><strong>the column</strong></td><td><strong>the question</strong></td><td><strong>the index</strong></td></tr>
<tr><td>an id, a time</td><td>equal to, between</td><td><code>BTREE</code></td></tr>
<tr><td>a station, a category: few values</td><td>equal to, one of</td><td><code>BITMAP</code></td></tr>
<tr><td>a list of tags</td><td>has this tag, has all of these</td><td><code>LABEL_LIST</code></td></tr>
<tr><td>a time that only grows</td><td>between</td><td><code>ZONEMAP</code></td></tr>
<tr><td>text</td><td>contains these letters</td><td><code>NGRAM</code></td></tr>
<tr><td>text</td><td>about these words, best first</td><td><code>INVERTED</code></td></tr>
</table>

**An index is chosen by the question you ask.** It is more files in the table, and building one is a commit like any other.

<!--
Without an index a filter reads the whole column. That is fine for a small table, and for a column of numbers in a fairly large one.

Lance has more kinds than these, and its guide compares them.

Sjöbod builds none of them. The catalog refuses to (406), and your own job builds an index with its own Lance library.
Maintenance tells you which index has fallen behind.

Sources: `lance_docs/lance/guide/scalar_indexing.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# Finding rows by likeness

![w:1040](assets/03-search.svg)

**An index covers the rows it was built on.** Newer rows are still found, by reading them, and that gets slower as they add up.

<!--
A vector is a list of numbers made from a sound, a picture or a text, so that things that are alike lie close together. Your own job makes
them. The vector index groups them, and a search then looks in a few groups. It is approximate: it can miss a near one.

Measured on a table of made-up vectors and text: an index built on 2 000 rows, then 500 appended. Lance reported 2 000 indexed and 500 not,
for the vector index and for the text one. A search for the word "gull" found all 1 250 rows that hold it.

Sources: `lance_docs/lance/guide/vector_search.md`, `lance_docs/lance/guide/full_text_search.md`, `lance_docs/lance/guide/indexing.md`
-->

---

# Large values lie beside the rows

![w:1040](assets/03-blobs.svg)

**In a blob column the row holds a pointer, and the bytes lie where their size suits.** Listing a million recordings then reads no sound.

<!--
Measured, with four values of 4 000, 300 000, 200 000 and 6 000 000 bytes. The data file took 5 053 bytes and holds the smallest value
itself. The `.blob` files lie in a directory named for the data file. The two sizes where the choice changes can be set for each column.

A blob column can also point at bytes that lie outside the table. The catalog then has to approve the place, because it is the catalog
that would read it.

Declare it with `lance.blob_field("audio")`. A plain binary column keeps every value in the data file: reading all
columns of 200 rows of 200 KB read 40 MB, and 7 KB with a blob column. An update writes that row's bytes again in both.

Sources: `lance_docs/lance/format/table/blob.md`, `lance_docs/lance/guide/blob.md`
-->

---

# A tag names a version, a branch leaves it

![w:1040](assets/03-tags-and-branches.svg)

**A tag is a name for one version. A branch is a second line of versions that starts from one.** Neither copies data.

<!--
Measured: the tag is one small file, `_refs/tags/vetted.json`, and it makes no new version. The branch is
`_refs/branches/try-louder.json` and a directory `tree/try-louder/` with its own manifests. The branch's first manifest is
version 6, and it names the files of version 5.

A tag can be moved to another version. Cleaning up old versions leaves a tagged one alone, which is why a tag is the way to keep one.

There is no merge of a branch back into the main line, as there would be in git.

Sources: `lance_docs/lance/format/table/branch_tag.md`, `lance_docs/lance/guide/tags_and_branches.md`
-->

---

# A clone shares the bytes

![w:1040](assets/03-clone.svg)

**A clone is a new table that reads another table's files.** If the source cleans them up, the clone is broken.

<!--
Measured both ways. With the tag gone and the old versions of the source cleaned up, reading the clone failed with "Not found" for
a data file of the source. With a tag on the version, the cleanup refused and named the tag, and the clone read its rows.

Lance does not hold the source for you: the source knows nothing about its clones. In Sjöbod a clone is registered at the
catalog, which puts a tag of its own on the version the clone reads.

This is called a shallow clone. A deep one copies the files.

Sources: `lance_docs/lance/format/table/layout.md`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# Which library can open it?

<table class="plain">
<tr><td></td><td><strong>the flag</strong></td><td><strong>it says</strong></td><td><strong>who must know it</strong></td></tr>
<tr><td>1</td><td>deletion files</td><td>some rows are marked as gone</td><td>readers and writers</td></tr>
<tr><td>2</td><td>stable row ids</td><td>an id is not an address</td><td>readers and writers</td></tr>
<tr><td>16</td><td>base paths</td><td>some files lie in another directory</td><td>readers and writers</td></tr>
<tr><td>256</td><td>mixed file versions</td><td>data files were written in more than one format</td><td>readers and writers</td></tr>
<tr><td>262 144</td><td>address indexes</td><td>an index holds addresses</td><td>writers</td></tr>
</table>

**Each manifest carries flags for what a library must understand.** One that meets a flag it does not know must refuse, and not guess.

<!--
Imagine a library that knows nothing of deletion files. It would open the table and give you the deleted rows. The flag makes it stop instead.
The last flag stops writers only: an older library may still read that table.

The numbers are added: a table with stable row ids and deletions says 3. A clone of one says 19. These are five of the 27 that the format describes.

Most flags come and go with what they describe. Compacting away the deletions took the table of this deck from 3 back to 2.

Sources: `lance_docs/lance/format/table/versioning.md`, `packages/lakehouse/src/lakehouse/lancekit/features.py`
-->

---

# One flag that never leaves

![w:1040](assets/03-mixed-versions.svg)

**An append that names a file version can lock older libraries out of the table.** So an append never names one.

<!--
Measured. A table was made at 2.2, and an append passed `data_storage_version="2.1"`. pylance 15.0.0 committed it with flag 256. After
deleting the row and compacting, every file was at 2.2 again and the flag was still there.

pylance 11.0.0 and lancedb 0.34.0 refuse that table: "This dataset cannot be read by this version of Lance". pylance 12.0.0 and 15.0.0, and lancedb
0.41.0, open it.

The catalog answers 400 to such a commit. Captured: "data files at 2.1 under a table whose data_storage_version is 2.2: committing them would set
reader flag 256 (mixed data file versions), which no operation removes".

Sources: `lance_docs/PROVENANCE.md`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# Two choices when you create a table

```python
dataset = lance.write_dataset(
    rows,
    uri,
    data_storage_version="2.2",
    enable_stable_row_ids=True,
)
```

```text
>>> dataset.version, dataset.data_storage_version, dataset.has_stable_row_ids
(1, '2.2', True)
```

**Name both on the first write, and neither on any later one.** An append takes what the table has.

<!--
pylance 15.0.0 already writes 2.2 when you name nothing. It does not turn on stable row ids: a table made with the defaults answered
`False`, and an append with `enable_stable_row_ids=True` left it so without an error.

Sjöbod's catalog sets both when it makes a table from rows you send it. When your own library makes the first version, the
catalog refuses it unless both are there.

Changing the file version later means writing the whole table again with `mode="overwrite"`.

Sources: `lance_docs/PROVENANCE.md`, `lance_docs/lance/format/table/row_id_lineage.md`
-->

---

# Follow one table through five versions

![w:1090](assets/03-five-versions.svg)

**Nothing was removed and nothing was changed: all five versions still open.** They hold 3, 5, 4, 4 and 4 recordings.

<!--
The directory was listed after each call. Each column shows only the files that were new.

- Delete wrote no data file.
- The new column wrote one small file for each fragment.
- The update wrote recording 3 again, whole, and marked the old one: the deletion file `0-4-…` replaces `0-2-…` and names two rows.

Left out: the hint file that pylance writes on a local disk, the one file that is written over. In S3 it was not there.

A compaction then made versions 6 and 7: three fragments became one, and seven data and deletion files stayed for the older versions.

Sources: `lance_docs/lance/format/table/layout.md`
-->

---

# What Lance does not do

![w:1040](assets/03-limits.svg)

**Lance keeps a table whole. It does not know who you are.** That is what the catalog is for, and it is the next deck.

<!--
The four in red are the ones a catalog can do something about.

- Lance has no users. A commit's properties can say a name, and nobody has checked it.
- A write is a conditional put for a manifest. For a data file no rule of the store stops a writer from putting other bytes at the same key.
- A clone's source is cleaned up without a question.

In Sjöbod the catalog signs people in, records who committed, holds what a clone needs, and maintenance looks for files that were overwritten.

Sources: `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`
-->

---

<!-- _class: lead -->

# Any questions?

<!--
Good to have at hand: the bytes of a deleted row stay until the old versions are cleaned up; deck 8 is about when that happens.
-->
