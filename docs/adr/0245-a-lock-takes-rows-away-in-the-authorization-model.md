# 0245. A lock takes rows away, in the authorization model (2027-01-01)

**Status:** accepted; the model and the doors that write a lock are built. Amends
[ADR 0211](0211-labels-a-project-defines-replace-tiers-and-the-run-rule-stands-alone.md): an ordinary label still authorizes
nothing, a locked one does.

## Context

Access is granted per object, and whoever owns a table reads it. Regulated data needs a second condition that the owner cannot
lift: these rows are confidential, and only the people named for them reach them, wherever they lie in the project.

Every door that gives out or changes rows asks OpenFGA for a relation, and so do the decision door and the credentials. Those
relations are the one place they all share.

## Decision

1. **A lock is an OpenFGA type, and a table or a namespace points at its locks.** A relation that reaches rows is *the rung, but
   not blocked*. `blocked` follows the locks on the object, on everything above it and on a clone's source. It is subtracted, so a
   table without a lock answers as before, and one under two locks asks a clearance for both.
2. **The lock holds who is let past it**: `cleared` for the rows, with or without an end, and `upkeep` for the files. Both name
   people and accounts, never a role, since a project's administrator fills roles.
3. **A project's `lock_manager` decides about its locks.** `admin` and `security_admin` do not reach it. The estate's administrator
   appoints one (`can_appoint_lock_manager`), or git declares it (`can_declare_locks`, which the estate role `lock_operator` gives, apart from `can_declare_grants`).
4. **No grant door hands out any of this.** Those doors take only a relation that has a `can_grant_<relation>` on the type, and
   refuse another with 403 before they admit git's identity. `lock_manager`, `cleared`, `upkeep`, `everyone`, `lock` and `source`
   have none, and no grant door serves the type `lock`. A `can_grant_` for one of them would open all of those doors.
   The estate administrator's tuple door refuses `lock`, `lock_manager`, `source` and every relation of a `lock` too: the locks'
   own doors keep a row of each, which a tuple written there would lack. It deletes two of them where no record accounts for one:
   a `lock` edge without a row, and a `source` edge between two standing tables that the clone's record does not name. Where one
   of the two has ended it refuses, since a clone may still read an ended source's files and no record can say so. An edge with an
   id that is no uuid as the catalog spells them is deleted: no table had that id, so no lock depends on it.
   It refuses too what opens or deletes files under a lock and belongs to an account that git names: `maintenance` on a warehouse,
   and `reclaimer` and `reconciler` on the estate. Whoever else holds one loses it, with an alarm: `maintenance` at the lock
   repair, within five minutes, and the two roles at the declaration's tick, within one.
5. **A lock manager sees names.** It sees the project, its warehouses and its namespaces, as a creator does, and of a table the
   name alone (`can_see_name`): not its columns, its path or its history.
6. **Nobody gets a locked table's files but its upkeep account.** `can_vend_read` and `can_vend_write` are false for everybody
   under a lock, the cleared included. `can_vend_upkeep` needs the reader's and the maintainer's rung and a name on every lock of
   the table, and is false where no lock lies. It gives the account what it would be given without the locks and never more: the
   write tier a compaction job gets (ADR 0162) where the table is described or declared, and a credential that reads at the
   credentials door. What it commits is a compaction or an update of an index the table has; a new index takes a writer's rung.
   It is never given the maintain tier, which deletes files. What an erasure leaves is deleted by the catalog when the erasure is
   verified, which the account may ask for.

### What a lock does to each relation

*Blocked* means refused to whoever some lock has not cleared.

| Relation | Under a lock | Why |
| --- | --- | --- |
| **table** `can_read_data`, `can_write_data`, `can_restore` | blocked | They read or change rows |
| `can_overwrite` (new) | blocked | It replaces the rows of a table that stands |
| `can_request_erasure` (new) | blocked | Its condition is a question about the rows |
| `can_discard_history` (new) | blocked | Deleting a version or a branch, and the retention policy, take rows away for good |
| `can_maintain` | refused unless each lock cleared the caller or named it for upkeep; the platform's maintenance passes | Compaction, and verifying an erasure |
| `can_create_version` | blocked for a writer; else as `can_maintain` | The staged operation then asks its own relation |
| `can_vend_read`, `can_vend_write` (new) | refused to all | No direct file access |
| `can_vend_upkeep` (new) | the upkeep account alone, if it also reads and maintains by its grants | The one exception |
| `can_vend_maintain` | open | The platform's maintenance alone holds it, and it goes on. No door gives it, and the repair takes it from anybody else |
| `can_deregister` | refused unless the caller manages each lock | The files could be registered again without the lock |
| `can_move` | refused unless the caller manages each lock above the table (`unmanaged_above`) | Those locks stay behind; the table's own travel |
| `can_move_under_same_locks` (new) | open | For a move that leaves no lock, which only the recorded places can tell |
| `can_drop`, `can_skip_recovery_window` | open | It shows nothing and can be undone until the trash is emptied |
| `can_get_metadata`, `can_see_name` (new), `can_be_notified`, `can_decide_access` | open | They tell that the table is there, and no row |
| `can_classify` | open | It labels a column and reads none. Clearing a class opens no file, since a locked table gives none |
| `can_update_tag` | blocked | A tag keeps its version. Moved away, it lets the retention policy delete those rows |
| `can_create_branch`, `can_create_tag` | open | They name versions and let go of none. Writing to a branch is `can_write_data` |
| `can_set_contract`, `can_set_protection`, `can_label` | open | Settings. The label doors must refuse a label that is a lock |
| `can_grant_*`, `can_revoke_grant`, `can_read_assignments`, `can_review_access` | open | A grant clears nobody |
| **namespace** `can_create_table`, `can_register_table`, `can_create_materialized_view`, `can_accept_moved_table` | blocked | Each brings rows into a locked place |
| `can_discard_history` (new) | blocked | The retention policy of the tables beneath |
| `can_rename_within` (new) | open | A rename that stays in the namespace brings no row in |
| `can_create_namespace`, `can_delete`, `can_skip_recovery_window`, `can_override_descendant_protection` | open | No row. The place is kept by its path, so a namespace made again is locked before anybody can use it. None of them ends a namespace before what was dropped from it |
| its other relations, the grant verbs included | open | As on a table |
| **warehouse**, every `can_*` | unchanged | No door places a lock on a warehouse. It has the `lock` edge and the five relations that follow it for the speed of ListObjects alone |
| **project** and **warehouse** `can_release_place` (new), **project** `can_register_at_place` (new) | the lock manager's | Deleting what holds a locked place, and registering files where one was. They are apart because the audit record of a check holds the verb and the object, and nothing else that tells one act from the other |
| **materialized view** `can_read`, `can_refresh` | blocked by the locks above it | It has no lock and no source edge of its own |
| its other relations | open | As on a table |

### The doors that must ask another relation

A row marked done asks the third column's relation. For the others, the second column holds until they do.

| Door | Asks now, and so | Must ask |
| --- | --- | --- |
| Create with `mode=Overwrite`, and a staged `Overwrite` | Done | `can_overwrite` |
| `erasure` | Done | `can_request_erasure` |
| `credentials`, and a describe or declare that gives one | Done | `can_vend_read`, `can_vend_write`, `can_vend_upkeep`. A cleared caller is answered without a key, as for a classified column, and is refused nothing. `can_vend_upkeep` opens the write tier at a describe or declare and the read tier at `credentials`, each recorded with its locks; `credentials` still asks `can_write_data` for the write tier and `can_vend_maintain` for the maintain tier |
| Deleting a version or a branch, and a table's retention policy | Done | `can_discard_history` |
| Deleting a tag | Done | `can_discard_history` |
| `maintenance/run` | Done | `can_discard_history`. The platform's own timed pass asks no door and goes on |
| A namespace's retention policy | Done | `can_discard_history` on the namespace |
| A rename within its namespace | Done | `can_rename_within` |
| A rename into another namespace | Done | `can_move_under_same_locks`, and `can_move` too where the places show that a lock is left behind |
| The two listings that answer table names alone (`GET /v1/table`, a namespace's `table/list`) | Done | `can_see_name`, in place of `can_get_metadata` and as often. `include_declared=false`, which tells whether a table was ever written, and a request under a permit ask `can_get_metadata` still, and so does the table search, which answers uuids, protection and labels. Every other door refuses a lock manager a listed table as it refuses an absent one |
| Deleting a warehouse or a project that holds a locked place | Done: whoever lacks the right is refused with 409, as long as a lock lies in the warehouse or on files in its bucket, or a lock of the project lies anywhere | `can_release_place` on it, beside what it asks today |
| Registering files at a location remembered as locked | Done | `can_register_at_place` on the project of each such lock, beside what it asks without one |

Drop, undrop, `branches/restore` and `maintenance/preview` keep `can_drop` and stay open. Moving a table into a locked
namespace asks a clearance there (`can_accept_moved_table`). The places are judged in the transaction that records the move
on the table's row. Until the table has its new name, no lock can be lifted from a place on the way, and one placed there holds
at once but is finished after the move; while a lock is being placed or lifted there, no move begins. So a request that stops
in the middle of a move can keep such a lock in place for 15 minutes, until the catalog finishes the move.

**A table takes no rows while it moves to another namespace.** It is under the destination's locks before the move is final, and a
move that is undone takes it back out from under them, with every row written meanwhile. So until the move is settled every commit
and every new branch answers 409 (code 14), and so does a request for a credential that writes; an unasked-for one is left out of
the answer. Reading goes on. A commit that was authorized before the move began lands only if it was also last checked before. A
write credential given before the move works until its end, but what it writes still needs a commit. A rename within the namespace
changes no lock and refuses nothing.

**A clone takes no rows while a table that it reads moves to another namespace**, at any distance. It follows that table under the
destination's locks, and back out of them when the move is undone. So it answers as a moving table does, and the message does
not name the table that moves, which the caller may not see. A table that reads no other is asked nothing more, and a clone one
statement. The orders of events, for a write to the clone:

- The move is recorded before the last look at it: the write is refused, whether the move began before the request named the
  clone, before its rights were asked or after.
- The move is recorded after that look: the write lands. Its rights were asked before the destination's locks reached the clone,
  so no row was written under them.
- The move is undone before that look: a request that came earlier is refused, since the undo changes the revision of each clone
  in the transaction that clears the move. So a request on a clone can be refused once although nothing moves any more. One that
  came later was judged without the destination's locks.
- The move is finished: the clone stays under the destination's locks, with every row in it.

A clone that is registered during the move takes no rows either. One that is deregistered during it leaves its files without the
destination's locks if the move then finishes, and they hold only rows that were written before those locks reached it.

No rename leaves its warehouse, and a warehouse belongs to one project, so a lock never meets a table of another project by a
move. A table gets there by a copy, which the next paragraphs hold to its locks; by a deregister, which only the manager of each
lock on it may do, and a register; or as a shallow clone, which stays under the locks of the table it reads.

A copy is a table of its own, and no lock on what it came from reaches it. So a write that names its inputs is refused, 403, unless
its target is under every lock that each input is under: on the input, above it, and on or above what the input reads. Whoever
manages each lock that the target lacks may write all the same (`can_lift` on the lock, under a permit both the account and the
person), since they could lift it. `can_move` is not asked: it also asks to own the table. One place judges it for every door,
behind the right to read each input (`catalog.api.authz.locked_inputs`), so an input the writer may not read is refused in the
words of one that does not exist. What is judged:

- The rows say which locks lie where. OpenFGA is asked whether the input is `locked` too, and where no row accounts for a yes the
  write is refused for everybody. An input that has a lock with a row and another without one is judged by the row alone.
- A lock being placed or lifted counts on the input and not on the target, unless one place covers both. A target that does not
  exist yet is under the locks above its name. The version of an input that was read does not matter.
- All of it is read at one moment (`REPEATABLE READ`). When a source ends, its locks pass to its clones, and statements that each read
  a moment of their own could find such a lock on neither.
- The locks are judged once, at the request, and for a staged commit when it is committed. A lock placed on the input after that,
  or lifted from the target after that, does not stop the write: the rows were read before the one, and the other is a manager's
  act.
- A write lands in the table whose locks were judged, or in none. Dropping a table is open to its owner under a lock, so the name
  can hold another table by the time of the write. Every mode of create is therefore held to the uuid that was judged: where that
  table is gone, or another one has the name, it is refused, 409 (code 14). Where no table had the name, only the locks above the
  name count, and a table that came meanwhile is refused too. `insert`, `merge_insert`, `update`, `add_columns` and
  `version/create` open the table by its uuid and revision as they always do. A `register` whose name had a table when it was
  judged is refused, 409 (code 5).
- `update`, `add_columns` and `register` put no run into a commit, and the inputs a request names there are judged all the same.

**A writer who names no input is not caught.** The catalog sees what somebody may read and not what a write came from. A namespace
that declares the run rule (ADR 0211) makes each write name its inputs, and refuses the doors that cannot. Somebody cleared who
leaves an input out, or writes the rows outside the catalog, is not stopped there either; the audit trail shows what they read.

A door that makes views must carry the locks of every table the view reads: a view has no source edge, so a lock on one of
those tables does not reach it. No door makes one today: create answers 406, refresh refuses everybody.

A writer's words can name a row's value: a delete's or an update's predicate, and the properties it gave its commit. The commit
log and the transaction's description leave them out for a caller without `can_read_data`, and say that they did.

A retention policy set above the lock, on the project or on a namespace over the locked one, also governs the locked tables that
have none of their own. Its door asks about the object it is set on, so `can_discard_history` does not refuse it.

## Consequences

- **A lock fails open where its tuples are missing**, and the model cannot close that:
  - Without `lock#everyone@user:*` a lock refuses nobody. It is written before the lock's first edge and deleted after the last.
  - A clone follows its source's tuples, and the end of a source deletes every tuple on it. So first each clone that reads it gets
    an edge to what lies behind it, a clone that owes its own deregister too, since that may fail and give the clone back. A
    lock placed later on the source's own source then reaches the clone, also where the three lie in different projects.
  - **The locks on the ended source go to its clones.** They would go with its tuples, its own and those above it, and a clone that
    still reads its files would be open. So in the transaction that deletes the source's row, and for a table that keeps its row
    (one released from the trash) before its tuples go, each of them gets a place on every clone that reads the source directly.
    The clones of those follow over their own edges. The source's tuples go only after the edges of these places are written, so
    a stop after any step leaves no clone open, and the timer settles the places. A table's row is deleted in one function,
    `ended_sources.end_table_row`, and its relations in one, `ended_sources.revoke_relations`, so that no way of ending a table
    leaves this out.
    Such a place is listed at the lock's door and lifted there, and ends with the clone. A lift from
    the source afterwards does not lift it, which can only refuse too much.
  - **A namespace ends after everything dropped from it.** A lock reaches a trashed table, and the clones that read it, over the
    table's `parent` edge, and a lock placed later and a project's gate reach them the same way. So a drop that would end a
    namespace for good, an Overwrite, and the release of a namespace from the trash are refused, 409 (code 3), while the trash holds
    something dropped from it that is not released. `can_skip_recovery_window` does not lift that. A drop into the trash is refused
    under the fence that an ending raises, so none comes in between. Maintenance asks for a refused release again every 15 minutes
    for as long as it is refused, so each namespace follows what was in it. The bytes of a destroyed table do not hold its
    namespace: no clone can read it.
  - **A namespace that ended earlier than that is put back.** The repair finds each namespace that something unreleased was dropped
    from and that neither stands nor is in the trash unreleased. It writes the trash entry again under the same uuid, already past
    its deadline, with its `parent` edge. Every rule that finds namespaces by their name then counts it: placing and lifting a lock,
    the repair, the gate. Laying the lock's edge on the lost object alone would leave it out of the lift and of the gate. Such an
    object is open until the first repair, which runs before a pod serves, or later where its bucket could not be read.
  - **A place may so lie in another project than its lock.** It is the lock's: the managers of the lock's project see it and lift
    it, and `labels/describe` names that project. Who deletes the lock's project must
    hold the right to release it, and the delete takes it off the clone before it deletes the lock.
  - **The locks on the ended source stay on its files.** An end that may leave the files writes each lock that held on the table, its
    own, those above it and those of every table it reads at any distance, as a place at its location and at each of its data
    directories, in the transaction that deletes its row. The rows written into a clone lie in its own files, and another table may
    later be registered where its source was. So a lock lifted from the source after the clone has ended still lies on the clone's
    files until it is lifted there, which can only refuse too much.
    No place is written where the files are known to be gone: a create that is undone, and the end of a table whose files were
    purged. A registration that is undone before its dataset was admitted writes none either. What covered the files before it
    still lies there, and whoever may register could otherwise lock files for good by failing.
    OpenFGA holds no edge for such a place. `GET` shows it as a `location`, a manager lifts it like any other, and it keeps the
    definition from being deleted.
  - **Deleting a warehouse or a project opens no file.** Where the bucket is kept, the places on its files outlive the warehouse, and a
    warehouse made over the bucket again, in any project, finds them. A purge of the bucket ends them with the files, those on the
    data directories it deletes from other buckets among them. Places on namespace names end with the warehouse, since the names
    are gone. The 409 of a warehouse's delete names the locks of the warehouse's own project, and says of any other only that a
    lock of another project lies there.
  - **The files outlast the lock's project too.** Its delete lifts its locks from every table and namespace, and leaves the places on
    files without a lock. Registering there asks `can_register_at_place` of the project the files are registered in, and the new
    table is under no lock: whoever deleted the project held the right to release all of its locks. The estate's own warehouse
    belongs to no project, so nobody registers them there.
  - **Registering never opens files; a lift does.** A register at such a location, at one that contains it or at one within it asks
    `can_register_at_place` on the project of each lock there, whoever calls, and its refusal names neither the lock nor the table.
    The new table gets the locks as places of its own in the transaction that writes its row. Their edges are written once that has
    committed, and before anybody holds anything on the table. The places on its files stay beside them until the registration is
    settled, and go in that transaction, so one that is refused or stops leaves the files locked as they were. One that contains
    the new table's location stays for good, since it covers other files too. A table that names such a data directory is refused
    unless each lock there lies on the table itself; where the lock went with its project, `can_register_at_place` is asked as for
    the location.
  - **A table takes nothing until its registration has admitted its dataset.** Undone, it would leave rows written under its locks
    in files that no lock covers. So every door that opens, reads, describes or commits to it or gives a credential for it answers
    409 (code 14), and so does a lock placed on it by hand. The catalog settles it after 15 minutes. The file store knows no
    registration: a credential given before, for an earlier table on the same files, works until its end.
  - **A clone whose source has ended is registered by nobody** until the source is registered again, because the catalog asks for
    the right to read each source and the ended one has none to ask about. The source then has its locks back, and the clone
    follows them. Where a lock held on the clone when it ended, its files have it too, and registering them asks
    `can_register_at_place` besides, whatever is registered where the source was.
  - A registration writes the clone's `source` edges in the transaction that writes its row, before anybody holds anything on the
    table, and again in the one that writes its base record, since a source can end between the two. So a lacking edge is one that
    somebody took away, and the repair that writes it raises `relation_changed`.
  - A clone registered before this release has no `source` edge. `catalog.services.source_edges` writes them from the recorded
    bases, before the catalog serves and again with every repair, and raises no alarm while no lock lies anywhere. The repair
    deletes none, since an edge can only refuse.
  - The repair reports a `lock` edge that no record explains only where it can name the namespace: in the warehouses of the
    lock's own project whose bucket it read. An edge to a namespace of another project refuses readers there unreported.
  - A starting pod judges the locks for at most 120 seconds, and then serves past what it could not judge: a bucket it cannot
    read, a project that is busy or fails, or the rest of a large estate. A lock lost there refuses nobody until it is judged.
    The other choice is that one of them keeps every pod from starting. What was left is judged again every 30 seconds until
    it is done. Only OpenFGA or the database not answering keeps a pod from starting.
  - A base at which no table is has no edge. A lock lies on a table, so none can lie there, and it refuses no lock either.
- **A clone reaches every table its base record names.** An edge to one of them is left out where another of them leads to it, so
  a clone of a clone names its direct source alone. The record of a location that was used again also names what the clone
  before it read, so a clone can have two edges, and a lock can refuse more than it must. A table in the trash, or with an
  unfinished step, leads to nothing: its end would take the way along.
- **A chain of clones is at most 8 links long**, and a ring, which takes locations that were used again, has no end. Such a clone
  gets no edges, and no lock is placed in a project that has a table of the chain (409, code 14). A registration that
  would make a longer one, or a ring, is refused the same way before it writes anything. OpenFGA answers an error, not a no, for a question of more than 25 steps, and each link, each namespace and the lock
  take one. That holds with no lock anywhere. Measured on OpenFGA 1.23.1 at its default limits, for all 13 `can_*` of a table
  that follow `source`, with each link under namespaces of its own:

  | Longest chain that is answered | No lock | A lock on the first source |
  | --- | --- | --- |
  | 7 namespaces, the deepest a name can have | 16 links | 16 links, and 15 for `can_deregister` |
  | 1 namespace | 22 links | 22 links, and 21 for `can_deregister` |

  A released source whose edges stand still counts as a link. Ten locks in place of one change nothing. ListObjects of
  `can_read_data` still listed every table of chains of 20 links.
- **A pod of the release before asks its own model**, in which there are no locks, and gives the rows. So no lock may be written
  before the last such pod is gone, and going back to that release would open every lock. Revision 0053, which makes the
  table of the recorded places, raises the schema's floor, so an older image refuses to start. A pod that runs already is not
  stopped by it, and no door checks for one: the first lock is placed after the rollout has ended (`docs/OPERATORS.md` §9).
- **What a door has answered holds.** A request that stops before its answer is finished within a minute.
- Asked about `role:<id>#assignee`, OpenFGA matches no `user:*` and says yes. The access doors ask about a member who holds nothing
  else instead, which answers rightly. A new door that takes a userset must do the same.
- **A relation followed `from parent` must stand on every type a parent can be.** Where one lacks it, OpenFGA's language
  package (v0.3.2, `weighted_graph_builder.go:152`) fails to build the weighted graph of the model, and OpenFGA 1.23.1 drops
  that error (`pkg/typesystem/typesystem.go:276`). The whole model then goes without the graph: the answers stay right, and
  every path that needs it is off, the fast one of ListObjects among them. It shows in the relations that subtract a lock and
  not in `can_get_metadata`. With the five relations missing on `warehouse`, `can_read_data` over 2,000 tables took 1,320 ms,
  and for a caller no lock has cleared the list ran into the 3 s deadline and came back shorter without an error. With them
  there it takes 8 ms. Leaving out any one of the five keeps it slow.
- Someone whose clearance has an end does not become the owner of a table they create, as with any right that ends (ADR 0227).
- **A namespace made where a lock lies is locked from the start.** The create files the new uuid, reads the places at its name,
  writes each lock's `everyone` and its edge, then the owner and the `parent` edge, and then the name. It holds the places until
  the edges are written, so a lift waits for it, and it is refused (409, code 14) while a lift from there is unfinished. A place
  is recorded before its step reads the filed creates, so either the create finds the place or the step finds the create. A
  namespace beneath a place has its `parent` edge as early. A create that failed can leave an edge on a uuid that no namespace
  has, which refuses nobody anything.
- A table that no uuid identifies has no object, so the model cannot ask the lock on the namespace above it. No door serves its
  rows. The three that could move it out from under the lock ask the recorded places by its path, and refuse with 403 where one
  covers it: a deregister, a cascade of a namespace above it, and a register of its files under another name. The first two ask
  in the transaction that takes the table, which the catalog's timer shares with the request. So a cascade that was under way
  when the lock was placed waits: its drop stays owed, the timer asks again at each tick and finishes it once the lock is lifted,
  and it counts as no failure. The warehouse's trash says so in `waiting`.
- **An edge that can outlast a table whose registration was undone, accepted.** It takes a repair that writes the `lock` edge between
  the two revokes of the undoing, and OpenFGA failing at the second. The edge lies on a uuid that no row has, so it opens nothing,
  but each repair raises `relation_changed` until an estate administrator (`can_administer_authz`) deletes it at the tuple door.
- **Two windows the repair closes, accepted.** Both leave a table or a namespace without the `parent` edge over which a lock above
  reaches it, and let in only who holds a grant on the object itself:
  - An estate administrator deletes the edge at the tuple door. The door raises no alarm of a lock. The repair writes the edge back
    and raises `relation_changed`, so the object is open for up to about 5 minutes, or longer while the repair cannot finish.
  - A create reads its parent again once the name stands, and undoes itself where the parent was dropped or replaced meanwhile.
    Where it stops between the two, its edge leads to the namespace that ended. A namespace is open until the next repair, up
    to about 5 minutes, and a table until its step is settled after 15. Writing the owner only after that reading would close it,
    but a stop would then leave a name that nobody holds and its creator cannot see.

- **A project names the locks it expects, and waits behind a gate until each of them stands.** An installation made again from
  git lands its resources in any order, so without this its rows would be open until the lock comes. A lock stands when it is
  defined, the project has a lock manager, and it lies settled on a namespace or a table, and on every namespace that git's
  definition of it names.
  - Git's definition names all the places of a lock (`places`), since they are laid one request at a time and the warehouse of one
    may land later: the first place alone would open the rows at the others. The names are kept on the definition
    (`sjobod.label_definitions.declared_places`), each definition replaces them whole, and a release empties them. They lay nothing,
    and neither the namespace nor its warehouse need be there. A place counts whoever laid it, and one being lifted, or whose
    warehouse was deleted, does not. The lock endpoints show them, and a project's list of labels does not, since its readers may
    not see each namespace. A lock made by hand names none: place it everywhere, then name it.
  - The gate is an object of type `lock` without a label, a manager or anybody cleared for it. Its edge lies on every warehouse
    of the project, and its `everyone` tuple shuts it. The model does not change, and a project that expects no lock has no gate:
    its doors that read or write rows run the same statements and ask OpenFGA the same questions as before.
  - While it is shut, nothing that a lock stops goes through for anybody, the cleared and the estate's administrator included: no
    read, no write of rows, no new table, no credential for files. Names, settings, namespaces, roles, grants and the locks
    themselves stay open. So a name added to a project in use stops its pipelines until that lock stands. Place the lock first.
  - Whoever may declare locks names them, or a lock manager of the project. Its administrator may not, since taking a name off can
    open rows. In a project that git declares it takes git's identity, and the right to declare locks beside the one to declare
    projects.
  - **No table ends for good while it is shut** (409, code 14; a deregister 403). A clone in another project reaches the gate only
    through the table it reads, so the end of that table would open the clone. The timers keep such an end owed. Dropping into
    the trash and undrop stay open. A table that ended before the name was added is out of the gate's reach, as it is out of a
    lock's. A deregister runs 38 statements, 42 for a clone, and two of them
    ask about the gate: one before the name goes, and one in the transaction that ends the row, since the gate may shut in
    between. It asks OpenFGA nothing more.
  - **Neither a gate shuts nor a lock is placed while the catalog ends a table of the project** (409, code 14, for a minute, and up
    to 15 where a catalog pod was stopped meanwhile, since its step is taken over only when its lease ends). The timer, a release
    from the trash and a warehouse's delete remove the table's relations first and its row after them, because the row alone
    brings a later try back to what a stopped one left, and the audit that finds such relations without a row is off by default.
    In between, a clone no longer reaches a lock through the table. So each first marks the row in a transaction that holds the
    project's locks, and a request that would shut the gate or place a lock refuses while a marked row stands. A release or a
    delete that stops half way leaves the mark when its step is given up. Maintenance asks for the release again within the hour,
    and a delete goes on when somebody sends it again. No undrop restores a marked table, since some of its grants may be gone.
    The check looks at the tables of its own project
    alone: a clone of a table that ends in another project has its own edge to what lies behind before the relations go.
  - The project's row says that it waits before OpenFGA does, and the request answers after both. One that stops in between is
    finished by the timer within about a minute, and until then whoever could read still can. One that stops while it opens
    leaves the gate shut or open, with the row saying shut, and the timer judges it again. A storage credential given out before
    stays valid until it expires.
    So does the key an upkeep account already holds, 15 minutes by default (`vending.ttlSeconds`), also when a manager or
    git takes the account off, or the lock is handed back.
  - A lock that stops standing later does not shut the gate again, and neither does a place that git adds later. A lock nobody
    manages has an alarm of its own (`catalog.locks.unmanaged_projects`).
    A project that waits is counted (`catalog.locks.waiting_projects`), and a warning follows after 15 minutes.
  - Git may place a lock on a namespace that is not made yet, if its warehouse is there, and the namespace is made locked. The
    answer says of each place whether it exists. A person gets 404, since there it is a typing error.
  - A refusal says that the project waits, to whoever sees the project, and names the missing locks only to whoever may see its
    labels. An agent under a permit is never told the names.
- **Declaring locks is an estate role of its own**, `lock_operator`, which the chart gives the operator's account only with
  `operator.declaresLocks`. No door gives it, and the catalog takes it from whoever git does not name. So an operator of an estate
  that keeps no lock in git can make nobody a lock manager.
- **What git lets go of passes to the lock doors and goes on standing.** The release door clears the mark of one lock, its places
  and whom it names, forgets the places its definition named, and of the managers it is sent, since a manager belongs to the project and another lock may still declare
  them. While git names no `lock_operator` the catalog's tick does it for every lock. A change under way is finished as it was asked
  for: a place being laid is laid, one being lifted is lifted. A manager still being appointed keeps the mark until that is done
  (409 at the door, the next tick otherwise), or the appointment would raise the alarm for one made by hand.

Measured on OpenFGA 1.23.1 over Postgres, 5,000 tables, against the model before, medians:

| Question | Before | No lock on the table | One lock | Ten locks |
| --- | --- | --- | --- | --- |
| one `can_read_data`, allowed | 2.8 ms | 2.9 ms | 2.9 ms | 3.2 ms |
| 1,000 tables judged in batches of 50 | 660 ms | 851 ms | 904 ms | 1,570 ms |

ListObjects over 4,400 tables, 4,000 of them under one lock where there is a lock, cut at 1,000 answers:

| Question | Before | No lock | One lock, cleared | One lock, not cleared |
| --- | --- | --- | --- | --- |
| `can_read_data` | 8 ms | 8 ms | 9 ms | 14 ms |
| `can_write_data` | 6 ms | 6 ms | 9 ms | 14 ms |
| `can_maintain` | 7 ms | 7 ms | 7 ms | 14 ms |

A caller who is not cleared gets the 400 tables outside the lock, all of them, and none beneath it. So the two doors that list by
these relations, `GET /management/v1/maintenance/due` and the names of a table's writers, stay as they are.

**A lock does not reach a file outside the lakehouse.** A blob may lie at an external base that the operator approved for a
warehouse (ADR 0094). Whoever may create a table in that warehouse and knows the file's address can point a table of their own at
it, and read it there. So confidential files need a base of their own, approved for a warehouse where only cleared people create
tables.

**A bucket outside the lakehouse can become a warehouse's, and then no older base reads it.** A base recorded when the bucket was
nobody's would otherwise open the manifests and data files of a locked table there. Two rules hold:

- Every door that judges a table's bases asks at each request whether an external blob base reaches storage the catalog governs: its
  root, a reserved bucket, a warehouse's bucket, or one where a table keeps data files. The record sanctions no such base, so the
  table is refused (409, code 19), and so is a clone of it. This holds also for a base recorded while the warehouse is being made.
- A new warehouse is refused a bucket that an approved or a recorded base lies in (400, code 13). Without this rule whoever may make
  a warehouse could stop other people's tables by naming their bucket. The answer names no table and no other project. It is the
  status of a reserved bucket: sending it again does not help until an estate administrator frees the bucket.

One window is accepted: a key given out before a warehouse was made on the bucket it opens works until its end, 15 minutes by default
(`vending.ttlSeconds`). No key opens an external blob base.

## Alternatives considered

- **`cleared from lock` beside the rung.** A clearance for one of several locks would do, and a table without a lock would admit
  nobody.
- **The locks as rows, and a second question at each door.** One door that forgets it opens the lock.
- **The type `classification`.** It is the estate's, a lock is a project's, and a classifier can clear its value.
- **A switch on the project or the warehouse instead of a gate.** Every check then asks it, also where no lock is expected:
  16 to 17 % slower on the project, 11 to 12 % on the warehouse.
- **A lock manager as a `describer`.** That shows the columns, the path and the history of every table.
