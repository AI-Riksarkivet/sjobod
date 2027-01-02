# The page of a table, a namespace or a warehouse

Who has access, which is a tab of each, is in `access.md`; names, titles and breadcrumbs are in `pages.md`.

**The tabs of an object's page.** A table has Overview, Preview, Versions, Lineage, Connect and
Access; a namespace, a warehouse and a table that is only declared have Overview, Connect and Access; a project has its Access page.

**Under a table's name, on every tab, one sentence says when it was last written** (`#lib/data/LastWritten.svelte`): by
whom, with which job and from which tables, each at the version that was read. It is the provenance door asked without
`version`, which answers the last commit that changed rows or columns, so an index build or a compaction is no write.

**The Versions tab is a list with the chosen version beside it** (`TableVersions.svelte`, `VersionList.svelte`,
`VersionPanel.svelte`; the choice is the address's `?version=` and `?branch=`). The list is the history door's
(`fetchTableLog`, `GET /management/v1/table/{id}/history`, 50 a page), and `#lib/data/commit-words.ts` puts each row into
words: what it did, from the catalog's own name for the operation (`recorded_operation`), else from Lance's, and how many
rows it added or removed. The panel says who wrote it, what it was made from (`MadeFrom.svelte` over
`fetchVersionProvenance`) and what it changed, keeps Lance's own fields behind a fold, and holds the tag and the restore. A
version that the list does not hold (on a branch, older than the pages read, or removed by a clean-up) gets the panel too,
which says which of these it is. Beneath the list stand the tags and branches as Lance has them, and the deleted
branches that the catalog still keeps (`TableRefs.svelte`, ADR 0229). No tag name of a client's is treated specially. A tag of
the catalog's own (`sjobod.clone.…`, `sjobod.trash.…`) says what it keeps its version for, and has no Move and no Delete,
which the catalog refuses.

**Lineage opens with a sentence and one step** (`#lib/data/TableLineage.svelte`, ADR 0231). The `upstream` and the
`downstream` door are each read once, as deep as the catalog goes, and the reader picks one step, two or all. `lineageOf`
(`#lib/data/lineage.ts`) makes one graph of the two answers, in which a job stands once between what it read and what it
wrote, and `LineageCanvas.svelte` draws it from left to right, or from the top down where that is too wide to read. A table
reached only through one that the reader may not see (`via_hidden`) is joined by a dashed arrow, "via a table not shown",
and nothing else of the hidden one is drawn. `complete: false` is said in words, and an empty answer in one of three ways:
no write is recorded, the job of the last one did not name the tables it read, or that write named no job either.

**A drop says until when it can be restored, and offers the way back.** Before it, `KeptFor.svelte` says how long the
warehouse keeps what is dropped (`AfterADrop.svelte`, from the warehouse's `effective_delete_profile`; for a branch, the
`grace_days` of `branches/deleted/list`). After it, `sayDropped` (`#lib/data/restore-dropped.ts`) reads the object's own
trash entry for the exact deadline and puts Undo in the toast. Later the object's address shows `Dropped.svelte` in place of
its page, and a warehouse's and a namespace's page list their trash (`Trash.svelte`). A table or a namespace comes back
through `restore(entry)` alone, sent with the entry's `uuid`, because a name may have been dropped more than once. The
console's word is "Restore"; "undrop" is only the door's name.

**A table's Maintenance card and its Old versions panel tell what Sjöbod does from what it leaves to the reader's own job.**
The card (`#lib/data/table-detail/TableHealth.svelte`) says for how long versions are kept (`keptInWords`,
`#lib/policies.ts`), what the last run did and removed, and which compaction or index update is due, which the lakehouse
never makes itself (ADR 0162). `OldVersions.svelte` sets the table's policy. `RemoveVersions.svelte` removes versions at
once: it names those that would go, asks for the table's name, and deletes exactly the ones it named (the spec's
`version/delete`), because the maintenance door would judge anew what goes.

**What else an object's page holds.** A table's Overview shows its data contract (`#lib/data/TableContract.svelte`, ADR
0212), read from `POST /management/v1/table/{id}/contract/describe` (`fetchTableContract`, `#lib/data/contract.ts`): the
ODCS document's id, version and status, who set it and when, and its columns (a nested one by its dotted path, its physical
type, required, primary key), or one line saying the table holds none and that a modifier or an owner of it sets one at the
`contract/set` door; the console writes no contract, and a refused read is one line. Both Overviews hold the object's labels
(`#lib/data/ObjectLabels.svelte`, ADR 0211): its chips, each a button that opens who set the label and when
(`LabelChip.svelte`, on every list that shows labels), and, for whoever the catalog lets label it, an add form offering the
`available` definitions its own `labels/describe` answers, so an owner who is no member of the project can label. A
project's page defines its labels and, for who holds `can_administer`, renames them (`ProjectLabels.svelte`; the objects
keep a renamed label); the Tables and Namespaces lists carry a labels column and a label filter (`label-filter.ts`) fed by `labels/objects`
of the list's own project, or of every project the reader sees in the workbench's panel (`label-index.svelte.ts`). Nothing in
the console reads a tier: a namespace's layer, where a project wants one, is a label it defines. Connect (`#lib/data/ConnectSnippets.svelte` over `#lib/data/connect.ts`) gives a pylance and a
LanceDB snippet that reach a table, a namespace or a warehouse through the catalog's Lance REST namespace
(`lance_namespace.connect("rest", {"uri": <origin>/api/catalog, "headers.Authorization": ...})`), with the bearer read from
`SJOBOD_TOKEN` and the storage credential the catalog vends on each open; it names the issuer and the audience scope from
`/config.json` (`auth.issuer`, `auth.scopes`) and holds no secret. A table that is locked, or has a classified column, gets one snippet
instead (`rowsSnippet`), which reads the rows through `CountTableRows` and `QueryTable`: the catalog vends nobody a
credential for it (ADR 0148), so code that opens its files fails. The page judges that on main's schema, as `describe`
answers it; a column classified only on a branch does not show there. The Copy token button puts the reader's own access
token on the clipboard and nowhere else (never the page, storage, or the bell: it is no `command`), and the page says that
it carries all their rights and when it ends. Run a changed snippet as written against a real catalog before it ships.

**A lock on a table or a namespace** stands in the page's head on every tab: the mark (`#lib/locks/LockedBadge.svelte`, on the
workbench's bench too) and each lock with where it lies (`ObjectLocks.svelte`), from the `locks` of `labels/describe`. A lock without
a name lies in a project whose labels the reader may not see. `locksOver` (`object-locks.svelte.ts`) is the one place that says how
the reader stands to them. The door's 403 never says that a lock is the reason, so it compares two actions that ask the same
grant, of which a lock takes one away: `can_be_notified` and `can_read_data` on a table, `can_rename_within` and `can_create_table`
on a namespace. Both refused means no grant, and then nothing tells whether the lock would let them in. A project that waits
for its locks refuses everybody, which comes first. Its record says so (`expected_locks.waits`) only to who reads the project
whole or manages its locks. Anybody else learns it from a refusal, by the problem type that `projectWaits` (`#lib/api/client.ts`)
names, never by its sentence: `waiting.svelte.ts` keeps the sentence for the page's head, and the preview and a refused write
show it. The catalog says it of the object's own project alone, so a clone whose source's project waits is refused with no reason
and no lock listed; the page then says that the reader has access and something else keeps the rows. In place of refused rows
stands `RowsRefused.svelte`; a refused write of rows adds the lock to its rule (`refused-write.ts`). Every change of a lock has
all rights on tables and namespaces asked again (`readEveryRightAgain`).

**The Preview tab's choice is the address's** (`#lib/data/TablePreview.svelte`, `preview-choice.ts`): `?version=` and
`?branch=`, shared with the Versions tab, and one `?column=` per chosen column, absent for the latest version and for every
column. A tag is offered beside the version and branch it names. The catalog's query door reads main alone and answers 406
for a branch, and 403 for a column the reader may not see; both are shown in its words with the pickers kept. The rows are
always read at a version by its number, the newest one's too, because a row's files are asked for later, by its place in
that version (`#lib/data/cells/cell-file.svelte.ts`): a blob column's from the blobs door, up to 2 MiB of each as its cell
comes on the screen, and the rest once it is opened (above 50 MiB once the reader asks, and of one the page cannot show
once it is saved); a plain binary column's out of the answer itself.

**A file from a table is what its first bytes say** (`cells/file-kind.ts`), and any other is handed to the browser as
`application/octet-stream`: an SVG or an HTML document opened from an object URL runs with the console's origin and its
signed-in reader, and the name and MIME columns beside it are written by whoever may write the table.

**A cell's value is printed to its last digit** (`cells/value-text.ts`), from Arrow's own integers: `String()` of what
apache-arrow answers rounds a nanosecond timestamp and shows a decimal as its 32-bit words.

**The Namespaces page reads and writes through the catalog's own doors** (`NamespaceRegistry.svelte`,
`warehouse-lists.ts`). It lists each of the project's warehouses (`GET /v1/namespace/<warehouse>/list`), one request per
warehouse, and takes the nested namespaces and the counts from the warehouses' tables, a table counted for every
namespace above it (`namespacesAbove`, `#lib/api/identifiers.ts`); a
warehouse whose listing failed (a deactivated one answers 403) is named with why, never folded into "no namespaces".
Its create makes a namespace directly under a warehouse with the spec's CreateNamespace on `<warehouse>$<name>`
(`createWarehouseNamespace` in `warehouses.api.ts`). There is no warehouse-binding door.
