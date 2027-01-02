"""Locks a part of an estate before its backup, writes to it after, and checks that the restored one reads as it did then.

`scripts/backup_restore.sh` runs each phase as a command, on the estate that `upgrade_from_previous.py seed` made and
recorded before the backup. A phase that finds a difference names every one and exits with 1.
"""

import argparse
import sys
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Final

import lance_namespace
from pydantic import BaseModel, ConfigDict
from upgrade_from_previous import (
    COPY,
    DAILY,
    DOOMED,
    ESTATE_ROOT,
    ESTATE_WAREHOUSE,
    EVENTS,
    LEDGER,
    LOCK,
    PROJECT,
    RAW,
    RESTORED,
    SEALED,
    DifferenceError,
    DoorError,
    Estate,
    Pod,
    Seeded,
    audit_report,
    change_lock,
    commit_run,
    counted,
    define_lock,
    differences,
    findings_of,
    id_of,
    move_the_trash,
    path,
    read_estate,
    read_the_run,
    read_the_write,
    require,
    signed_in,
    table_state,
    tuples_on,
    write_raw,
    write_through,
)

from catalog.services.declaration import Declaration


#: Created after the backup, so the restored catalog must not know it.
LATE: Final = f"{RAW}$late"
#: A namespace without a lock, and its tables: one locked before the backup, one whose lock is lifted after it, and one
#: that is locked only after it.
OPEN: Final = f"{PROJECT}$open"
VAULT: Final = f"{OPEN}$vault"
LIFTED: Final = f"{OPEN}$lifted"
LATER: Final = f"{OPEN}$later"
#: An account no pod runs under. The lock only names it.
UPKEEP: Final = "kubernetes~system:serviceaccount:default:upkeep"
#: How many rows each table under the lock, at whatever moment, holds.
ROWS: Final = frozendict({LEDGER: 5, COPY: 5, VAULT: 2, LIFTED: 2, LATER: 2})
#: Who is granted a read on every one of those tables. The pipeline, which made them, is never cleared. The analyst's clearance
#: is taken away after the backup and the grantee's given, and the reader's has an end.
READERS: Final = ("pipeline", "analyst", "reader", "grantee")
_LOCKED_THROUGHOUT: Final = (LEDGER, COPY, VAULT)
#: The tables whose rows each part is refused, by the moments the catalog's database and OpenFGA are from. The database
#: says who is cleared, and a place that either of the two knows refuses.
REFUSED: Final = frozendict(
    {
        "at the backup": {"pipeline": {*_LOCKED_THROUGHOUT, LIFTED}, "grantee": {*_LOCKED_THROUGHOUT, LIFTED}},
        "after the backup": {"pipeline": {*_LOCKED_THROUGHOUT, LATER}, "analyst": {*_LOCKED_THROUGHOUT, LATER}},
        "with a newer openfga": {"pipeline": set(ROWS), "grantee": set(ROWS)},
        "with a newer catalog": {"pipeline": set(ROWS), "analyst": set(ROWS)},
    }
)


class Lock(BaseModel):
    """The lock, the project's lock managers and whether the project waits for it, as the catalog answers them."""

    model_config = ConfigDict(frozen=True)

    lock: dict[str, Any]
    managers: dict[str, Any]
    expected: dict[str, Any]


class After(BaseModel):
    """What was written after the backup, and the estate read once it was."""

    model_config = ConfigDict(frozen=True)

    events_version: int
    #: The id under which the commit feed announced the insert into the events table. The restore discards that commit.
    events_announced: str
    daily_version: int
    late_uuid: str
    estate: Estate
    lock: Lock


def read_lock(pod: Pod) -> Lock:
    """The lock as its manager is answered it, and what the project says of the locks it expects."""
    manager, project = pod.parts["stranger"], f"/management/v1/projects/{PROJECT}"
    return Lock(
        lock=manager.call("GET", f"{project}/locks/{LOCK}"),
        managers=manager.call("GET", f"{project}/lock-managers"),
        expected=pod.admin.call("GET", project)["expected_locks"],
    )


def lock_differences(pod: Pod, *, wanted: Lock, moment: str) -> list[str]:
    """One line for each thing that differs from `wanted` in the lock, or from `REFUSED` at `moment` in who reads what."""
    got, expected = read_lock(pod).model_dump(), wanted.model_dump()
    found = [f"{moment}: the lock's {field} reads {got[field]}, not {value}" for field, value in expected.items() if got[field] != value]
    for part in READERS:
        refused = REFUSED[moment].get(part, set())
        for table, rows in ROWS.items():
            read, held = counted(pod.parts[part], table), None if table in refused else rows
            if read != held:
                found.append(f"{moment}: the {part} counts {read} rows in {table}, not {held} (None is a refusal)")
    return found


def lock(dex: str, catalog: str, *, record: Seeded) -> tuple[Seeded, Lock]:
    """Lock a namespace and two tables, clear people with and without an end, and have the project expect the lock.

    Returns:
        `record` with the estate read again, since a lock manager sees the project's namespaces; and the lock.
    """
    pod, people = Pod(catalog, signed_in(dex)), record.people
    pod.admin.call("POST", f"/v1/namespace/{path(OPEN)}/create", json={"properties": {}})
    # The seed made the pipeline a writer of `SEALED` and the analyst a reader.
    for name, parts in {SEALED: ("reader", "grantee"), OPEN: READERS}.items():
        for part in parts:
            rung = "writer" if part == "pipeline" else "reader"
            pod.admin.call("POST", f"/management/v1/namespace/{path(name)}/access/grant", json={"user": people[part], "relation": rung})
    for table in (VAULT, LIFTED, LATER):
        write_raw(pod.pipeline.namespace(), table, range(ROWS[table]), author=people["pipeline"])
    manager = define_lock(pod, people=people)
    change_lock(manager, "PUT", "places", kind="namespace", id=SEALED)
    for table in (VAULT, LIFTED):
        change_lock(manager, "PUT", "places", kind="table", id=table)
    change_lock(manager, "PUT", "holders", role="cleared", principal=people["analyst"])
    ends_at = (datetime.now(UTC) + timedelta(days=30)).isoformat()
    change_lock(manager, "PUT", "holders", role="cleared", principal=people["reader"], ends_at=ends_at)
    change_lock(manager, "PUT", "holders", role="upkeep", principal=UPKEEP)
    manager.call("PUT", f"/management/v1/projects/{PROJECT}/expected-locks", json={"names": [LOCK]})

    made = read_lock(pod)
    shape = {
        "places": (sorted(place["id"] for place in made.lock["places"]), sorted([SEALED, VAULT, LIFTED])),
        "cleared": (
            {held["principal"]: "ends_at" in held for held in made.lock["cleared"]},
            {people["analyst"]: False, people["reader"]: True},
        ),
        "upkeep accounts": ([held["principal"] for held in made.lock["upkeep"]], [UPKEEP]),
        "managers": ([held["principal"] for held in made.managers["managers"]], [people["stranger"]]),
        "expectation": (made.expected, {"names": [LOCK], "missing": [], "waits": False}),
    }
    require(
        [
            *(f"lock: the {what} read {got}, not {wanted}" for what, (got, wanted) in shape.items() if got != wanted),
            *lock_differences(pod, wanted=made, moment="at the backup"),
        ]
    )
    return record.model_copy(update={"estate": read_estate(pod, people=people, role=record.role)}), made


def change_the_lock(pod: Pod, *, people: dict[str, str]) -> Lock:
    """Take the analyst's clearance away and give the grantee one, lift the lock from `LIFTED` and place it on `LATER`."""
    manager = pod.parts["stranger"]
    change_lock(manager, "DELETE", "holders", role="cleared", principal=people["analyst"])
    change_lock(manager, "PUT", "holders", role="cleared", principal=people["grantee"])
    change_lock(manager, "DELETE", "places", kind="table", id=LIFTED)
    change_lock(manager, "PUT", "places", kind="table", id=LATER)
    changed = read_lock(pod)
    require(lock_differences(pod, wanted=changed, moment="after the backup"))
    return changed


def apart(dex: str, catalog: str, *, newer: str, locked: Lock, written: After) -> list[str]:
    """Check the lock on pods started while one database is from the backup and the other, `newer`, from after the writes.

    Returns:
        What was read, one line, for the report.
    """
    wanted = written.lock if newer == "catalog" else locked
    require(lock_differences(Pod(catalog, signed_in(dex)), wanted=wanted, moment=f"with a newer {newer}"))
    return [f"with the {newer} database from after the backup, no place of either moment stands open, and the catalog's database says who is cleared"]


def announced(pod: Pod, table: str, version: int) -> list[str]:
    """The ids under which the commit feed announces `table` at `version`, in feed order.

    A restore does not touch the stream, so it still holds the announcements of commits the restore discarded.
    """
    found: list[str] = []
    cursor = 0
    for _ in range(200):
        page = pod.admin.call("GET", "/management/v1/commit-events", params={"since": cursor})
        for entry in page["events"]:
            envelope = entry["event"]
            for output in envelope["data"].get("outputs") or []:
                if output["name"] == table and output.get("facets", {}).get("version", {}).get("datasetVersion") == str(version):
                    found.append(str(envelope["id"]))
        if not page["events"] and page["cursor"] == cursor:
            return found
        cursor = page["cursor"]
    raise DifferenceError([f"the commit feed did not settle after 200 pages for {table}"])


def after(dex: str, catalog: str, *, record: Seeded) -> After:
    """Make one write of every kind the restore must undo, and read each back.

    They are rows, a commit that names its run, a grant, an undrop, a drop, a new table and changes of the lock.
    """
    pod = Pod(catalog, signed_in(dex))
    people = record.people
    inserted = write_through(pod, label="after", first=500, people=people, granted=DAILY)
    run = commit_run(pod, label="after", first=600, input_version=inserted.version, people=people)
    move_the_trash(pod)
    late_uuid = write_raw(pod.pipeline.namespace(), LATE, range(900, 902), author=people["pipeline"])
    estate = read_estate(pod, people=people, role=record.role)
    allowed = {(asked.name, asked.part): asked.allowed for asked in estate.asked}
    wrote = {
        "events version": (estate.tables[EVENTS].version, inserted.version),
        "derived table version": (estate.tables[DAILY].version, run.version),
        "carol's read on the derived table": (allowed[(DAILY, "grantee")], True),
        "tables listed in the raw namespace": (estate.listed[RAW], sorted(["events", "late", "restored"])),
        "trash": (sorted(str(entry["uuid"]) for entry in estate.trash), sorted([record.scratch_uuid, record.doomed_uuid])),
    }
    require([f"after: the {what} reads {got!r}, not {wanted!r}" for what, (got, wanted) in wrote.items() if got != wanted])
    ids = announced(pod, EVENTS, inserted.version)
    require([] if len(ids) == 1 else [f"after: the commit feed announces {EVENTS} v{inserted.version} {len(ids)} times, not once: {ids}"])
    return After(
        events_version=inserted.version,
        events_announced=ids[0],
        daily_version=run.version,
        late_uuid=late_uuid,
        estate=estate,
        lock=change_the_lock(pod, people=people),
    )


def late_is_unknown(pod: Pod) -> list[str]:
    """Nothing when the restored catalog does not know the table created after the backup, else a line saying it does."""
    try:
        described = pod.pipeline.namespace().describe_table(lance_namespace.DescribeTableRequest(id=id_of(LATE)))
    except lance_namespace.TableNotFoundError:
        return []
    return [f"after the restore, {LATE}, created after the backup, is described: {described.location}"]


def verify(dex: str, catalog: str, *, record: Seeded, locked: Lock, written: After, declaration: Path) -> list[str]:
    """Check that the restored estate reads as the seed recorded it, then that it takes writes again.

    Returns:
        What was read, one line each, for the report.
    """
    pod = Pod(catalog, signed_in(dex))
    people = record.people
    estate = read_estate(pod, people=people, role=record.role)
    require(
        [
            *differences(record.estate, estate, "after the restore"),
            *late_is_unknown(pod),
            *lock_differences(pod, wanted=locked, moment="at the backup"),
        ]
    )

    declared = Declaration.model_validate_json(declaration.read_text(encoding="utf-8")).tuples(root=ESTATE_ROOT, estate_warehouse=ESTATE_WAREHOUSE)
    held = {obj: tuples_on(pod.admin, obj) for obj in sorted({tup.object for tup in declared})}
    require(
        [
            f"the estate declaration's tuple is not held after the restore: {tup.user} {tup.relation} {tup.object}"
            for tup in declared
            if (tup.user, tup.relation) not in held[tup.object]
        ]
    )

    events_uuid = record.estate.tables[EVENTS].uuid
    inserted = write_through(pod, label="restored", first=700, people=people, granted=DAILY)
    require(read_the_write(pod, inserted, label="the restored catalog", people=people))
    # This insert takes the version number of the one the restore discarded, and the feed holds both. A follower acts on
    # each id once, so the two need different ids.
    ids = announced(pod, EVENTS, inserted.version)
    require(
        [
            *(
                [f"the restored catalog's insert is v{inserted.version}, not the discarded v{written.events_version}"]
                if inserted.version != written.events_version
                else []
            ),
            *(
                [f"the commit feed announces {EVENTS} v{inserted.version} as {ids}, not the discarded {written.events_announced} and one id more"]
                if len(ids) != 2 or ids[0] != written.events_announced or ids[1] == written.events_announced
                else []
            ),
        ]
    )
    run = commit_run(pod, label="restored", first=800, input_version=inserted.version, people=people)
    require(read_the_run(pod, run, label="the restored catalog", events_uuid=events_uuid))
    pod.admin.call("POST", f"/management/v1/table/{path(RESTORED)}/undrop", json={})
    undropped = table_state(pod.pipeline.namespace(), RESTORED)
    trash = pod.admin.call("GET", f"/management/v1/warehouses/{PROJECT}/trash")["objects"]
    require(
        [
            *([f"the undropped {RESTORED} answers uuid {undropped.uuid}, not {record.restored_uuid}"] if undropped.uuid != record.restored_uuid else []),
            *([f"the undropped {RESTORED} reads rows {undropped.ids}, not {record.restored_ids}"] if undropped.ids != record.restored_ids else []),
            *([f"the trash still lists {RESTORED} after its undrop: {trash}"] if any(entry["uuid"] == record.restored_uuid for entry in trash) else []),
        ]
    )
    return [
        f"the estate reads as backed up: {', '.join(f'{name} v{state.version} ({len(state.ids)} rows)' for name, state in estate.tables.items())}, "
        f"{len(estate.trash)} tables in the trash, {sum(len(holders) for holders in estate.grants.values())} holders",
        f"what was written after the backup is gone: {EVENTS} v{written.events_version}, {DAILY} v{written.daily_version}, carol's grant, "
        f"the undrop of {RESTORED}, the drop of {DOOMED}, {LATE} ({written.late_uuid})",
        f"the lock is as backed up, with its {len(locked.lock['places'])} places and everybody it names, and the project does not wait for it; the clearance "
        f"taken away after the backup lets its holder in again, the lock lifted from {LIFTED} holds again, and the one placed on {LATER} is gone",
        f"{len(declared)} declared estate tuples held",
        f"the restored estate takes writes: {EVENTS} v{inserted.version}, carol's grant on {DAILY}, {DAILY} v{run.version} naming its run and input, "
        f"{RESTORED} undropped with its uuid and {len(undropped.ids)} rows",
        f"the commit feed announces {EVENTS} v{inserted.version} twice under two ids: the discarded commit's {ids[0]}, the restored catalog's {ids[1]}",
    ]


def audits(before: str, after_restore: str) -> list[str]:
    """Fail when maintenance's audit after the restore reports anything its audit before the backup did not.

    Returns:
        A line on each of the two audits, for the report.
    """
    was, now = audit_report(before), audit_report(after_restore)
    require(
        [
            f"the audit after the restore reports {what} the audit before the backup did not: {sorted(set(new) - set(old))}"
            for what, old, new in (
                ("findings", findings_of(was), findings_of(now)),
                ("unavailable categories", was.unavailable, now.unavailable),
                ("incomplete sources", was.incomplete, now.incomplete),
            )
            if not set(new) <= set(old)
        ]
    )
    return [
        f"{which}: {report.event} total={report.total} findings={report.findings}"
        for which, report in {"before the backup": was, "after the restore": now}.items()
    ]


def main(argv: Sequence[str] | None = None) -> int:
    """Run one phase; 0 when it found no difference, else 1."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    phases = parser.add_subparsers(dest="phase", required=True)
    locking = phases.add_parser("lock")
    writing = phases.add_parser("after")
    reading_apart = phases.add_parser("apart")
    verifying = phases.add_parser("verify")
    for phase in (locking, writing, reading_apart, verifying):
        phase.add_argument("--dex", required=True)
        phase.add_argument("--catalog", required=True)
    for phase in (locking, writing, verifying):
        phase.add_argument("--record", type=Path, required=True)
    for phase in (locking, reading_apart, verifying):
        phase.add_argument("--lock", type=Path, required=True)
    for phase in (writing, reading_apart, verifying):
        phase.add_argument("--after", type=Path, required=True)
    reading_apart.add_argument("--newer", choices=("openfga", "catalog"), required=True)
    verifying.add_argument("--declaration", type=Path, required=True)
    auditing = phases.add_parser("audits")
    auditing.add_argument("--before", type=Path, required=True)
    auditing.add_argument("--after", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        match args.phase:
            case "lock":
                record, locked = lock(args.dex, args.catalog, record=Seeded.model_validate_json(args.record.read_text(encoding="utf-8")))
                args.record.write_text(record.model_dump_json(indent=2), encoding="utf-8")
                args.lock.write_text(locked.model_dump_json(indent=2), encoding="utf-8")
                said = [f"locked {SEALED}, {VAULT} and {LIFTED}: who made them is refused, two people are cleared, one of them with an end"]
            case "after":
                record = Seeded.model_validate_json(args.record.read_text(encoding="utf-8"))
                written = after(args.dex, args.catalog, record=record)
                args.after.write_text(written.model_dump_json(indent=2), encoding="utf-8")
                said = [
                    f"written after the backup: {EVENTS} v{written.events_version}, {DAILY} v{written.daily_version} naming its run, carol's grant on {DAILY}, "
                    f"{RESTORED} undropped, {DOOMED} dropped, {LATE} created ({written.late_uuid}), "
                    f"one clearance taken away and one given, the lock lifted from {LIFTED} and placed on {LATER}"
                ]
            case "apart":
                locked = Lock.model_validate_json(args.lock.read_text(encoding="utf-8"))
                written = After.model_validate_json(args.after.read_text(encoding="utf-8"))
                said = apart(args.dex, args.catalog, newer=args.newer, locked=locked, written=written)
            case "verify":
                record = Seeded.model_validate_json(args.record.read_text(encoding="utf-8"))
                locked = Lock.model_validate_json(args.lock.read_text(encoding="utf-8"))
                written = After.model_validate_json(args.after.read_text(encoding="utf-8"))
                said = verify(args.dex, args.catalog, record=record, locked=locked, written=written, declaration=args.declaration)
            case _:
                said = audits(args.before.read_text(encoding="utf-8"), args.after.read_text(encoding="utf-8"))
    except (DifferenceError, DoorError, ValueError) as failed:
        print(f"FAILED {args.phase}:\n{failed}", file=sys.stderr)
        return 1
    print("\n".join(f"{args.phase}: {line}" for line in said))
    return 0


if __name__ == "__main__":
    sys.exit(main())
