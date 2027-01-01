"""A level is asked once for each rung, so a refusal's cost follows a table's depth and does not multiply with it."""

import asyncio
import json
import pathlib
import time
from collections.abc import Callable
from typing import Any

from lakehouse.governed import fga_provision, fga_reads
from lakehouse.governed.asker import Asker
from lakehouse.governed.fga_ids import user_object


#: A relation that subtracts a lock (`can_read_data`) is asked by its rung. The reads OpenFGA takes to find no lock differ
#: from one question to the next, so they are left out here.
_RELATIONS = ("can_get_metadata", "reader_effective", "writer_effective", "can_drop", "maintainer_effective", "can_create_tag", "can_classify")
_TABLES = ("table:1", "table:2", "table:3")


def _logged(log_dir: pathlib.Path, *, enough: Callable[[list[dict[str, Any]]], bool]) -> list[dict[str, Any]]:
    """The questions OpenFGA has logged with their datastore reads, once they are `enough`."""
    deadline = time.monotonic() + 30
    while True:
        # The last line may be half written.
        lines = "".join(log.read_text() for log in log_dir.glob("openfga-*.log")).split("\n")[:-1]
        entries = [json.loads(line) for line in lines if '"datastore_query_count"' in line]
        if enough(entries):
            return entries
        assert time.monotonic() < deadline, f"OpenFGA logged {len(entries)} questions within 30 s, and not all that were asked"
        time.sleep(0.01)


def _reads_by_question(log_dir: pathlib.Path, *, questions: int) -> dict[tuple[str, str], int]:
    """The datastore reads of each `(relation, object)` checked, once OpenFGA has logged `questions` of them."""

    def grouped(entries: list[dict[str, Any]]) -> dict[tuple[str, str], int]:
        checks = [(entry["raw_request"]["tuple_key"], entry["datastore_query_count"]) for entry in entries if "tuple_key" in entry["raw_request"]]
        return {(key["relation"], key["object"]): count for key, count in checks}

    return grouped(_logged(log_dir, enough=lambda entries: len(grouped(entries)) == questions))


def test_each_level_a_table_lies_deeper_adds_the_same_reads_to_a_refusal(openfga_logging_requests: Any, tmp_path: pathlib.Path) -> None:
    store = openfga_logging_requests
    store.write(
        ("project:p", "project", "warehouse:w"),
        ("warehouse:w", "parent", "namespace:1"),
        ("namespace:1", "parent", "namespace:2"),
        ("namespace:2", "parent", "namespace:3"),
        *[(f"namespace:{table.removeprefix('table:')}", "parent", table) for table in _TABLES],
    )

    async def ask() -> list[bool]:
        async with fga_provision.make_client(store.url, store.store_id, store.model_id, token_file=None) as client:
            return [
                await fga_reads.check(client, user=Asker(subject="dex~stranger"), relation=relation, obj=table) for relation in _RELATIONS for table in _TABLES
            ]

    # An allowed check stops at the first grant it finds; a refused one looks everywhere, so its count is the same each time.
    assert not any(asyncio.run(ask()))
    reads = _reads_by_question(tmp_path, questions=len(_RELATIONS) * len(_TABLES))
    costs = {relation: [reads[relation, table] for table in _TABLES] for relation in _RELATIONS}

    uneven = {relation: cost for relation, cost in costs.items() if not 0 < cost[1] - cost[0] == cost[2] - cost[1]}
    assert uneven == {}, "reads to refuse under one, two and three namespaces"


#: How many tables the one namespace of each project holds.
_SIZES = {"small": 2, "large": 40}


def _reads_by_subject(log_dir: pathlib.Path, *, last: str) -> dict[str, int]:
    """The datastore reads each subject's questions took together, once OpenFGA has logged one of `last`'s."""

    def grouped(entries: list[dict[str, Any]]) -> dict[str, int]:
        reads: dict[str, int] = {}
        for entry in entries:
            request = entry["raw_request"]
            asked = request["checks"][0]["tuple_key"] if "checks" in request else request.get("tuple_key", request)
            reads[asked["user"]] = reads.get(asked["user"], 0) + int(entry["datastore_query_count"])
        return reads

    return grouped(_logged(log_dir, enough=lambda entries: last in grouped(entries)))


def test_whether_a_container_is_seen_takes_the_same_reads_however_much_it_holds(openfga_logging_requests: Any, tmp_path: pathlib.Path) -> None:
    store = openfga_logging_requests
    for size, tables in _SIZES.items():
        project, warehouse, namespace = (f"{kind}:{size}" for kind in ("project", "warehouse", "namespace"))
        store.write((warehouse, "child", project), (project, "project", warehouse), (namespace, "child", warehouse), (warehouse, "parent", namespace))
        store.write(*[t for n in range(tables) for t in ((f"table:{size}{n}", "child", namespace), (namespace, "parent", f"table:{size}{n}"))])
        store.write(*[(user_object(f"dex~reader-{size}-{how}"), "reader", f"table:{size}0") for how in ("alone", "together")])

    async def ask() -> dict[str, list[bool]]:
        answers: dict[str, list[bool]] = {}
        async with fga_provision.make_client(store.url, store.store_id, store.model_id, token_file=None) as client:
            for size in _SIZES:
                containers = [f"{kind}:{size}" for kind in ("project", "warehouse", "namespace")]
                for who in ("reader", "stranger"):
                    alone, together = f"dex~{who}-{size}-alone", f"dex~{who}-{size}-together"
                    answers[alone] = [await fga_reads.check(client, user=Asker(subject=alone), relation="can_get_metadata", obj=obj) for obj in containers]
                    batch = await fga_reads.batch_check(client, user=Asker(subject=together), relation="can_get_metadata", objects=containers)
                    answers[together] = list(batch.values())
            await fga_reads.check(client, user=Asker(subject="dex~last"), relation="can_read_data", obj="table:small0")
        return answers

    answers = asyncio.run(ask())
    reads = _reads_by_subject(tmp_path, last=user_object("dex~last"))

    assert answers == {f"dex~{who}-{size}-{how}": [who == "reader"] * 3 for size in _SIZES for who in ("reader", "stranger") for how in ("alone", "together")}
    costs = {
        size: {(who, how): reads[user_object(f"dex~{who}-{size}-{how}")] for who in ("reader", "stranger") for how in ("alone", "together")} for size in _SIZES
    }
    assert costs["large"] == costs["small"], "reads to answer about a project, its warehouse and its namespace"


def test_listing_the_tables_a_person_reads_takes_fewer_reads_than_there_are_tables(openfga_logging_requests: Any, tmp_path: pathlib.Path) -> None:
    store = openfga_logging_requests
    tables = 300
    store.write(("project:p", "project", "warehouse:w"), ("warehouse:w", "parent", "namespace:n"), (user_object("dex~reader"), "reader", "warehouse:w"))
    store.write(*[("namespace:n", "parent", f"table:{n}") for n in range(tables)])

    async def ask() -> list[str]:
        async with fga_provision.make_client(store.url, store.store_id, store.model_id, token_file=None) as client:
            return (await fga_reads.list_objects(client, user=Asker(subject="dex~reader"), relation="can_read_data", object_type="table")).objects

    listed = asyncio.run(ask())
    reads = _reads_by_subject(tmp_path, last=user_object("dex~reader"))

    assert len(listed) == tables
    # OpenFGA judges each table by itself where a relation followed `from parent` is missing on one type a parent can be.
    assert reads[user_object("dex~reader")] < tables
