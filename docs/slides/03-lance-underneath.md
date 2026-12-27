---
marp: true
theme: sjobod
paginate: true
lang: en
title: "Lance, underneath"
---

<!-- _class: lead cover -->
<!-- _paginate: false -->
<!-- _footer: "How Sjöbod works · 3 of 13" -->

# Lance, underneath

## A table is files, and one conditional write is the commit

<!--
What a Lance table is on disk and how it changes. Sjöbod adds nothing to the format. The deck needs deck 1 and nothing else.

Listings, manifests, sizes and errors were made on 2026-12-27 with pylance 15.0.0. Two tables are used: a small one of five recordings, whose
every file is shown, and a large one of 200 000 rows with a vector of 128 floats in each. Both lie on a local disk. The race ran against the
test suite's stand-in for S3 (moto). Milliseconds show order on one machine and nothing about production.

File names are shortened with ….

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/PROVENANCE.md`
-->

---

# Five promises, and the bytes that keep them

<table class="plain">
<tr><td><strong>promise</strong></td><td><strong>kept by</strong></td><td><strong>what it costs</strong></td></tr>
<tr><td>Nobody reads half a write</td><td>a reader starts at a manifest, and the manifest is put last</td><td>a dead writer's files stay until somebody deletes them</td></tr>
<tr><td>One writer gets version <em>n</em></td><td><code>If-None-Match: *</code> on the manifest's name</td><td>the other compares, and sometimes plans again</td></tr>
<tr><td>An old version still opens</td><td>no data file, deletion file or manifest is written over</td><td>space, until old versions are cleaned up</td></tr>
<tr><td>A row keeps its identity</td><td><code>next_row_id</code> in the manifest, a list of ids for each fragment</td><td>decided at create; the lists travel in each manifest</td></tr>
<tr><td>A library that cannot read a table says so</td><td>feature flags in the manifest</td><td>one careless append can lock older libraries out</td></tr>
</table>

**There is no server in this list.** A directory and a store that can refuse a second put are all a Lance table needs.

<!--
Parquet is a file format. Lance is a file format and a table format: it also says which files make up the table. A table format on top of
Parquet, such as Iceberg, makes most of these promises too. It keeps the pointer to the newest version in a catalog, so each commit is a
change in the catalog's database. Lance keeps it in the store's listing.

Three kinds of file can be written over: `latest_version_hint.json`, which only saves a listing, a tag that is moved, and the transaction file of
a commit that lost a race and is put again under its name.

Cleaning up is deck 8.

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/format/table/versioning.md`, `docs/adr/0107-keep-the-catalog-diy-not-lakekeeper-gravitino-unity-or-ducklake.md`
-->

---

# Nine versions, and the files each one names

![w:1160](assets/03-files-by-version.svg)

**A version is a list of files, and most of the list is the version before.** Version 5 names six of these files and wrote two. After the compaction one data file is left on the list, and the older ones stay for versions 1 to 6.

<p class="src">pylance 15.0.0, the directory listed after each call; each version also has a manifest and a transaction file</p>

<!--
The calls: write_dataset with recordings 1 to 3, an append of 4 and 5, delete("id = 2"), add_columns({"minutes": "seconds / 60"}),
update station to 'quay' where id = 3, compact_files(), create_scalar_index("station", "BITMAP"), drop_columns(["minutes"]).

The dark bars are what the newest version reads. Dropping the column wrote no data: the file still holds `minutes`, and the schema
does not mention it any more.

Version 6 comes from compact_files too. It only reserves the fragment id that version 7 uses, and it names the same files as version 5.

All nine versions still open. They hold 3, 5, 4, 4, 4, 4, 4, 4 and 4 rows.

Sources: `lance_docs/lance/format/table/layout.md`, `lance_docs/lance/format/table/transaction.md`
-->

---

# The manifest, decoded

<div class="cols wide-left">
<div>

<p class="filename">_versions/18446744073709551610.manifest, 1 119 bytes</p>

<pre><code>version 5   reader_flags 3   writer_flags 3<i>1</i>
fields      0 id int64      1 station string
            2 seconds double   3 minutes double<i>2</i>
fragments
  id 0  physical_rows 3
    files  1110….lance   fields [0,1,2]  2.2   850 B
           0101….lance   fields [3]      2.2   361 B<i>3</i>
    deletion_file  read_version 4  num_deleted 2<i>4</i>
    row_ids        range 0..3
  id 1  physical_rows 2
    files  0110….lance   fields [0,1,2]  2.2   850 B
           10111….lance  fields [3]      2.2   351 B
    row_ids        range 3..5
  id 2  physical_rows 1
    files  10110….lance  fields [0,1,2,3] 2.2  725 B
    row_ids        range 2..3<i>5</i>
max_fragment_id 2   next_row_id 5<i>6</i>
transaction_file    4-0142aff6-….txn</code></pre>

</div>
<div>

<ol class="marks">
<li>What a library must understand to open this: deletion files (1) and stable row ids (2).</li>
<li>Fields have numbers. Files name the number, so a rename writes no data.</li>
<li>One fragment, two files: the column came later.</li>
<li>Rows are marked as gone, not removed.</li>
<li>Row id 2 lies here now. The update moved it.</li>
<li>The next new row gets id 5. The next fragment gets id 3.</li>
</ol>

</div>
</div>

**Everything else in the directory is reachable from here, or it is not part of version 5.** A reader fetches this one file, then only the byte ranges it needs.

<p class="src">decoded with packages/lakehouse/src/lakehouse/lancekit/manifest_wire.py · fields</p>

<!--
A manifest is a protobuf message. pylance shows most of it through its API, and not the flags, so Sjöbod reads those from the bytes with this small
parser. The parser refuses a message that ends early: flags of 0 would pass every check.

Left out on the slide: the timestamp, the writer's version (lance 15.0.0), the file format, the column index beside each field id, and for each fragment
the version in which each row was created and last changed.

The range of fragment 0 is still 0..3 although two of its rows are gone. The deletion file masks them.

Sources: `lance_docs/lance/format/table/index.md`, `packages/lakehouse/src/lakehouse/lancekit/manifest_wire.py`, `packages/lakehouse/src/lakehouse/lancekit/features.py`
-->

---

# Why version 5 is called …610

<div class="cols">
<div>

<p class="filename">manifest_names.py</p>

<pre><code>U64_MAX: Final = (1 &lt;&lt; 64) - 1
_V2_DIGITS: Final = 20

def committed_names(version: int):
    """The names the committed manifest
    of `version` may have, V2 first."""
    return (
        f"{U64_MAX - version:0{_V2_DIGITS}d}.manifest",<i>1</i>
        f"{version}.manifest",<i>2</i>
    )</code></pre>

<ol class="marks">
<li>V2, what pylance writes now. Counts down.</li>
<li>V1, the older scheme. As text, <code>10</code> sorts before <code>2</code>.</li>
</ol>

</div>
<div>

<p class="filename">GET /lake?list-type=2&amp;prefix=recordings.lance/_versions/</p>

```text
18446744073709551612.manifest     version 3
18446744073709551613.manifest     version 2
18446744073709551614.manifest     version 1
```

<p class="filename">open the table and read it all, every request</p>

```text
GET  ?list-type=2&prefix=…/_versions/
GET  _versions/18446744073709551612.manifest
GET  data/1110….lance
GET  data/0111….lance
GET  data/1010….lance
```

</div>
</div>

**S3 lists names in order, so the newest version comes first.** Finding it takes one request, however many versions there are. There is no "current" pointer that a writer would have to change, and so nothing that can point to the wrong place.

<p class="src">packages/lakehouse/src/lakehouse/lancekit/manifest_names.py · committed_names</p>

<!--
The name is the largest 64-bit number minus the version, in 20 digits: 18446744073709551615 − 5 = …610.

A listing is not always in order on a local disk. There pylance keeps `latest_version_hint.json` beside the manifests. In S3 it wrote none in this
capture.

These small data files were fetched whole, in one request each. A large one is read by range, as two slides on shows.

Two other kinds of name exist in Sjöbod's tables for a moment: `<name>.manifest-<uuid>`, put by a client for the catalog to commit (deck 4), and
`d<number>.manifest`, a version without a number (deck 5). Lance takes neither for the newest version.

Sources: `lance_docs/lance/format/table/transaction.md`, `packages/lakehouse/src/lakehouse/lancekit/manifest_names.py`
-->

---

# Fragments cut rows, files cut columns

![w:1120](assets/03-grid.svg)

**A table grows in both directions without a rewrite.** More rows are a new fragment. A new column is one new file in each fragment. This is version 5.

<p class="src">cells and files as read from version 5; a fragment has at most one deletion file for each version</p>

<!--
The update wrote recording 3 again as a whole row, in fragment 2, and masked the old one. An update that rewrites a column in place exists in the
format too (REWRITE_COLUMNS); pylance's `update` used REWRITE_ROWS here.

The deletion file holds positions in the fragment, counted from 0: [2, 1] are recordings 3 and 2. Recording 2 was
already deleted when `minutes` was added, so the 0.025 in its masked cell is filler: the value of the row before it.

A field that no file of a fragment holds is read as null. That is how a new column that starts empty costs only a manifest.

One large append can make several fragments, and many small appends make many small fragments.

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/guide/data_evolution.md`
-->

---

# Inside one data file

![w:1160](assets/03-data-file.svg)

**The file has no row groups.** Parquet cuts all columns at the same rows, so a wide vector column decides how many ids lie together. Here each column has pages of its own size, and how a page is packed depends on the values:

<table class="plain tight">
<tr><td><strong>layout</strong></td><td><strong>for</strong></td><td><strong>to read one value</strong></td></tr>
<tr><td>mini-block</td><td>small values: <code>id</code>, <code>station</code>, <code>seconds</code></td><td>unpack one small block; the first buffer says where each block is</td></tr>
<tr><td>full-zip</td><td>values of about 256 bytes or more: <code>embedding</code></td><td>compute the address, read exactly those bytes</td></tr>
</table>

<p class="src">LanceFileReader(…).metadata() on a file of 200 000 rows, 104 487 527 bytes, format 2.2; widths not to scale</p>

<!--
A page can be larger than 8 MiB, as here: pylance got the rows as one large batch. The specification recommends 8 MB.

`station` has five different values. Its third buffer is the dictionary, 56 bytes, and the rows hold numbers of three bits. `id` is packed to 17 bits a
value or so: 1.6 MB became 422 KB.

A vector has a fixed width, so its address is a multiplication. For large values of differing length one more small read finds the start.

The manifest names each file's size, so the footer can be fetched without asking for the length first.

Sources: `lance_docs/lance/format/file/index.md`, `lance_docs/lance/format/file/encoding.md`
-->

---

# One row, without the rest

![w:1050](assets/03-random-access.svg)

**A row costs its own bytes and a little to find them.** That is what a search does last: it has 100 row ids and wants 100 rows. In Parquet a row comes with its row group.

<div class="cols">
<div>

```python
ds = lance.dataset(uri, session=lance.Session())
ds.io_stats_incremental()          # reset
ds.take(offsets)                   # 100 of 200 000
s = ds.io_stats_incremental()
s.read_iops, s.read_bytes          # 179, 999040
```

</div>
<div>

<table class="plain tight">
<tr><td><strong>median, from a local disk</strong></td><td><strong>Lance</strong></td><td><strong>Parquet</strong></td></tr>
<tr><td>1 row</td><td>0.9 ms</td><td>12.6 ms</td></tr>
<tr><td>100 rows</td><td>3.4 ms</td><td>220 ms</td></tr>
</table>

</div>
</div>

<p class="src">200 000 rows with a vector of 128 floats; row groups of 10 000 rows, read with pyarrow</p>

<!--
The row itself is about 530 bytes. The rest of the 17 KB is what finds it: block positions and the dictionary.

The Parquet file was written by pyarrow with row groups of 10 000 rows and read with `read_row_groups`. The 100 rows lay in all 20 groups. pyarrow's own
default is far larger, and all 200 000 rows were then one group. A reader that uses Parquet's page index reads less than this, and it still unpacks
whole pages.

Many small reads are cheap on a disk. Against an object store each is a request with its own delay, and Lance sends them in parallel. When you want
most of the rows, scan.

Sources: `lance_docs/lance/format/file/index.md`, `lance_docs/lance/guide/performance.md`
-->

---

# Two writers want version 2

![w:1130](assets/03-race.svg)

**The store decides, with one request, and nobody holds a lock.** The loser keeps its rows and builds only a new manifest.

<p class="src">two write_dataset(mode="append"), captured at the store; both manifests were held until the other had come</p>

<!--
Until the conditional put the two know nothing of each other.

The requests are in the order they arrived, and the two manifest puts in the order the store answered them. B's rebase: it listed the versions again, read A's manifest, and put its transaction file and a new
manifest. Its data file was used as it was. B's row got row id 4 and not the 3 it would have had, because the ids are handed out from
`next_row_id` when the manifest is built.

Between the 412 and the second try pylance sent one delete, waited about 30 ms, and then put its transaction file again under the same name.

A store without a conditional put needs something else to decide. Lance can use a rename that does not replace, or an external manifest store,
which is what a namespace catalog is. Sjöbod's catalog is one, and still puts the final name with the same condition (deck 4).

Sources: `lance_docs/lance/format/table/transaction.md`, `lance_docs/lance/guide/object_store.md`
-->

---

# What the loser does next

![w:1120](assets/03-states.svg)

**The 412 says that somebody was first. Their transaction says what they did:** the operation, and the fragments it touched. So the loser knows whether both can be true.

```text
… This Rewrite transaction was preempted by concurrent transaction Delete at version 3. Please retry.
… This Append transaction is incompatible with concurrent transaction Overwrite at version 3.
```

<p class="src">LanceDataset.commit(…, max_retries=20) · "retryable" and "incompatible" are the specification's words</p>

<!--
A rebase of an append gives its fragments and rows new numbers. A rebase of a delete is more: two deletes in one fragment each wrote a deletion file, and
only one can stand, so the loser reads the winner's and writes a third with both.

`delete`, `update` and `merge_insert` go round the outer loop by themselves, up to 10 times (`conflict_retries`). `add_columns` and
a compaction do not: they give you the error.

A small transaction is stored in the manifest as well as in its own file, so B in the race before this learned all it needed from one read.

A writer that dies in any state but "committed" has left files and changed nothing.

Sources: `lance_docs/lance/format/table/transaction.md`
-->

---

# Forty-nine pairs, tried

![w:1120](assets/03-matrix.svg)

**"Lands" is about the format, not about what you meant.** An overwrite lands after an append, and the appended rows are gone from the newest version. What must hold between a read and a write, the writer has to check. The catalog's own overwrite is planned again on the new version instead (deck 5).

<p class="src">49 pairs committed on pylance 15.0.0; deletes and updates of different rows, conflict_retries=0</p>

<!--
How each was made: two handles on version 2, the first commits, then the second commits what it had prepared. Two fragments, stable row ids, and
each compaction rewrote both.

With the same row in both, delete and update are retryable: tried in all four combinations.

An append rebases over anything that leaves the columns alone and does not replace the table. A merge, which is what adding a column is, fits after hardly anything:
its transaction lists all fragments, and new ones have no value for the column.

One cell differs from the specification. It says that an index build and a compaction go together on a table with stable row ids. pylance 15.0.0
refused both orders for a BTREE index, which stores addresses (flag 262144).

Sources: `lance_docs/lance/format/table/transaction.md`, `packages/lakehouse/src/lakehouse/lancekit/features.py`
-->

---

# A row has an id and an address

![w:1130](assets/03-addresses.svg)

**The address changes each time the row is written again. The id does not.** Without stable row ids the two are the same number, and an id kept in another table points at a different row after a compaction, or at none.

```python
lance.write_dataset(rows, uri, data_storage_version="2.2", enable_stable_row_ids=True)   # both, on the first write
```

<p class="src">recording 3 of the small table, _rowid and _rowaddr in versions 1, 5 and 7</p>

<!--
An ordinary write cannot turn stable row ids on later: an append with enable_stable_row_ids=True left the table without them and gave no error.
Lance's documentation describes a migration, and pylance 15.0.0 has none.

pylance writes format 2.2 by default and stable row ids not. Sjöbod's catalog sets both when it creates a table, and refuses a first version
without them.

An append names neither: it takes what the table has. The slide on flags shows what happens otherwise.

The price: the ids of each fragment lie in the manifest. A fragment from one append is a range, 6 to 8 bytes here. A fragment whose rows have been
updated in many places needs more.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `lance_docs/lance/guide/row_ids.md`, `lance_docs/PROVENANCE.md`
-->

---

# What changed since version 4?

<div class="cols wide-left">
<div>

```python
ds.to_table(
    columns=["id", "station", "_rowid",
             "_row_created_at_version",
             "_row_last_updated_at_version"],
    filter="_row_last_updated_at_version > 4",
)
```

```text
{'id': 3, 'station': 'quay', '_rowid': 2,
 '_row_created_at_version': 1,
 '_row_last_updated_at_version': 5}
```

</div>
<div>

<table class="plain tight">
<tr><td></td><td><strong>filter</strong></td><td><strong>answer</strong></td></tr>
<tr><td>v5</td><td><code>&gt; 4</code></td><td>3</td></tr>
<tr><td>v5</td><td><code>&gt; 3</code></td><td>1, 3, 4, 5: the new column changed every row</td></tr>
<tr><td>v7</td><td><code>&gt; 5</code></td><td>nothing: a compaction changes no row</td></tr>
</table>

A deleted row answers nothing, because it is not there. To follow deletes you compare the ids of two versions.

</div>
</div>

**Each fragment keeps, for its rows, the version that made them and the version that last changed them.** A job that remembers one number can process only what is new, with no change log beside the table.

<p class="src">stable row ids are required · in the catalog: POST /management/v1/table/{id}/changes</p>

<!--
The two sequences lie in the manifest, run-length coded: "3 rows, version 1". They are why a compacted manifest can be larger than expected, two slides on.

pylance has the same as a method: `ds.delta(compared_against=1)`, with get_inserted_rows, get_updated_rows and get_deleted_row_ids.

If the older version has been cleaned up, the filter still works, because it looks only at the newest. A comparison of two versions needs both.

Sources: `lance_docs/lance/format/table/row_id_lineage.md`, `docs/API.md`
-->

---

# What each version wrote

![w:1010](assets/03-version-cost.svg)

**Most changes cost what they change. Compaction costs the table.** It read and wrote all rows to join three fragments, and both copies now lie on disk: 213 MB for a table of 106 MB. The update shows what "changed" means here: one string in each of 202 rows, and each row was written again whole, about 540 bytes, vector included.

<p class="src">bytes new in each version, its manifest included, of the large table: 200 000 rows, 104.5 MB</p>

<!--
Exactly: 104 488 222, 1 047 264, 7 752, 1 577 311, 120 096, 106 096 038 and 28 087 bytes. A version for the reservation, 1 757 bytes, is left out.

The new column is a double computed from another one. The vector, which is 98 percent of the bytes, was not read for it.

The old copy goes when old versions are cleaned up. Who decides when a compaction is worth it, and who runs it, is deck 8.

Sources: `lance_docs/lance/guide/data_evolution.md`, `lance_docs/lance/guide/performance.md`
-->

---

# A thousand appends of one row

<div class="cols">
<div>

```python
for i in range(1000):
    ds = lance.write_dataset(one_row(i), ds,
                             mode="append")
```

<table class="plain tight">
<tr><td><strong>after</strong></td><td><strong>fragments</strong></td><td><strong>this manifest</strong></td></tr>
<tr><td>10 versions</td><td>10</td><td>1 516 B</td></tr>
<tr><td>100</td><td>100</td><td>12 046 B</td></tr>
<tr><td>500</td><td>500</td><td>60 714 B</td></tr>
<tr><td>1 000</td><td>1 000</td><td>121 715 B</td></tr>
</table>

</div>
<div>

<table class="plain tight">
<tr><td><strong>after 1 001 rows</strong></td><td><strong>as written</strong></td><td><strong>compacted</strong></td></tr>
<tr><td>reads to scan the table</td><td>1 001</td><td>1</td></tr>
<tr><td>bytes scanned</td><td>571 571</td><td>1 996</td></tr>
<tr><td>fragments</td><td>1 001</td><td>1</td></tr>
<tr><td>the manifest</td><td>121 838 B</td><td>165 503 B</td></tr>
<tr><td>all manifests on disk</td><td colspan="2"><strong>60.9 MB</strong>, for 0.57 MB of data files</td></tr>
</table>

The compacted manifest is larger: it remembers for each row which of 1 001 versions made it.

</div>
</div>

**A manifest repeats the whole list, so many small commits cost the square of their number.** That is the price of finding a version with one read. Collect rows and append them in batches, and the price stays small.

<p class="src">measured on a local disk; an append took 2 to 3 ms at every size</p>

<!--
The other design, a chain of small differences, makes commits cheap and opening a table expensive, because the chain must be followed.

121 bytes for each fragment here: a file's name, its fields and sizes, the range of row ids and the two version runs.

The format describes a tree for very large fragment lists. It is reserved, and pylance 15.0.0 does not write it.

Sources: `lance_docs/lance/format/table/index.md`, `lance_docs/lance/format/table/versioning.md`, `lance_docs/lance/guide/performance.md`
-->

---

# Large values lie beside the rows

![w:1080](assets/03-blobs.svg)

**A blob column's row holds a descriptor, and the size decides where the bytes go.** Reading all four rows took 185 bytes: descriptors, no audio. `take_blobs("audio", indices=[3])` then gives a file object, and 1 000 bytes from the middle of the 6 MB value cost one read of 512 KiB.

<table class="plain tight">
<tr><td><strong>a value of</strong></td><td><strong>goes to</strong></td><td><strong>the limit is set by</strong></td></tr>
<tr><td>up to 64 KiB</td><td>the data file</td><td><code>inline_size_threshold</code></td></tr>
<tr><td>up to 4 MiB</td><td>a <code>.blob</code> file shared with others</td><td><code>dedicated_size_threshold</code></td></tr>
<tr><td>more</td><td>a <code>.blob</code> file of its own</td><td></td></tr>
</table>

<p class="src">lance.blob_field("audio"), four values of 4 000, 200 000, 300 000 and 6 000 000 bytes, format 2.2</p>

<!--
A plain binary column keeps every value in the data file's page, and any read of the column reads the audio. The same goes for a compaction or
an update.

The limits are Lance's defaults and can be set for each column.

A value can also point at bytes outside the table (kind 3, external). Then the catalog has to approve the place, because it
would read it.

The files belong to one data file. When compaction replaces that file, live values are copied, and the old files go with the old versions.

Sources: `lance_docs/lance/format/table/blob.md`, `lance_docs/lance/guide/blob.md`
-->

---

# An index covers the fragments it was built on

![w:1100](assets/03-index.svg)

<div class="cols">
<div>

```text
LanceRead: full_filter=id = Int64(150000)
           rows_scanned=40.00 K
  ScalarIndexQuery: query=[id = 150000]@id_idx
```

</div>
<div>

<table class="plain tight">
<tr><td>one row by id, just after the build</td><td>73 KB</td></tr>
<tr><td>after two appends</td><td>5 652 KB</td></tr>
<tr><td>after <code>optimize_indices()</code></td><td>73 KB</td></tr>
</table>

</div>
</div>

**The answer is right in all three cases, only slower.** An index is more files and one entry in the manifest, and an append does not wait for it. Sjöbod builds none: a job of yours does, and maintenance says which one has fallen behind (deck 8).

<p class="src">BTREE on id; analyze_plan(), shortened; stats.index_stats: num_unindexed_rows 40000</p>

<!--
A vector search does the same: it searches the index for the old fragments, scans the new ones, and merges the two lists.

Without an index the same question read 2.0 MB of the first 200 000 rows. The two unindexed fragments cost more than that, because here Lance read all
their columns, the vector too.

The kinds: BTREE for ranges and equality, BITMAP for few values, LABEL_LIST for lists of tags, ZONEMAP for a column that is almost sorted, NGRAM for
parts of a text, INVERTED for full-text search, and the IVF family for vectors.

After an update the changed rows count as unindexed too.

The catalog answers 406 to a request to build an index, ADR 0162.

Sources: `lance_docs/lance/format/index/index.md`, `lance_docs/lance/guide/scalar_indexing.md`, `docs/adr/0162-the-lakehouse-builds-nothing-maintenance-decides.md`
-->

---

# A tag is a file, a branch is a directory

<div class="cols">
<div>

<p class="filename">_refs/tags/vetted.json</p>

```json
{ "branch": null,
  "version": 5,
  "createdAt": "2026-12-27T11:01:37.831…Z",
  "manifestSize": 1119, … }
```

<p class="filename">_refs/branches/try-louder.json</p>

```json
{ "parentBranch": null,
  "parentVersion": 5,
  "identifier": { "version_mapping":
    [[5, "306a3ae4929f4034a9e8…"]] },
  "manifestSize": 1119, … }
```

</div>
<div>

<p class="filename">what create_branch wrote, whole</p>

```text
_refs/branches/try-louder.json
tree/try-louder/_transactions/5-91dd….txn   123 B
tree/try-louder/_versions/…610.manifest     993 B
tree/try-louder/_versions/latest_version_hint.json
```

<p class="filename">that manifest, against version 5 of main</p>

<pre><code>  version 5   next_row_id 5
- reader_flags 3
+ reader_flags 19<i>1</i>
+ base_paths  0: …/recordings.lance<i>2</i>
- files  1110….lance
+ files  1110….lance  base 0<i>2</i></code></pre>

</div>
</div>

**A branch is a clone in the same directory: a new manifest that reads the old files.** Neither a tag nor a branch copies a row, and Lance has no merge back as git has.

<ol class="marks">
<li>3 + 16. A library that does not know flag 16 stops here, and does not look for the files in the wrong directory.</li>
<li>Where else files may lie, by number. Each data file and deletion file then names its base.</li>
</ol>

<p class="src">tags.create("vetted", 5) and create_branch("try-louder", (None, 5)) on the small table</p>

<!--
Cleaning up old versions leaves a tagged one alone, so a tag is the way to keep a version. On the branch, new files go under tree/try-louder/, and
commits there race only with each other.

A shallow clone is the same thing in another directory, and there is the trap: the source knows nothing about its clones. Measured: after the
source had been cleaned up, the clone failed with "Not found". In Sjöbod a clone is registered, and the catalog puts a tag on the source for it.

The random part of the identifier tells this branch from a later one of the same name.

Sources: `lance_docs/lance/format/table/branch_tag.md`, `lance_docs/lance/format/table/layout.md`, `docs/adr/0198-maintenance-is-driven-by-commits-and-a-clone-keeps-its-source-by-a-tag.md`
-->

---

# Flags: what a library must know to open this

<div class="cols">
<div>

<table class="plain tight">
<tr><td><strong>after</strong></td><td><strong>reader</strong></td><td><strong>writer</strong></td></tr>
<tr><td>create with stable row ids</td><td>2</td><td>2</td></tr>
<tr><td>a delete</td><td>2 + <strong>1</strong></td><td>2 + 1</td></tr>
<tr><td>a compaction</td><td>2</td><td>2</td></tr>
<tr><td>a BITMAP or BTREE index</td><td>2</td><td>2 + <strong>262 144</strong></td></tr>
<tr><td>a shallow clone</td><td>2 + <strong>16</strong></td><td>2 + 16</td></tr>
<tr><td>an append at another file version</td><td>2 + <strong>256</strong></td><td>2 + 256, <strong>for good</strong></td></tr>
</table>

A flag it does not know stops the library, and that is the point: one that had never heard of deletion files would hand out deleted rows.

</div>
<div>

<p class="filename">features.py, the check before a write</p>

```python
SUPPORTED = (FLAG_DELETION_FILES | FLAG_STABLE_ROW_IDS
    | FLAG_USE_V2_FORMAT_DEPRECATED | FLAG_TABLE_CONFIG
    | FLAG_ROW_ADDR_INDICES)

def describe_unsupported_flags(reader, writer):
    unknown = (reader | writer) & ~SUPPORTED
    if not unknown:
        return None
    return f"unsupported manifest feature flags: …"
```

<p class="filename">the catalog, to an append with 2.1 files</p>

```text
400  data files at 2.1 under a table whose
data_storage_version is 2.2: committing them would set
reader flag 256 (mixed data file versions), which no
operation removes
```

</div>
</div>

**Flag 256 is the one to remember.** pylance commits it without a word. Compacting every file back to 2.2 does not take it away, and pylance 11 can no longer open the table. So an append never names a file version.

<p class="src">packages/lakehouse/src/lakehouse/lancekit/features.py · describe_unsupported_flags</p>

<!--
Measured on pylance 15.0.0: a table at 2.2, an append with data_storage_version="2.1", then the row deleted and the table compacted. All files were at 2.2 again,
and the flags still said 258.

pylance 11.0.0 and lancedb 0.34.0 answered "This dataset cannot be read by this version of Lance". pylance 12.0.0, 15.0.0 and lancedb 0.41.0 open it.

The format's documentation lists 27 flags. pylance 15.0.0 knows 23 of them. This check is the strictest of those in the file: cleaning up versions
also accepts 16, since it touches only the table's own directory.

The writer flag of a scalar index lets older libraries read the table and stops them from writing: they would take the addresses in the index for row ids.

Sources: `lance_docs/lance/format/table/versioning.md`, `lance_docs/PROVENANCE.md`, `packages/lakehouse/src/lakehouse/lancekit/features.py`, `services/catalog/src/catalog/services/managed_versions.py`
-->

---

# What Lance leaves to others

<table class="plain">
<tr><td><strong>Lance does not</strong></td><td><strong>so this can happen</strong></td><td><strong>in Sjöbod</strong></td></tr>
<tr><td>know who you are</td><td>a commit can carry any name as its author</td><td>the catalog signs people in and records the committer: decks 4, 5</td></tr>
<tr><td>ask before a commit</td><td>whoever has the bucket's key drops a column others rely on</td><td>only the catalog can put a final manifest: deck 4</td></tr>
<tr><td>protect a data file</td><td>its put has no condition, so a second put to the same key wins</td><td>maintenance looks for files that were replaced: deck 8</td></tr>
<tr><td>tell a source about its clones</td><td>cleaning up the source breaks the clone</td><td>a tag of the catalog's holds the version</td></tr>
<tr><td>delete a row's bytes</td><td>a deleted person is still in the old files</td><td>an erasure is followed until no version holds them: deck 9</td></tr>
<tr><td>commit two tables at once</td><td>one lands and the other does not</td><td>not solved: each table is judged and announced by itself</td></tr>
</table>

**Lance keeps one table whole. The rest is what a catalog is for**, and the next deck is about it.

<!--
The data file's name is random, so two honest writers do not meet there. The row is about somebody with a key who puts other bytes at a name that a version
already uses.

"Drops a column others rely on" is legal in the format. Sjöbod's data contract refuses it, deck 5.

Sources: `docs/adr/0184-a-committed-file-overwritten-in-place-is-found-by-the-sweep.md`, `docs/adr/0157-stock-clients-commit-through-managed-versioning.md`, `docs/adr/0163-an-erasure-is-an-obligation-a-job-fulfils-and-the-catalog-verifies.md`
-->

---

<!-- _class: lead -->
<!-- _paginate: false -->

# Any questions?

<!--
Worth trying live: list a table's directory, append a row, list it again. Three new files (data, transaction, manifest), and on a disk
`latest_version_hint.json` is written over. Nothing else has changed.
-->
