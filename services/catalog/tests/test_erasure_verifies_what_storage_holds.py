"""An erasure's verification reports what storage holds.

A version stays listed after the store loses a file it names. A Lance session that read the version before still answers
the subject's row from its cache, so the verification opens a fresh one, and judges a version it cannot read whole
fragment by fragment.
"""

import functools
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import ModuleType
from typing import Any, Literal, cast

import lance
import lance_namespace
import pyarrow as pa
import pytest
from erasure_rig import PREDICATE, SUBJECT, Erase, erasure_doors, rows
from fastapi.testclient import TestClient
from lance.file import LanceFileReader
from lance_namespace import CreateNamespaceRequest, LanceNamespace, ServiceUnavailableError
from tables_by_name import open_by_name

from catalog.core import scan_bounds
from catalog.core.config import Settings
from catalog.core.identifiers import with_minted_uuid
from catalog.services import erasure_columns, erasure_outside, erasure_probe
from catalog.services.erasure import ref_heads, verify
from catalog.services.erasure_report import ErasureReport
from catalog.services.tables.creation import create_table
from catalog.services.tables.writes import read_arrow_body
from lakehouse.arrow_ipc import encode_arrow_stream
from lakehouse.database import Database
from lakehouse.records.control_root import ControlRoot
from lakehouse.storage.options import StorageOptions
from tests.catalog_settings import catalog_settings
from tests.door_tables import BODY_LIMIT, judged


_TABLE_ID = ["db", "subjects"]


def _alone(uri: str) -> None:
    """The subject alone in a fragment at main v2, which `work`, cut from it, keeps listed.

    The tag makes the erasure read main v2 through its own session before it drops the tag.
    """
    lance.write_dataset(rows("bob"), uri)
    lance.write_dataset(rows(SUBJECT), uri, mode="append")
    lance.dataset(uri).tags.create("snap", 2)
    lance.dataset(uri).create_branch("work", 2)


def _beside_a_large_base(uri: str) -> None:
    """The subject beside carol in a small fragment, after a base fragment too large for a compaction to rewrite."""
    lance.write_dataset(pa.table({"pii": pa.array([f"bob-{i}" for i in range(1_100_000)])}), uri)
    lance.write_dataset(rows(SUBJECT, "carol"), uri, mode="append")
    lance.dataset(uri).create_branch("work", 2)
    lance.write_dataset(rows("eve"), lance.dataset(uri).checkout_version(("work", None)), mode="append")


def _verify(
    uri: str,
    *,
    retention: timedelta = timedelta(0),
    reopen: Callable[[], Any] | None = None,
    dataset: Any = None,
    trusted: dict[str, int] | None = None,  # noqa: ANN401 — a lance.LanceDataset
    predicate: str = PREDICATE,
) -> ErasureReport:
    """The verification of an obligation recorded at the heads of `trusted`, by default the table's heads now."""
    return verify(
        dataset if dataset is not None else lance.dataset(uri),
        storage_options=StorageOptions(),
        reopen=reopen or (lambda: lance.dataset(uri)),
        table="t",
        predicate=predicate,
        retention=retention,
        trusted=trusted if trusted is not None else ref_heads(lance.dataset(uri)),
        history=None,
        derived=list,
    )


@pytest.fixture
def erase(erasure_job: Any) -> Erase:  # noqa: ANN401 — conftest.ErasureJob
    """Run the job on every ref, then the verification on main opened through `session`, a fresh one by default.

    With `lose`, storage loses the subject's files that no ref's head names in between.
    """

    def _erase(
        uri: str,
        *,
        retention: timedelta = timedelta(0),
        reopen: Callable[[], Any] | None = None,
        session: lance.Session | None = None,
        lose: bool = False,
        predicate: str = PREDICATE,
    ) -> ErasureReport:
        recorded = ref_heads(lance.dataset(uri))
        erasure_job(uri, predicate).run()
        if lose:
            _lose_the_subjects_files(uri)
        dataset = lance.dataset(uri, session=session) if session is not None else None
        return _verify(uri, retention=retention, reopen=reopen, dataset=dataset, trusted=recorded, predicate=predicate)

    return _erase


def _lose_the_subjects_files(uri: str) -> None:
    """Remove every data file under the table's root that holds the subject."""
    lost = _holding(uri)
    assert lost, "the subject must be on storage for its loss to be staged"
    for path in lost:
        (Path(uri) / path).unlink()


def _holding(uri: str) -> list[str]:
    return [str(p.relative_to(uri)) for p in Path(uri).rglob("*.lance") if SUBJECT.encode() in p.read_bytes()]


def _dangles(uri: str) -> bool:
    try:
        lance.dataset(uri).checkout_version((None, 2)).count_rows(filter=PREDICATE)
    except OSError:
        return True
    return False


@pytest.mark.parametrize("build", [_alone, _beside_a_large_base], ids=["alone", "large-base"])
def test_a_version_whose_subject_file_is_gone_is_not_a_residual(tmp_path: Path, build: Callable[[str], None], erase: Erase) -> None:
    uri = str(tmp_path / "subjects")
    build(uri)
    shared = lance.Session(metadata_cache_size_bytes=64 << 20, index_cache_size_bytes=64 << 20)
    assert _holding(uri), "the byte oracle must find the subject before the erasure, or finding nothing after it says nothing"
    assert lance.dataset(uri, session=shared).checkout_version((None, 2)).count_rows(filter=PREDICATE) == 1

    report = erase(uri, session=shared, lose=True)

    assert _holding(uri) == [] and _dangles(uri), "main v2 must be listed with the subject's file gone for this to be the right test"
    assert report.residual_versions == [], [(s.surface, s.outcome, s.detail) for s in report.surfaces]
    assert [(s.surface, s.outcome) for s in report.surfaces if s.outcome == "dangling"] == [("dangling:main@2", "dangling")]
    assert report.pinned_by == []
    assert report.complete is True


def _written(uri: str, **columns: list[Any]) -> None:
    _stored(uri, columns)


def _stored(uri: str, columns: Mapping[str, list[Any]], *, version: Literal["2.0", "2.2"] = "2.2", packed: bool = False) -> None:
    """A table whose `id` column keeps its data file named, whatever becomes of the others."""
    rows_written = len(next(iter(columns.values())))
    table = pa.table({"id": pa.array(range(rows_written), pa.int64()), **{name: pa.array(values) for name, values in columns.items()}})
    if packed:
        table = table.cast(pa.schema([field.with_metadata({"lance-encoding:packed": "true"}) for field in table.schema]))
    lance.write_dataset(table, uri, data_storage_version=version, enable_stable_row_ids=True)


def _alter(uri: str, **change: object) -> None:
    lance.dataset(uri).alter_columns(cast("Any", change))


def _replaced(uri: str, column: str, by: str, data_type: pa.DataType) -> None:
    """Drop a column, and add an empty one."""
    lance.dataset(uri).drop_columns([column])
    lance.dataset(uri).add_columns(pa.schema([(by, data_type)]))


def _dropped_and_added_again(uri: str) -> None:
    _written(uri, pii=["bob", SUBJECT, "eve"])
    lance.dataset(uri).drop_columns(["pii"])
    lance.dataset(uri).add_columns({"pii": "concat('person-', CAST(id AS STRING))"})


def _a_text_that_became_a_struct(uri: str) -> None:
    _written(uri, pii=["bob", SUBJECT, "eve"])
    _replaced(uri, "pii", by="pii", data_type=pa.struct([("name", pa.string())]))


def _moved_deeper_into_its_struct(uri: str) -> None:
    _written(uri, pii=[{"name": "bob"}, {"name": SUBJECT}, {"name": "eve"}])
    _replaced(uri, "pii", by="pii", data_type=pa.struct([("who", pa.struct([("name", pa.string())]))]))


def _moved_out_of_its_struct(uri: str) -> None:
    _written(uri, who=[{"name": "bob"}, {"name": SUBJECT}, {"name": "eve"}])
    _replaced(uri, "who", by="pii", data_type=pa.string())


def _dropped_from_an_extension_type(uri: str) -> None:
    kind = pa.struct([("pii", pa.string())])
    who = pa.array([{"pii": "bob"}, {"pii": SUBJECT}, {"pii": "eve"}], kind)
    table = pa.table({"id": pa.array(range(3), pa.int64()), "who": pa.ExtensionArray.from_storage(pa.opaque(kind, "who", "acme"), who)})
    lance.write_dataset(table, uri, data_storage_version="2.2", enable_stable_row_ids=True)
    _replaced(uri, "who", by="pii", data_type=pa.string())


def _a_list_that_became_a_text(uri: str) -> None:
    _written(uri, pii=[["bob"], [SUBJECT], ["eve"]])
    _replaced(uri, "pii", by="pii", data_type=pa.string())


def _in_a_packed_struct(uri: str) -> None:
    kind = pa.struct([("age", pa.int64()), ("pii", pa.string())])
    _stored(uri, {"who": [{"age": 1, "pii": "bob"}, {"age": 2, "pii": SUBJECT}, {"age": 3, "pii": "eve"}]}, packed=True)
    lance.dataset(uri).drop_columns(["who"])
    lance.dataset(uri).add_columns(pa.schema([pa.field("who", kind, metadata={"lance-encoding:packed": "true"})]))


def _beside_a_condition_on_a_column_in_no_file(uri: str) -> None:
    _written(uri, pii=["bob", SUBJECT, "eve"], country=["no", "se", "no"])
    lance.dataset(uri).delete("id = 1")
    _alter(uri, path="pii", data_type=pa.large_string())
    _replaced(uri, "country", by="country", data_type=pa.string())


def _renamed_beside_another_written_under_its_name(uri: str) -> None:
    """The head's column stands in the same file as well, under a third name."""
    _written(uri, contact=["c0", "c1", "c2"], pii=["p0", "p1", "p2"], person=["bob", SUBJECT, "eve"])
    lance.dataset(uri).delete("id = 1")
    lance.dataset(uri).drop_columns(["pii"])
    _alter(uri, path="person", name="pii")
    lance.dataset(uri).drop_columns(["pii"])
    _alter(uri, path="contact", name="pii")


def _written_again_after_its_name_went_to_another(uri: str) -> None:
    """The later file has the subject under a new name, with a smaller id than the column that has the old one."""
    _written(uri, note=["n", "n", "n"])
    lance.dataset(uri).add_columns(pa.schema([("pii", pa.string())]))
    _write_again(uri, pii=["bob", SUBJECT, "eve"])
    _alter(uri, path="pii", name="person")
    lance.dataset(uri).add_columns({"pii": "'p'"})
    _write_again(uri, person=["bob", SUBJECT, "eve"], note=["m", "m", "m"])
    lance.dataset(uri).delete("id = 1")
    lance.dataset(uri).drop_columns(["person"])


def _before_its_name_went_to_an_older_column(uri: str) -> None:
    """The later file has the older column, written under the name after the subject's had it."""
    _written(uri, contact=["c0", "c1", "c2"])
    lance.dataset(uri).add_columns(pa.schema([("person", pa.string()), ("note", pa.string())]))
    _write_again(uri, person=["bob", SUBJECT, "eve"], note=["n", "n", "n"])
    _alter(uri, path="person", name="pii")
    lance.dataset(uri).delete("id = 1")
    lance.dataset(uri).drop_columns(["pii"])
    _alter(uri, path="contact", name="pii")
    _write_again(uri, pii=["c0", "c1", "c2"])


def _write_again(uri: str, **columns: list[Any] | pa.Array) -> None:
    """Write these columns of the first rows to a new file of the same fragment."""
    dataset = lance.dataset(uri)
    ids = pa.array(range(len(next(iter(columns.values())))), pa.int64())
    updated, modified = dataset.get_fragments()[0].update_columns(pa.table({"id": ids, **columns}), "id")
    lance.LanceDataset.commit(uri, lance.LanceOperation.Update(updated_fragments=[updated], fields_modified=modified), read_version=dataset.version)


def _retyped_beside_a_condition_in_another_file(uri: str) -> None:
    _written(uri, pii=["bob", SUBJECT, "eve"])
    lance.dataset(uri).add_columns({"country": "'no'"})
    lance.dataset(uri).delete("id = 1")
    _alter(uri, path="pii", data_type=pa.large_string())


def _in_a_list_whose_field_was_added_again(uri: str) -> None:
    """The version reads the other field of the list from the old file, and nulls for the one that was added."""
    _written(uri, people=[[{"pii": SUBJECT, "age": 1}], [{"pii": "bob", "age": 2}]])
    lance.dataset(uri).drop_columns(["people.item.pii"])
    lance.dataset(uri).add_columns(pa.schema([pa.field("people", pa.list_(pa.struct([("pii", pa.string())])))]))


def _deleted_after_its_name_went_to_another(uri: str) -> None:
    """A query finds a name in any case, so the column answered to `pii`."""
    _written(uri, PII=["bob", SUBJECT, "eve"])
    _alter(uri, path="PII", name="person")
    lance.dataset(uri).add_columns({"pii": "'person'"})
    lance.dataset(uri).delete("id = 1")


@pytest.mark.parametrize(
    ("build", "predicate"),
    [
        (_deleted_after_its_name_went_to_another, PREDICATE),
        pytest.param(_dropped_and_added_again, f"PII = '{SUBJECT}'", id="_dropped_and_added_again, asked in another case"),
        (_a_text_that_became_a_struct, f"pii.name = '{SUBJECT}'"),
        (_moved_deeper_into_its_struct, f"pii.who.name = '{SUBJECT}'"),
        (_moved_out_of_its_struct, PREDICATE),
        (_dropped_from_an_extension_type, PREDICATE),
        (_a_list_that_became_a_text, PREDICATE),
        (_in_a_packed_struct, f"who.{PREDICATE}"),
        (_beside_a_condition_on_a_column_in_no_file, f"{PREDICATE} AND country IS NULL"),
        (_renamed_beside_another_written_under_its_name, PREDICATE),
        (_written_again_after_its_name_went_to_another, PREDICATE),
        (_before_its_name_went_to_an_older_column, PREDICATE),
        (_retyped_beside_a_condition_in_another_file, f"{PREDICATE} AND country = 'no'"),
        (_in_a_list_whose_field_was_added_again, f"array_any_match(people, p -> p['pii'] = '{SUBJECT}')"),
    ],
)
def test_the_subject_in_a_column_a_head_no_longer_reads_keeps_the_erasure_open(tmp_path: Path, build: Callable[[str], None], predicate: str) -> None:
    """The replaced column stays in the data file that the heads still read `id` from."""
    uri = str(tmp_path / "subjects")
    build(uri)
    lance.dataset(uri).create_branch("work", lance.dataset(uri).version)

    report = _verify(uri, predicate=predicate)

    owed = {s.surface: s.detail for s in report.surfaces if s.outcome == "failed"}
    assert _holding(uri), "the byte oracle must find the subject, or an open erasure says nothing"
    assert (report.complete, report.settled) == (False, False)
    assert ["no longer reads" in owed.get(surface, "") for surface in ("compact:main", "compact:work")] == [True, True], owed

    for ref in (None, "work"):
        lance.dataset(uri).checkout_version((ref, None)).update({"id": "id"})
        lance.dataset(uri).checkout_version((ref, None)).optimize.compact_files(materialize_deletions_threshold=0.0)
    rewritten = _verify(uri, predicate=predicate)

    assert (rewritten.complete, _holding(uri)) == (True, []), [(s.surface, s.outcome, s.detail) for s in rewritten.surfaces]


def test_the_job_is_told_which_fragments_to_write_anew(tmp_path: Path) -> None:
    """The files of both fragments were written alike, and one holds the subject."""
    uri = str(tmp_path / "subjects")
    _written(uri, pii=["bob", "eve"])
    lance.write_dataset(pa.table({"id": [2, 3], "pii": [SUBJECT, "zed"]}), uri, mode="append")
    lance.dataset(uri).delete("id = 2")
    _alter(uri, path="pii", data_type=pa.large_string())
    lance.dataset(uri).add_columns({"kept": "'k'", "note": "'n'"})
    lance.dataset(uri).drop_columns(["note"])

    report = _verify(uri)

    said = {s.surface: s.detail for s in report.surfaces}
    assert report.unasked_columns == ["note"]
    assert "every row of fragments [1]," in said["compact:main"]
    where = "in deleted rows or in a column that was retyped, renamed or dropped, or cannot be proved free of it"
    assert f"'main@{lance.dataset(uri).version}'] still hold the subject's data {where}" in said["verify"]


def test_a_row_is_found_by_the_field_of_a_packed_struct_that_is_not_its_first(tmp_path: Path) -> None:
    uri = str(tmp_path / "subjects")
    _stored(uri, {"who": [{"city": "x", "pii": "bob", "last": "y"}, {"city": "x", "pii": SUBJECT, "last": "y"}]}, packed=True)

    report = _verify(uri, predicate=f"who.{PREDICATE}")

    assert "still answer" in next(s.detail for s in report.surfaces if s.surface == "main"), report


def _beside_a_dropped_column_with_the_same_word(uri: str) -> None:
    """The head has a `note` as well, which only its id tells from the old one, and no longer names the old file."""
    _written(uri, pii=["bob", "eve"], note=[SUBJECT, "n"])
    _tagged(uri)
    lance.dataset(uri).drop_columns(["note"])
    lance.dataset(uri).add_columns(pa.schema([("note", pa.string())]))
    lance.dataset(uri).update({"id": "id"})


def _beside_a_column_added_later_and_dropped(uri: str) -> None:
    """The head still has the other column that was added, under a new name, and `city`, which is in no file.

    `pii` was updated in place, which blanks its id in the first file. A text is asked there all the same.
    """
    _written(uri, pii=["bob", "eve"])
    _write_again(uri, pii=["bob", "eve"])
    lance.dataset(uri).add_columns({"a": "'x'", "b": f"'{SUBJECT}'"})
    lance.dataset(uri).add_columns(pa.schema([("city", pa.string())]))
    lance.dataset(uri).drop_columns(["b"])
    _tagged(uri)
    _alter(uri, path="a", name="c")


def _added_after_a_struct_of_many_fields_that_was_dropped(uri: str) -> None:
    """At file version 2.0 each struct has a part of its own in the file."""
    _stored(uri, {"spot": [{f"x{i}": i for i in range(200)}] * 2}, version="2.0")
    lance.dataset(uri).add_columns({"pii": "'bob'"})
    lance.dataset(uri).drop_columns(["spot"])
    _tagged(uri)


def _added_after_the_tag(uri: str) -> None:
    """Lance cannot compare a list of numbers with a text, and a list of texts with neither. The head still has `place`."""
    _written(uri, place=[SUBJECT, "p"], note=["n", "n"], embedding=[[1.0, 2.0], [3.0, 4.0]], groups=[["x"], ["y"]])
    _tagged(uri)
    lance.dataset(uri).add_columns({"pii": "'bob'"})
    lance.dataset(uri).drop_columns(["note", "embedding"])


def _after_a_deleted_row_and_a_dropped_column(uri: str) -> None:
    _written(uri, pii=["bob", "eve"], note=["n", "n"])
    lance.dataset(uri).delete("id = 1")
    lance.dataset(uri).drop_columns(["note"])
    _tagged(uri)


def _before_its_list_gained_a_field_and_another_had_one_renamed(uri: str) -> None:
    """The file calls the field of the first list `nick`, and both versions call it `name`."""
    _written(uri, people=[[{"nick": "bob"}], [{"nick": "eve"}]], spots=[[{"lat": 1.0}], [{"lat": 2.0}]])
    _alter(uri, path="people.item.nick", name="name")
    _tagged_before_its_list_gained_a_field(uri)
    _alter(uri, path="spots.item.lat", name="latitude")


def _tagged_before_its_list_gained_a_field(uri: str) -> None:
    _tagged(uri)
    lance.dataset(uri).add_columns(pa.schema([pa.field("people", pa.list_(pa.struct([("age", pa.int64())])))]))


def _before_an_overwrite_that_put_a_column_in_front_of_it(uri: str) -> None:
    """Lance numbers the columns anew, so `name` has the id that the list's own `item` has now. The list gained `age`."""
    _written(uri, people=[[{"name": "bob"}], [{"name": "eve"}]])
    _tagged(uri)
    people = [[{"name": "bob", "age": 1}], [{"name": "eve", "age": 2}]]
    lance.write_dataset(pa.table({"id": [0, 1], "note": ["n", "n"], "people": people}), uri, mode="overwrite")


def _before_an_overwrite_that_also_rounded_another_column(uri: str) -> None:
    """The version's scan settles nothing then, so the list is asked by the names in its file."""
    people = [[{"name": "bob"}], [{"name": "eve"}]]
    _written(uri, lat=[1.0, 2.0], people=people)
    _tagged(uri)
    lat = pa.array([1.0, 2.0], pa.float32())
    lance.write_dataset(pa.table({"id": [0, 1], "lat": lat, "note": ["n", "n"], "people": people}), uri, mode="overwrite")


def _beside_a_blob_before_a_retype(uri: str) -> None:
    """The footer gives a blob another type than the schema of the table does."""
    _tagged_with_a_blob(uri)
    _alter(uri, path="pii", data_type=pa.large_string())


def _beside_a_blob_before_a_column_was_added(uri: str) -> None:
    """Lance refuses the predicate in the tag's version, where a scan would look for payloads outside the table."""
    _tagged_with_a_blob(uri)
    lance.dataset(uri).add_columns(pa.schema([("city", pa.string())]))


def _tagged_with_a_blob(uri: str) -> None:
    table = pa.table({"id": [0, 1], "pii": ["bob", "eve"], "scan": lance.blob_array([b"x", b"y"])})
    lance.write_dataset(table, uri, data_storage_version="2.2", enable_stable_row_ids=True)
    _tagged(uri)


def _after_its_list_gained_a_field_that_is_in_no_file(uri: str) -> None:
    _written(uri, people=[[{"age": 1}], [{"age": 2}]])
    lance.dataset(uri).add_columns(pa.schema([pa.field("people", pa.list_(pa.struct([("pii", pa.string())])))]))
    lance.dataset(uri).delete("id = 1")
    _tagged(uri)


def _added_after_columns_that_cannot_have_been_it(uri: str) -> None:
    """All but `spots`, whose id shows that it has another type, were updated in place, each to a file of its own.

    No change of type makes a list of texts of numbers, or a list or a struct of a map.
    """
    updated = {
        "vector": pa.array([[1.0, 2.0], [3.0, 4.0]], pa.list_(pa.float32(), 2)),
        "numbers": pa.array([[1], [2]]),
        "by_word": pa.array([[("k", {"name": SUBJECT})], []], pa.map_(pa.string(), pa.struct([("name", pa.string())]))),
        "scan": lance.blob_array([b"x", b"y"]),
    }
    table = pa.table({"id": pa.array([0, 1], pa.int64()), "spots": [[{"lat": 1.0}], [{"lat": 2.0}]], **updated})
    lance.write_dataset(table, uri, data_storage_version="2.2", enable_stable_row_ids=True)
    for name, values in updated.items():
        _write_again(uri, **{name: values})
    lance.dataset(uri).drop_columns(["spots", *updated])
    person = pa.struct([("name", pa.string())])
    text = pa.string()
    lance.dataset(uri).add_columns(pa.schema([("people", pa.list_(person)), ("person", person), ("tags", pa.list_(text)), ("words", pa.map_(text, text))]))
    _tagged(uri)


def _before_its_price_gained_digits(uri: str) -> None:
    _stored(uri, {"pii": ["bob", "eve"], "price": [Decimal("1.00"), Decimal("5.40")]})
    _replaced(uri, "price", by="price", data_type=pa.decimal128(12, 3))
    _tagged(uri)


def _tagged(uri: str) -> None:
    lance.dataset(uri).tags.create("training", lance.dataset(uri).version)


@pytest.mark.parametrize(
    ("build", "predicate", "unasked", "absent"),
    [
        (_before_its_list_gained_a_field_and_another_had_one_renamed, f"array_any_match(people, p -> p['name'] = '{SUBJECT}')", ["spots"], []),
        (_before_an_overwrite_that_put_a_column_in_front_of_it, f"array_any_match(people, p -> p['name'] = '{SUBJECT}')", [], []),
        (_before_an_overwrite_that_also_rounded_another_column, f"array_any_match(people, p -> p['name'] = '{SUBJECT}') AND lat > 0", ["lat", "people"], []),
        (_beside_a_blob_before_a_retype, f"{PREDICATE} AND scan IS NULL", ["pii"], []),
        (_beside_a_blob_before_a_column_was_added, f"{PREDICATE} AND city IS NULL", [], ["city"]),
        (_after_its_list_gained_a_field_that_is_in_no_file, f"array_any_match(people, p -> p['pii'] = '{SUBJECT}')", [], []),
        (_beside_a_dropped_column_with_the_same_word, PREDICATE, ["note"], []),
        (_beside_a_column_added_later_and_dropped, f"{PREDICATE} AND city IS NULL", ["a", "b"], []),
        (_added_after_a_struct_of_many_fields_that_was_dropped, PREDICATE, [], []),
        (_added_after_the_tag, f"{PREDICATE} OR groups IS NULL", ["embedding", "note"], ["pii"]),
        (
            _added_after_columns_that_cannot_have_been_it,
            f"array_any_match(people, p -> p['name'] = '{SUBJECT}') OR person = named_struct('name', '{SUBJECT}')"
            f" OR array_has(tags, '{SUBJECT}') OR array_has(map_values(words), '{SUBJECT}')",
            ["by_word", "numbers", "scan", "spots", "vector"],
            [],
        ),
        (_after_a_deleted_row_and_a_dropped_column, "false", [], []),
        (_before_its_price_gained_digits, f"{PREDICATE} OR price = 8.55", ["price"], []),
    ],
)
def test_a_replaced_column_without_the_subject_releases_no_tag(
    tmp_path: Path, build: Callable[[str], None], predicate: str, unasked: list[str], absent: list[str], erase: Erase
) -> None:
    """The files of the tag's version hold the subject at most in a column that was another one all along, which the report names."""
    uri = str(tmp_path / "subjects")
    build(uri)
    late = pa.Table.from_pylist([{"id": 7, "pii": SUBJECT, "c": "x"}], schema=lance.dataset(uri).schema)
    lance.write_dataset(late, uri, mode="append")

    report = erase(uri, predicate=predicate)

    assert (report.complete, report.pinned_by, list(lance.dataset(uri).tags.list())) == (True, [], ["training"])
    assert (report.unasked_columns, report.absent_columns) == (unasked, absent)


def _dropped_before_main_gave_it_another_type(uri: str) -> None:
    """The branch asks the old file for a text, and main, which is asked first, for a number that no text here is."""
    _written(uri, pii=["bob", SUBJECT, "eve"])
    lance.dataset(uri).drop_columns(["pii"])
    lance.dataset(uri).create_branch("work", 2)
    lance.dataset(uri).tags.create("training", ("work", 2))
    lance.dataset(uri).checkout_version(("work", None)).add_columns({"pii": "'bob'"})
    lance.dataset(uri).add_columns({"pii": "7"})
    for ref in (None, "work"):
        lance.dataset(uri).checkout_version((ref, None)).update({"id": "id"})


def _before_a_restore_gave_the_ids_again(uri: str) -> None:
    """The ids of `contact` and `person` are the head's of a column of another name, and of one of another type.

    `last` has its id, name and type in both versions, beneath the one and above the other.
    """
    _written(uri, code=["c"])
    for tag, columns in {"renamed": {"contact": SUBJECT, "last": "x"}, "retyped": {"other": "x", "last": "x", "person": SUBJECT}}.items():
        for name, value in columns.items():
            lance.dataset(uri).add_columns({name: f"'{value}'"})
        lance.dataset(uri).tags.create(tag, lance.dataset(uri).version)
        lance.dataset(uri).checkout_version(1).restore()
    for name, value in {"note": "'n'", "last": "'x'", "person": "7", "pii": "'bob'"}.items():
        lance.dataset(uri).add_columns({name: value})


def _before_one_column_was_added_and_the_other_renamed(uri: str) -> None:
    """The id of `contact` shows that it was the head's `pii`, so only `consent` is absent."""
    _written(uri, contact=["bob", SUBJECT, "eve"])
    _tagged(uri)
    lance.dataset(uri).add_columns({"consent": "id <> 1"})
    _alter(uri, path="contact", name="pii")


def _before_a_retype_rounded_it(uri: str) -> None:
    _written(uri, pii=["bob", SUBJECT, "eve"], lat=[1.0, 59.329326631, 3.0])
    _tagged(uri)
    _alter(uri, path="lat", data_type=pa.float32())


_PRICES = pa.array([Decimal("1.00"), Decimal("8.55")], pa.decimal128(10, 2))
_NOON = datetime(2024, 1, 1, 12)  # noqa: DTZ001 - a column without a zone


def _after_it_was_added_again_with_another_type(uri: str, *, old: pa.Array, new: pa.DataType) -> None:
    lance.write_dataset(pa.table({"id": [0, 1], "price": old}), uri, data_storage_version="2.2", enable_stable_row_ids=True)
    _replaced(uri, "price", by="price", data_type=new)
    _tagged(uri)
    lance.dataset(uri).update({"id": "id"})


def _before_a_retype_rounded_it_in_a_list(uri: str) -> None:
    _written(uri, spots=[[{"lat": 1.0}], [{"lat": 59.329326631}], [{"lat": 3.0}]])
    _tagged(uri)
    _alter(uri, path="spots.item.lat", data_type=pa.float32())


def _before_its_struct_lost_a_field_and_gained_another(uri: str) -> None:
    """With as many fields as the head's, the struct can be compared with the predicate's, and differs."""
    _written(uri, who=[{"name": "bob", "nick": "b"}, {"name": SUBJECT, "nick": "a"}])
    _tagged(uri)
    lance.dataset(uri).drop_columns(["who.nick"])
    lance.dataset(uri).add_columns(pa.schema([pa.field("who", pa.struct([("city", pa.string())]))]))


#: The subject is the `name` of one person and nobody's `alias`.
_PEOPLE = [[{"alias": "b", "name": "bob"}], [{"alias": "a", "name": SUBJECT}]]
_ALIAS_IS_THE_SUBJECT = f"array_any_match(people, p -> p['alias'] = '{SUBJECT}')"


def _exchange_names(uri: str, column: str = "people") -> None:
    for old, new in (("name", "was_name"), ("alias", "name"), ("was_name", "alias")):
        _alter(uri, path=f"{column}.item.{old}", name=new)


def _add_texts_to_people(uri: str, *names: str) -> None:
    lance.dataset(uri).add_columns(pa.schema([pa.field("people", pa.list_(pa.struct([(name, pa.string()) for name in names])))]))


def _name_became_alias(uri: str) -> None:
    """The list keeps its type, and its `alias` is the field that was `name`."""
    lance.dataset(uri).drop_columns(["people.item.alias"])
    _alter(uri, path="people.item.name", name="alias")
    _add_texts_to_people(uri, "name")


def _before_two_fields_of_its_list_exchanged_their_names(uri: str) -> None:
    _written(uri, people=_PEOPLE)
    _tagged(uri)
    _exchange_names(uri)


def _written_as_packed_structs(uri: str) -> None:
    """The manifest names the struct's own id and none beneath it."""
    person = pa.field("item", pa.struct([("alias", pa.string()), ("name", pa.string())]), metadata={"lance-encoding:packed": "true"})
    table = pa.table({"id": [0, 1], "people": pa.array(_PEOPLE, pa.list_(person)), "lat": [1.0, 59.329326631]})
    lance.write_dataset(table, uri, data_storage_version="2.2", enable_stable_row_ids=True)


def _before_two_fields_of_a_packed_struct_exchanged_their_names(uri: str) -> None:
    _written_as_packed_structs(uri)
    _tagged(uri)
    _exchange_names(uri)


def _while_two_fields_of_a_packed_struct_had_each_others_names(uri: str) -> None:
    """Only the version calls the field `alias`, and its scan settles nothing, since `lat` was rounded later."""
    _written_as_packed_structs(uri)
    _exchange_names(uri)
    _tagged(uri)
    _exchange_names(uri)
    _alter(uri, path="lat", data_type=pa.float32())


def _before_a_field_of_its_list_took_the_name_of_a_dropped_one(uri: str) -> None:
    _written(uri, people=_PEOPLE)
    _tagged(uri)
    _name_became_alias(uri)


def _after_a_field_of_its_list_took_the_name_of_a_dropped_one(uri: str) -> None:
    """The version has the newest list, and `lat` before it was rounded, so its scan settles nothing. The file has the first names."""
    _written(uri, people=_PEOPLE, lat=[1.0, 59.329326631])
    _name_became_alias(uri)
    _tagged(uri)
    _alter(uri, path="lat", data_type=pa.float32())


def _after_a_renamed_field_of_its_list_that_was_dropped_later(uri: str) -> None:
    """The version calls the field `alias`, the file calls it `name`, and the newest version has other fields under both names."""
    _written(uri, people=[[{"name": "bob"}], [{"name": SUBJECT}]])
    _alter(uri, path="people.item.name", name="alias")
    _add_texts_to_people(uri, "name")
    _tagged(uri)
    lance.dataset(uri).drop_columns(["people.item.alias"])
    _add_texts_to_people(uri, "alias")
    lance.dataset(uri).update({"id": "id"})


def _after_an_exchange_of_names_that_were_both_dropped_later(uri: str) -> None:
    """Only the version calls the field `alias`, and its scan settles nothing, since `lat` was rounded later."""
    _written(uri, people=_PEOPLE, lat=[1.0, 59.329326631])
    _exchange_names(uri)
    _tagged(uri)
    _add_texts_to_people(uri, "kept")
    lance.dataset(uri).drop_columns(["people.item.alias", "people.item.name"])
    _add_texts_to_people(uri, "alias", "name")
    lance.dataset(uri).drop_columns(["people.item.kept"])
    _alter(uri, path="lat", data_type=pa.float32())


def _while_another_list_had_its_name(uri: str) -> None:
    """A field of the list took another's name after the version, in which the list is `folk`."""
    _written(uri, people=_PEOPLE)
    _alter(uri, path="people", name="folk")
    _add_texts_to_people(uri, "alias", "name")
    _tagged(uri)
    lance.dataset(uri).drop_columns(["people"])
    _alter(uri, path="folk", name="people")
    _name_became_alias(uri)


def _while_it_had_another_name_and_its_fields_each_others(uri: str) -> None:
    """The newest version has every name that the file has."""
    _written(uri, people=_PEOPLE)
    _alter(uri, path="people", name="folk")
    _exchange_names(uri, "folk")
    _tagged(uri)
    _exchange_names(uri, "folk")
    _alter(uri, path="folk", name="people")


def _after_it_was_renamed_updated_in_place_and_altered(uri: str, *, old: pa.Array, **change: object) -> None:
    """Neither an id nor a name ties the old file to the column, and the types differ. The subject is in the second row."""
    table = pa.table({"id": pa.array([0, 1], pa.int64()), "folk": old})
    lance.write_dataset(table, uri, data_storage_version="2.2", enable_stable_row_ids=True)
    _alter(uri, path="folk", name="people")
    _write_again(uri, people=old.take(pa.array([0, 0])))
    _alter(uri, **change)
    _tagged(uri)
    lance.dataset(uri).update({"id": "id"})


def _after_its_packed_struct_was_renamed_updated_in_place_and_two_names_exchanged(uri: str) -> None:
    """Its one id is blanked, and the exchange gives the struct another type than its old file has."""
    _stored(uri, {"who": [{"alias": "b", "name": "bob"}, {"alias": "a", "name": SUBJECT}]}, packed=True)
    _alter(uri, path="who", name="person")
    _write_again(uri, person=[{"alias": "b", "name": "bob"}, {"alias": "a", "name": "eve"}])
    for old, new in (("name", "was_name"), ("alias", "name"), ("was_name", "alias")):
        _alter(uri, path=f"person.{old}", name=new)
    _tagged(uri)
    lance.dataset(uri).update({"id": "id"})


def _after_its_list_was_updated_in_place(uri: str) -> None:
    """The manifest blanks the ids of the list's old file, which no longer show that its `name` is the list's `alias`."""
    _written(uri, people=_PEOPLE)
    _name_became_alias(uri)
    _write_again(uri, people=[[{"alias": "bob", "name": "x"}], [{"alias": "eve", "name": "x"}]])
    _tagged(uri)
    lance.dataset(uri).update({"id": "id"})


@pytest.mark.parametrize(
    ("build", "predicate", "absent"),
    [
        (_before_two_fields_of_its_list_exchanged_their_names, _ALIAS_IS_THE_SUBJECT, []),
        (_before_two_fields_of_a_packed_struct_exchanged_their_names, _ALIAS_IS_THE_SUBJECT, []),
        (_while_two_fields_of_a_packed_struct_had_each_others_names, f"{_ALIAS_IS_THE_SUBJECT} AND lat = 59.32932662963867", []),
        (_before_a_field_of_its_list_took_the_name_of_a_dropped_one, _ALIAS_IS_THE_SUBJECT, []),
        (_after_a_field_of_its_list_took_the_name_of_a_dropped_one, f"{_ALIAS_IS_THE_SUBJECT} AND lat = 59.32932662963867", []),
        (_after_a_renamed_field_of_its_list_that_was_dropped_later, f"array_any_match(people, p -> p['name'] = '{SUBJECT}')", []),
        (_after_an_exchange_of_names_that_were_both_dropped_later, f"{_ALIAS_IS_THE_SUBJECT} AND lat = 59.32932662963867", []),
        (_while_another_list_had_its_name, _ALIAS_IS_THE_SUBJECT, []),
        (_while_it_had_another_name_and_its_fields_each_others, _ALIAS_IS_THE_SUBJECT, []),
        (_after_its_list_was_updated_in_place, _ALIAS_IS_THE_SUBJECT, []),
        pytest.param(
            functools.partial(
                _after_it_was_renamed_updated_in_place_and_altered, old=pa.array([["bob"], [SUBJECT]]), path="people.item", data_type=pa.large_string()
            ),
            f"array_has(people, '{SUBJECT}')",
            [],
            id="a-list-of-texts-retyped",
        ),
        pytest.param(
            functools.partial(
                _after_it_was_renamed_updated_in_place_and_altered,
                old=pa.array([["bob"], [SUBJECT]], pa.list_(pa.dictionary(pa.int32(), pa.string()))),
                path="people",
                data_type=pa.list_(pa.dictionary(pa.int32(), pa.large_string())),
            ),
            f"array_has(people, '{SUBJECT}')",
            [],
            id="a-list-of-a-dictionarys-texts-retyped",
        ),
        pytest.param(
            functools.partial(
                _after_it_was_renamed_updated_in_place_and_altered,
                old=pa.array([[{"name": "bob"}], [{"name": SUBJECT}]], pa.list_(pa.struct([("name", pa.string())]), 1)),
                path="people.item.name",
                name="alias",
            ),
            f"people[1]['alias'] = '{SUBJECT}'",
            [],
            id="a-list-of-fixed-size-with-a-field-renamed",
        ),
        pytest.param(
            functools.partial(
                _after_it_was_renamed_updated_in_place_and_altered,
                old=pa.array([[(True, {"name": "bob"})], [(True, {"name": SUBJECT})]], pa.map_(pa.bool_(), pa.struct([("name", pa.string())]))),
                path="people.entries.value.name",
                name="alias",
            ),
            f"array_any_match(map_values(people), p -> p['alias'] = '{SUBJECT}')",
            [],
            id="a-map-with-a-field-renamed",
        ),
        (
            _after_its_packed_struct_was_renamed_updated_in_place_and_two_names_exchanged,
            f"array_any_match(make_array(person), p -> p['alias'] = '{SUBJECT}')",
            [],
        ),
        (_before_a_retype_rounded_it_in_a_list, "array_any_match(spots, p -> p['lat'] = 59.32932662963867)", []),
        (_before_its_struct_lost_a_field_and_gained_another, f"who = named_struct('name', '{SUBJECT}', 'city', CAST(NULL AS string))", []),
        (_dropped_before_main_gave_it_another_type, f"CAST(pii AS STRING) = '{SUBJECT}'", []),
        (_before_a_restore_gave_the_ids_again, PREDICATE, ["pii"]),
        (_before_one_column_was_added_and_the_other_renamed, f"{PREDICATE} AND consent IS NOT TRUE", ["consent"]),
        (_before_a_retype_rounded_it, "lat = 59.32932662963867", []),
        pytest.param(
            functools.partial(_after_it_was_added_again_with_another_type, old=pa.array([1.0, 0.1]), new=pa.float32()),
            "price = 0.1",
            [],
            id="a-double-that-is-a-float32-now",
        ),
        pytest.param(
            functools.partial(_after_it_was_added_again_with_another_type, old=_PRICES, new=pa.decimal128(10, 1)),
            "price = 8.6",
            [],
            id="a-decimal-with-fewer-digits-now",
        ),
        pytest.param(
            functools.partial(_after_it_was_added_again_with_another_type, old=_PRICES, new=pa.decimal128(12, 3)),
            "price = 8.55",
            [],
            id="a-decimal-with-more-digits-now",
        ),
        pytest.param(
            functools.partial(_after_it_was_added_again_with_another_type, old=pa.array([1.0, 0.1]), new=pa.float32()),
            "price = .1",
            [],
            id="a-double-asked-for-a-fraction-with-no-digit-before-the-point",
        ),
        pytest.param(
            functools.partial(_after_it_was_added_again_with_another_type, old=pa.array([1.0, 0.1]), new=pa.float16()),
            "price = 0.1",
            [],
            id="a-double-that-is-a-float16-now",
        ),
        pytest.param(
            functools.partial(
                _after_it_was_added_again_with_another_type, old=pa.array([_NOON.replace(hour=13), _NOON], pa.timestamp("s")), new=pa.timestamp("us")
            ),
            "price < TIMESTAMP '2024-01-01 12:00:00.5'",
            [],
            id="a-time-in-seconds-asked-for-half-a-second",
        ),
        pytest.param(
            functools.partial(
                _after_it_was_added_again_with_another_type,
                old=pa.array([_NOON.replace(hour=13), _NOON], pa.timestamp("us")),
                new=pa.timestamp("us", "America/New_York"),
            ),
            "price = TIMESTAMP '2024-01-01T17:00:00Z'",
            [],
            id="a-time-that-has-a-zone-now",
        ),
    ],
)
def test_a_tag_on_a_version_in_which_no_query_finds_the_subject_is_released(
    tmp_path: Path, build: Callable[[str], None], predicate: str, absent: list[str], erase: Erase
) -> None:
    uri = str(tmp_path / "subjects")
    build(uri)
    tags = [f"tag:{name}" for name in sorted(lance.dataset(uri).tags.list())]

    report = erase(uri, predicate=predicate)

    assert (report.complete, report.settled, sorted(pin.ref for pin in report.pinned_by)) == (False, True, tags)
    assert report.absent_columns == absent


@pytest.mark.parametrize(
    ("change", "predicate", "said"),
    [
        pytest.param(
            lambda branch: branch.drop_columns(["price"]),
            "price = 8.55",
            "work@2 has no column 'price', which the predicate names: add the column again",
            id="dropped",
        ),
        pytest.param(
            lambda branch: (branch.drop_columns(["price"]), branch.add_columns(pa.schema([("price", pa.decimal128(10, 2))]))),
            "price * 1 = 8.55",
            "work@3 has a column of another type than main, with which Lance misreads the predicate: give the column main's type",
            id="of-a-type-lance-misreads",
        ),
    ],
)
def test_a_branch_the_predicate_cannot_be_asked_of_stays_open_and_says_what_helps(
    tmp_path: Path, change: Callable[[lance.LanceDataset], object], predicate: str, said: str
) -> None:
    uri = str(tmp_path / "subjects")
    _written(uri, price=[8.55])
    change(lance.dataset(uri).create_branch("work", 1))

    report = _verify(uri, predicate=predicate)

    failed = {s.surface: s.detail for s in report.surfaces if s.outcome == "failed"}
    assert failed["branch:work"] == f"{said}, or delete the branch"


def test_a_table_with_more_old_columns_than_one_request_can_ask_stays_open(tmp_path: Path) -> None:
    """Either column of the predicate may have been any of the 35 that were dropped, or none."""
    uri = str(tmp_path / "subjects")
    _stored(uri, {f"was_{i}": ["x", "y"] for i in range(35)})
    lance.dataset(uri).drop_columns([f"was_{i}" for i in range(35)])
    lance.dataset(uri).add_columns(pa.schema([("pii", pa.string()), ("country", pa.string())]))

    report = _verify(uri, predicate=f"{PREDICATE} AND country = 'no'")

    assert [s.surface for s in report.surfaces if s.outcome == "failed"] == ["compact:main", "verify"]


def test_a_long_predicate_is_asked_of_many_old_columns(tmp_path: Path) -> None:
    """Asked of several columns in one filter, it would pass the bound on a caller's SQL that it keeps by itself."""
    uri = str(tmp_path / "subjects")
    _stored(uri, {f"was_{i}": ["x", "y"] for i in range(20)})
    lance.dataset(uri).drop_columns([f"was_{i}" for i in range(20)])
    lance.dataset(uri).add_columns(pa.schema([("pii", pa.string())]))

    report = _verify(uri, predicate=" OR ".join(f"pii = 'alice-{i}'" for i in range(20)))

    assert report.complete, [(s.surface, s.outcome, s.detail) for s in report.surfaces]


class _Panic(BaseException):
    """Stands in for `pyo3_runtime.PanicException`, which is no `Exception` either."""


@pytest.mark.parametrize(
    ("module", "reader", "raised", "said"),
    [
        pytest.param(erasure_columns, "LanceFileReader", _Panic("index out of bounds"), "no longer reads", id="a-damaged-old-file"),
        pytest.param(
            erasure_columns,
            "LanceFileReader",
            OSError("LanceError(IO): Generic S3 error: error sending request for url (http://store/t)"),
            "the store did not answer, so whether it holds the subject is unknown: verify again",
            id="no-answer",
        ),
        pytest.param(erasure_probe, "holds_a_match", _Panic("index out of bounds"), "verifying again will not help", id="a-damaged-file-of-a-column-in-use"),
    ],
)
def test_a_file_the_check_cannot_read_keeps_the_erasure_open(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, module: ModuleType, reader: str, raised: BaseException, said: str
) -> None:
    """Writing its fragment anew helps where an old file is damaged, and only asking again where the store did not answer."""
    uri = str(tmp_path / "subjects")
    _written(uri, pii=["bob"])
    _alter(uri, path="pii", data_type=pa.large_string())

    def _refusing(*_: object, **__: object) -> None:
        raise raised

    monkeypatch.setattr(module, reader, _refusing)
    report = _verify(uri)

    assert said in next(s.detail for s in report.surfaces if s.surface in {"main", "compact:main"} and s.outcome == "failed")


def test_a_version_of_other_columns_whose_files_are_gone_is_not_a_residual(tmp_path: Path) -> None:
    """The tag's version cannot be asked the predicate, so only its files could show the subject."""
    uri = str(tmp_path / "subjects")
    _written(uri, note=["n"])
    _tagged(uri)
    old = _data_files(uri)
    lance.dataset(uri).add_columns({"pii": "'bob'"})
    lance.dataset(uri).update({"id": "id"})
    for path in old:
        path.unlink()

    report = _verify(uri)

    assert ([s.surface for s in report.surfaces if s.outcome == "dangling"], report.residual_versions) == (["dangling:main@1"], [])
    assert report.absent_columns == []


@pytest.mark.parametrize("predicate", [PREDICATE, f"{PREDICATE} AND city IS NULL"], ids=["it-has-the-columns", "it-lacks-a-column"])
def test_a_version_with_a_blob_and_a_lost_file_keeps_the_erasure_open(tmp_path: Path, predicate: str) -> None:
    """Which payloads outside the table the lost rows named is unknown."""
    uri = str(tmp_path / "subjects")
    # The lost file has the last row alone, which the sample that sizes the scan skips: it takes every other row.
    for rows_written in (2 * scan_bounds._SAMPLE_ROWS - 1, 1):
        table = pa.table({"id": range(rows_written), "pii": ["bob"] * rows_written, "scan": lance.blob_array([b"x"] * rows_written)})
        lance.write_dataset(table, uri, mode="append", data_storage_version="2.2", enable_stable_row_ids=True)
    _tagged(uri)
    lost = lance.dataset(uri).get_fragments()[1].data_files()[0].path
    lance.dataset(uri).update({"id": "id"})
    lance.dataset(uri).add_columns(pa.schema([("city", pa.string())]))
    Path(uri, "data", lost).unlink()

    report = _verify(uri, predicate=predicate)

    assert ([s.outcome for s in report.surfaces if s.surface == "bases:main"], report.settled) == (["failed"], False), report


def _data_files(uri: str) -> list[Path]:
    return list(Path(uri, "data").glob("*.lance"))


def _retyped(uri: str) -> None:
    _alter(uri, path="pii", data_type=pa.large_string())


@pytest.mark.parametrize(
    ("column", "values", "change", "predicate", "held"),
    [
        ("pii", ["bob", SUBJECT], _retyped, PREDICATE, ["data_base:elsewhere"]),
        (
            "people",
            [[{"name": "bob"}], [{"name": "eve"}]],
            _tagged_before_its_list_gained_a_field,
            f"array_any_match(people, p -> p['name'] = '{SUBJECT}')",
            [],
        ),
    ],
)
def test_a_replaced_column_in_a_data_base_is_held_there(
    tmp_path: Path, column: str, values: list[Any], change: Callable[[str], None], predicate: str, held: list[str]
) -> None:
    """No cleanup deletes a file outside the table. A scan settles what a column holds that only gained a field since."""
    uri, base = str(tmp_path / "subjects"), tmp_path / "elsewhere"
    base.mkdir()
    _written(uri, **{column: values[:1]})
    lance.dataset(uri).add_bases([lance.DatasetBasePath(str(base), "elsewhere", False)])
    lance.write_dataset(pa.table({"id": [1, 2], column: values}), uri, mode="append", target_bases=["elsewhere"])
    lance.dataset(uri).delete("id = 2")
    change(uri)
    lance.dataset(uri).cleanup_old_versions(timedelta(0), delete_unverified=True, error_if_tagged_old_versions=False)

    report = _verify(uri, predicate=predicate)

    assert [s.surface for s in report.surfaces if s.outcome == "held"] == held


def _peak_bytes(work: Callable[[], object]) -> int:
    """How far the process grows during `work`, above what it holds before."""
    Path("/proc/self/clear_refs").write_text("5")  # sets the peak back to what is held now
    before = _status_bytes("VmRSS")
    work()
    return _status_bytes("VmHWM") - before


def _status_bytes(name: str) -> int:
    line = next(line for line in Path("/proc/self/status").read_text().splitlines() if line.startswith(f"{name}:"))
    return int(line.split()[1]) << 10


def test_a_replaced_column_of_large_texts_is_read_a_few_rows_at_a_time(tmp_path: Path) -> None:
    """The texts compress to a few bytes each, so the size of the file says nothing of what a batch of them holds."""
    uri = str(tmp_path / "subjects")
    schema = pa.schema([("id", pa.int64()), ("pii", pa.string())])
    batches = (pa.record_batch([pa.array([0] * 20), pa.array(["person " * 150_000] * 20)], schema=schema) for _ in range(100))
    lance.write_dataset(pa.RecordBatchReader.from_batches(schema, batches), uri, data_storage_version="2.2", enable_stable_row_ids=True)
    lance.dataset(uri).drop_columns(["pii"])
    lance.dataset(uri).add_columns({"pii": "'bob'"})
    reports: list[ErasureReport] = []

    grown = _peak_bytes(lambda: reports.append(_verify(uri)))

    assert reports[0].complete
    assert grown < 1 << 30


def _unavailable(*_: object, **__: object) -> None:
    raise RuntimeError("object store unavailable")


def _kept_by_a_tag(uri: str, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> ErasureReport:
    """`work` drops the subject at v3 under a clean tag, then overwrites its head, so only the tag stands on main v2."""
    lance.write_dataset(rows("bob"), uri)
    lance.write_dataset(rows(SUBJECT), uri, mode="append")
    lance.dataset(uri).create_branch("work", 2).delete(PREDICATE)
    lance.dataset(uri).tags.create("kept", ("work", 3))
    lance.write_dataset(rows("zed"), lance.dataset(uri).checkout_version(("work", None)), mode="overwrite")
    return erase(uri, lose=True)


def _inside_the_window(uri: str, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> ErasureReport:
    """Erased once with the subject's file lost, so main v2 dangles, then again under a window that keeps every version."""
    _alone(uri)
    erase(uri, lose=True)
    return erase(uri, retention=timedelta(days=1))


def _not_reclaimed(uri: str, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> ErasureReport:
    """Erased once with the subject's file lost, so main v2 dangles, then again with every ref's cleanup failing."""
    _alone(uri)
    erase(uri, lose=True)
    monkeypatch.setattr(lance.LanceDataset, "cleanup_old_versions", _unavailable)
    return erase(uri)


def _holder_unread(uri: str, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> ErasureReport:
    """The verification cannot list the versions of `work`, so whether one stands on main v2 is unknown."""
    _alone(uri)
    return erase(uri, reopen=lambda: _Failing(lance.dataset(uri), ("work", None), _Unlistable), lose=True)


@pytest.mark.parametrize(
    ("build", "keepers"),
    [
        (_kept_by_a_tag, ["tag:kept"]),
        (_inside_the_window, ["branch:work", "the retention window"]),
        (_not_reclaimed, ["history:main (not reclaimed)"]),
        (_holder_unread, ["a holder this could not read"]),
    ],
    ids=["a-tag", "the-window", "an-unreclaimed-ref", "an-unread-holder"],
)
def test_a_dangling_version_names_every_kind_of_keeper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, build: Callable[[str, pytest.MonkeyPatch, Erase], ErasureReport], keepers: list[str], erase: Erase
) -> None:
    """What releases a dangling version depends on what keeps it."""
    uri = str(tmp_path / "subjects")

    report = build(uri, monkeypatch, erase)

    detail = next(s.detail for s in report.surfaces if s.surface == "dangling:main@2")
    assert f"until what keeps it lets go: {keepers}" in detail, detail


class _Forwarding:
    """A real Lance object with some members replaced."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


class _UnreadableFragment(_Forwarding):
    def count_rows(self, *args: Any, **kwargs: Any) -> int:
        raise OSError("transient read failure")

    def scanner(self, *args: Any, **kwargs: Any) -> Any:
        raise OSError("transient read failure")


class _UnreadableVersion(_Forwarding):
    """A version whose reads fail as a transient store error would, with every data file still present."""

    def count_rows(self, *args: Any, **kwargs: Any) -> int:
        raise OSError("transient read failure")

    def scanner(self, *args: Any, **kwargs: Any) -> Any:
        raise OSError("transient read failure")

    def get_fragments(self, filter: Any = None) -> list[_UnreadableFragment]:  # noqa: A002 — pylance's own keyword
        return [_UnreadableFragment(fragment) for fragment in self._inner.get_fragments(filter)]


class _Untracked(_UnreadableVersion):
    """An unreadable version whose file listing fails too, so no fragment can be judged."""

    def tracked_files(self, *args: Any, **kwargs: Any) -> Any:
        raise OSError("listing unavailable")


class _Unlistable(_Forwarding):
    def versions(self) -> list[dict[str, Any]]:
        raise OSError("version listing unavailable")


class _Failing(_Forwarding):
    """The verification's root handle, failing one reference the way the test names."""

    def __init__(self, inner: Any, reference: tuple[str | None, int | None], failure: type[_Forwarding]) -> None:
        super().__init__(inner)
        self._reference, self._failure = reference, failure

    def checkout_version(self, reference: Any) -> Any:
        handle = self._inner.checkout_version(reference)
        return self._failure(handle) if tuple(reference) == self._reference else handle


def _clean_v1_then_the_subject(uri: str) -> None:
    lance.write_dataset(rows("bob"), uri)
    lance.write_dataset(rows(SUBJECT), uri, mode="append")


def test_a_version_that_cannot_be_read_is_a_residual_while_its_files_remain(tmp_path: Path, erase: Erase) -> None:
    """Main v1 never held the subject, but a verification that cannot read it has not proved that."""
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)

    report = erase(uri, reopen=lambda: cast("Any", _Failing(lance.dataset(uri), (None, 1), _UnreadableVersion)), retention=timedelta(days=1))

    assert "main@1" in report.residual_versions
    assert "['main@1'] could not be read" in next(s.detail for s in report.surfaces if s.surface == "verify")
    assert not [s for s in report.surfaces if s.outcome == "dangling"]
    assert report.complete is False


def test_a_ref_whose_versions_cannot_be_listed_is_not_verified_clean(tmp_path: Path, erase: Erase) -> None:
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)
    lance.dataset(uri).create_branch("work", 1)

    report = erase(uri, reopen=lambda: cast("Any", _Failing(lance.dataset(uri), ("work", None), _Unlistable)), retention=timedelta(0))

    verify = next(s for s in report.surfaces if s.surface == "verify")
    assert (verify.outcome, "['work'] could not be listed" in verify.detail) == ("failed", True), verify.detail
    assert report.complete is False


class _NoBranchList:
    def list(self) -> dict[str, Any]:
        raise OSError("branch store unavailable")


class _BranchesUnlistable(_Forwarding):
    @property
    def branches(self) -> _NoBranchList:
        return _NoBranchList()


def test_a_branch_list_the_verification_cannot_read_again_is_not_verified_clean(tmp_path: Path, erase: Erase) -> None:
    """A branch cut since the first listing is found only by listing the branches again."""
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)
    lance.dataset(uri).create_branch("work", 1)

    report = erase(uri, reopen=lambda: cast("Any", _BranchesUnlistable(lance.dataset(uri))), retention=timedelta(0))

    verify = next(s for s in report.surfaces if s.surface == "verify")
    assert (verify.outcome, "could not be read again" in verify.detail) == ("failed", True), verify.detail
    assert report.complete is False


def _left_dangling_by_a_lost_file(uri: str) -> None:
    """A main v2 that cannot be read whole while its first fragment still holds the subject.

    The subject is in a fragment of 1,100,001 rows, which no compaction merges and which the head of `work` stands on, so
    main v2 stays listed. Storage then loses main v2's other fragment, carol's.
    """
    lance.write_dataset(pa.table({"pii": pa.array([SUBJECT, *(f"bob-{i}" for i in range(1_100_000))])}), uri)
    lance.write_dataset(rows("carol"), uri, mode="append")
    lance.write_dataset(rows("eve"), lance.dataset(uri).create_branch("work", 2), mode="append")
    lance.write_dataset(rows("dan"), uri, mode="append")
    work = lance.dataset(uri).checkout_version(("work", None))
    work.delete(f"_rowid IN ({', '.join(str(i) for i in work.to_table(columns=[], filter=PREDICATE, with_row_id=True).column('_rowid').to_pylist())})")
    lance.dataset(uri).checkout_version(("work", None)).optimize.compact_files(materialize_deletions_threshold=0.0, excluded_fragment_ids=[0])
    lance.dataset(uri).optimize.compact_files(excluded_fragment_ids=[0])
    lance.dataset(uri).checkout_version(("work", None)).cleanup_old_versions(timedelta(0))
    lance.dataset(uri).cleanup_old_versions(timedelta(0))
    (carol,) = [path for path in Path(uri, "data").glob("*.lance") if b"carol" in path.read_bytes() and b"dan" not in path.read_bytes()]
    carol.unlink()


def test_a_version_unreadable_whole_is_a_residual_while_one_of_its_fragments_answers(tmp_path: Path) -> None:
    uri = str(tmp_path / "subjects")
    _left_dangling_by_a_lost_file(uri)

    report = _verify(uri)

    answering = lance.dataset(uri).checkout_version((None, 2)).get_fragments()[0].count_rows(filter=PREDICATE)
    assert _dangles(uri) and answering == 1, "main v2 must fail a whole read while its first fragment answers for this to be the right test"
    assert "main@2" in report.residual_versions
    assert not [s.surface for s in report.surfaces if s.surface.startswith("dangling:")]
    assert (report.complete, report.settled) == (False, False)


class _CheckoutFails(_Forwarding):
    """The verification's root handle, unable to check out one version."""

    def __init__(self, inner: Any, reference: tuple[str | None, int]) -> None:
        super().__init__(inner)
        self._reference = reference

    def checkout_version(self, reference: Any) -> Any:
        if tuple(reference) == self._reference:
            raise OSError("checkout failed")
        return self._inner.checkout_version(reference)


def test_a_version_that_cannot_be_checked_out_is_a_residual(tmp_path: Path, erase: Erase) -> None:
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)

    report = erase(uri, reopen=lambda: cast("Any", _CheckoutFails(lance.dataset(uri), (None, 1))), retention=timedelta(days=1))

    assert "main@1" in report.residual_versions
    assert "['main@1'] could not be read" in next(s.detail for s in report.surfaces if s.surface == "verify")
    assert report.complete is False


class _StoreUnlisted(_Failing):
    def all_files(self) -> Any:
        raise OSError("listing unavailable")


@pytest.mark.parametrize(
    "reopen",
    [
        lambda uri: _Failing(lance.dataset(uri), (None, 1), _Untracked),
        lambda uri: _StoreUnlisted(lance.dataset(uri), (None, 1), _UnreadableVersion),
    ],
    ids=["version-files", "store-listing"],
)
def test_a_version_whose_files_cannot_be_listed_is_a_residual(tmp_path: Path, reopen: Callable[[str], Any], erase: Erase) -> None:
    """Judging a version fragment by fragment needs both the store's listing and Lance's."""
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)

    report = erase(uri, reopen=lambda: reopen(uri), retention=timedelta(days=1))

    assert "['main@1'] could not be read" in next(s.detail for s in report.surfaces if s.surface == "verify")
    assert report.complete is False


def _reader(rows: list[dict[str, Any]], schema: pa.Schema) -> pa.RecordBatchReader:
    return pa.RecordBatchReader.from_batches(schema, pa.Table.from_pylist(rows, schema=schema).to_batches())


class _ListedElsewhere(_Forwarding):
    """The store's listing, spelled under a base that no location Lance tracks lies under."""

    def all_files(self) -> pa.RecordBatchReader:
        listed = self._inner.all_files().read_all()
        return _reader([{**row, "base_uri": "memory:///elsewhere"} for row in listed.to_pylist()], listed.schema)


class _TrackedTwice(_Forwarding):
    """Every data file tracked under a second base inside the table's root as well as its own."""

    def tracked_files(self, *args: Any, **kwargs: Any) -> pa.RecordBatchReader:
        tracked = self._inner.tracked_files(*args, **kwargs).read_all()
        rows = tracked.to_pylist()
        again = [{**row, "base_uri": f"{row['base_uri']}/tree/elsewhere"} for row in rows if row["type"] == "data file"]
        return _reader([*rows, *again], tracked.schema)


class _TrackedNowhere(_Forwarding):
    """No data file of the version is placed by Lance's own listing."""

    def tracked_files(self, *args: Any, **kwargs: Any) -> pa.RecordBatchReader:
        tracked = self._inner.tracked_files(*args, **kwargs).read_all()
        return _reader([row for row in tracked.to_pylist() if row["type"] != "data file"], tracked.schema)


@pytest.mark.parametrize(
    "reopen",
    [
        lambda uri: _ListedElsewhere(lance.dataset(uri)),
        lambda uri: _Failing(lance.dataset(uri), (None, 2), _TrackedTwice),
        lambda uri: _Failing(lance.dataset(uri), (None, 2), _TrackedNowhere),
    ],
    ids=["listing-spelled-elsewhere", "file-under-two-bases", "file-placed-nowhere"],
)
def test_a_lost_file_the_listing_cannot_place_is_not_proved_gone(tmp_path: Path, reopen: Callable[[str], Any], erase: Erase) -> None:
    """Main v2 is dangling here, and each double takes away one piece of the evidence that proves it."""
    uri = str(tmp_path / "subjects")
    _alone(uri)

    report = erase(uri, reopen=lambda: reopen(uri), retention=timedelta(0), lose=True)

    assert _dangles(uri), "main v2 must be listed with a file gone for this to be the right test"
    assert report.residual_versions == ["main@2"], [(s.surface, s.outcome, s.detail) for s in report.surfaces]
    assert not [s.surface for s in report.surfaces if s.surface.startswith("dangling:")]
    assert report.complete is False


@pytest.mark.parametrize(
    "reopen",
    [lambda uri: _CheckoutFails(lance.dataset(uri), (None, 1)), lambda uri: _Failing(lance.dataset(uri), ("work", None), _Unlistable)],
    ids=["its-own-files", "a-branch-cut-from-it"],
)
def test_a_residual_whose_holders_cannot_all_be_read_is_called_unexplained(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reopen: Callable[[str], Any], erase: Erase
) -> None:
    """The tag whose delete failed keeps main v1, but something else unread may keep it too."""
    uri = str(tmp_path / "subjects")
    lance.write_dataset(rows(SUBJECT, "bob"), uri)
    lance.dataset(uri).tags.create("snap", 1)
    lance.dataset(uri).create_branch("work", 1)

    def _boom(self: Any, name: str) -> None:
        raise OSError("tag store unavailable")

    monkeypatch.setattr(type(lance.dataset(uri).tags), "delete", _boom)
    report = erase(uri, reopen=lambda: reopen(uri), retention=timedelta(0))

    assert "main@1" in report.residual_versions
    assert [(pin.ref, pin.holds) for pin in report.pinned_by] == [("tag:snap", "main@1")]
    assert "nothing this could read accounts for ['main@1']" in next(s.detail for s in report.surfaces if s.surface == "verify")


_CLEANUP = lance.LanceDataset.cleanup_old_versions


def _keeps_every_version(
    self: lance.LanceDataset,
    older_than: timedelta | None = None,
    retain_versions: int | None = None,
    *,
    delete_unverified: bool = False,
    error_if_tagged_old_versions: bool = True,
    delete_rate_limit: int | None = None,
    versions: list[int] | None = None,
) -> Any:
    """Lance's own cleanup, told to retain every version: a reason to keep one the erasure cannot read."""
    return _CLEANUP(
        self,
        older_than,
        1 << 20,
        delete_unverified=delete_unverified,
        error_if_tagged_old_versions=error_if_tagged_old_versions,
        delete_rate_limit=delete_rate_limit,
        versions=versions,
    )


def test_a_residual_nothing_keeps_is_called_unexplained(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> None:
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)
    monkeypatch.setattr(lance.LanceDataset, "cleanup_old_versions", _keeps_every_version)

    report = erase(uri)

    assert (report.residual_versions, report.pinned_by, report.held_by_retention) == (["main@2"], [], [])
    assert "nothing this could read accounts for ['main@2']" in next(s.detail for s in report.surfaces if s.surface == "verify")


class _Undated(_Forwarding):
    """The verification's root handle, whose version listing carries no commit instant."""

    def versions(self) -> list[dict[str, Any]]:
        return [{**entry, "timestamp": None} for entry in self._inner.versions()]


def test_a_residual_whose_commit_instant_cannot_be_read_is_counted_inside_the_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, erase: Erase) -> None:
    """Without the instant the report cannot show that the window has passed for main v2."""
    uri = str(tmp_path / "subjects")
    _clean_v1_then_the_subject(uri)
    monkeypatch.setattr(lance.LanceDataset, "cleanup_old_versions", _keeps_every_version)

    report = erase(uri, reopen=lambda: _Undated(lance.dataset(uri)))

    assert (report.residual_versions, report.pinned_by, report.held_by_retention) == (["main@2"], [], ["main@2"])
    assert "accounts for" not in next(s.detail for s in report.surfaces if s.surface == "verify")


def test_a_verification_that_cannot_open_the_table_still_answers_with_the_report(tmp_path: Path, erase: Erase) -> None:
    """By then the pinning tag is dropped and history reclaimed, and the caller must still be told of it."""
    uri = str(tmp_path / "subjects")
    _alone(uri)

    def _unopenable() -> Any:
        raise OSError("SlowDown: please reduce your request rate")

    report = erase(uri, reopen=_unopenable)

    verify = next(s for s in report.surfaces if s.surface == "verify")
    assert verify.outcome == "failed"
    assert "could not open the table" in verify.detail and "nothing was verified" in verify.detail, verify.detail
    assert [(s.surface, s.outcome) for s in report.surfaces if s.surface != "verify"] == [
        ("branch:work", "clean"),
        ("compact:work", "clean"),
        ("index:work", "clean"),
        ("main", "clean"),
        ("compact:main", "clean"),
        ("index:main", "clean"),
        ("tag:snap", "untagged"),
        ("history:work", "reclaimed"),
        ("history:main", "reclaimed"),
    ]
    assert (report.residual_versions, report.pinned_by, report.complete, report.settled) == ([], [], False, False)


def _table(root: Path, first: pa.Table, *more: pa.Table, catalog_pool: Database) -> LanceNamespace:
    """The table `subjects`, made through the catalog's create, with one fragment per batch."""
    ns = lance_namespace.connect("dir", {"root": str(root)})
    ns.create_namespace(CreateNamespaceRequest(id=_TABLE_ID[:-1], properties=with_minted_uuid(None)))
    registry = ControlRoot(control_root=str(_control(root)))
    create_table(
        ns,
        StorageOptions(),
        _TABLE_ID,
        table=first,
        root=str(root),
        mode="create",
        claims=judged(registry, catalog_pool),
        holder="$".join(_TABLE_ID),
    )
    for batch in more:
        open_by_name(ns, StorageOptions(), _TABLE_ID).insert(batch)
    return ns


def _namespace(root: Path, catalog_pool: Database) -> LanceNamespace:
    ns = _table(root, rows("bob"), rows(SUBJECT), catalog_pool=catalog_pool)
    open_by_name(ns, StorageOptions(), _TABLE_ID).tags.create("snap", 2)
    open_by_name(ns, StorageOptions(), _TABLE_ID).create_branch("work", 1)
    return ns


class _ResolvesOnce(_Forwarding):
    """A namespace that answers the first `describe_table` and then fails."""

    def __init__(self, inner: Any) -> None:
        super().__init__(inner)
        self._calls = 0

    def describe_table(self, request: Any) -> Any:
        self._calls += 1
        if self._calls > 1:
            raise OSError("SlowDown: please reduce your request rate")
        return self._inner.describe_table(request)


@contextmanager
def _door(namespace: Any, settings: Settings) -> Generator[TestClient]:
    with TestClient(erasure_doors(namespace, settings), raise_server_exceptions=False) as test_client:
        yield test_client


def _settings(tmp_path: Path) -> Settings:
    return catalog_settings(LANCE_CONTROL_ROOT=str(tmp_path / "control"))


def _recorded(namespace: LanceNamespace, settings: Settings, erasure_job: Any) -> str:  # noqa: ANN401 — conftest.ErasureJob
    """Record an obligation through the door, run the job on its table, and answer the obligation's id."""
    with _door(namespace, settings) as client:
        recorded = client.post("/management/v1/table/db$subjects/erasure", json={"predicate": PREDICATE})
    assert recorded.status_code == 202, recorded.text
    erasure_job(open_by_name(namespace, StorageOptions(), _TABLE_ID).uri, PREDICATE).run()
    return str(recorded.json()["obligation_id"])


def _verified(client: TestClient, obligation_id: str) -> Any:  # noqa: ANN401 — an httpx.Response
    return client.post(f"/management/v1/table/db$subjects/erasure/{obligation_id}/verify", json={"predicate": PREDICATE})


def test_the_door_verifies_the_location_it_resolved_without_resolving_it_again(tmp_path: Path, erasure_job: Any, catalog_pool: Database) -> None:  # noqa: ANN401 — conftest.ErasureJob
    """A namespace that fails later must not turn a finished erasure into a 500."""
    namespace, settings = _namespace(tmp_path / "data", catalog_pool=catalog_pool), _settings(tmp_path)
    obligation = _recorded(namespace, settings, erasure_job)
    with _door(_ResolvesOnce(namespace), settings) as client:
        response = _verified(client, obligation)

    assert response.status_code == 200, response.text
    verification = response.json()
    assert [s["outcome"] for s in verification["report"]["surfaces"] if s["surface"] == "verify"] == ["clean"], verification["report"]["surfaces"]
    assert (verification["report"]["complete"], verification["obligation"]["state"]) == (True, "released")


_IDENTIFIER = "alice-19700101-1234"
_UNDER_THE_THRESHOLD = rows(*(f"person-{i}" for i in range(19)), _IDENTIFIER)


def _indexed(kind: Literal["BTREE", "BITMAP", "ZONEMAP"]) -> Callable[[Path, Database], LanceNamespace]:
    """The subject in a fragment under the rewrite threshold, with `pii` indexed."""

    def build(root: Path, catalog_pool: Database) -> LanceNamespace:
        ns = _table(root, _UNDER_THE_THRESHOLD, catalog_pool=catalog_pool)
        open_by_name(ns, StorageOptions(), _TABLE_ID).create_scalar_index("pii", kind)
        return ns

    return build


def _created(root: Path, table: Callable[[Path], pa.Table], *, external: bool, catalog_pool: Database) -> LanceNamespace:
    """`subjects` made through the catalog's create with one recorded base outside its location.

    The base is for external blobs when `external`, else for data files.
    """
    ns = lance_namespace.connect("dir", {"root": str(root)})
    ns.create_namespace(CreateNamespaceRequest(id=_TABLE_ID[:-1], properties=with_minted_uuid(None)))
    base = root / "bases" / "payloads"
    base.mkdir(parents=True)
    body = table(base)
    payload = read_arrow_body(encode_arrow_stream(body), max_bytes=BODY_LIMIT)
    bases = [str(base)]
    create_table(
        ns,
        StorageOptions(),
        _TABLE_ID,
        table=payload,
        root=str(root),
        mode="create",
        claims=judged(ControlRoot(control_root=str(_control(root))), catalog_pool),
        holder="$".join(_TABLE_ID),
        external_blob_bases=bases if external else None,
        data_bases=None if external else bases,
    )
    return ns


def _control(root: Path) -> Path:
    return root.parent / "control"


def _payloads(base: Path) -> pa.Table:
    names = [*(f"person-{i}" for i in range(19)), _IDENTIFIER]
    for name in names:
        (base / f"{name}.bin").write_bytes(name.encode() * 4)
    return pa.table({"pii": pa.array(names), "scan": lance.blob_array([str(base / f"{name}.bin") for name in names])})


def _external_payloads(root: Path, catalog_pool: Database) -> LanceNamespace:
    """Each row's blob-v2 value names a payload under the table's registered external base."""
    return _created(root, _payloads, external=True, catalog_pool=catalog_pool)


def _external_payloads_in_a_list(root: Path, catalog_pool: Database) -> LanceNamespace:
    """Each row's payload is the one element of a list of blob-v2 values."""

    def table(base: Path) -> pa.Table:
        flat = _payloads(base)
        scans = pa.ListArray.from_arrays(pa.array(range(flat.num_rows + 1), pa.int32()), flat.column("scan").combine_chunks())
        return pa.table({"pii": flat.column("pii"), "scans": scans})

    return _created(root, table, external=True, catalog_pool=catalog_pool)


def _data_base(root: Path, catalog_pool: Database) -> LanceNamespace:
    """The table's data files land under an approved data base."""
    return _created(root, lambda _: _UNDER_THE_THRESHOLD, external=False, catalog_pool=catalog_pool)


def _external_payloads_deleted_first(compacted: bool) -> Callable[[Path, Database], LanceNamespace]:
    """The subject's row was deleted before the erasure, so only a retained version points at its payload."""

    def build(root: Path, catalog_pool: Database) -> LanceNamespace:
        ns = _external_payloads(root, catalog_pool=catalog_pool)
        dataset = open_by_name(ns, StorageOptions(), _TABLE_ID)
        dataset.delete(f"pii = '{_IDENTIFIER}'")
        if compacted:
            dataset.optimize.compact_files(materialize_deletions_threshold=0.0)
        return ns

    return build


def _tagged_before_the_subject_arrived(root: Path, catalog_pool: Database) -> LanceNamespace:
    """A tag names a BTREE-indexed version from before the subject arrived and the index was optimized over it."""
    ns = _table(root, rows(*(f"person-{i}" for i in range(20))), catalog_pool=catalog_pool)
    dataset = open_by_name(ns, StorageOptions(), _TABLE_ID)
    dataset.create_scalar_index("pii", "BTREE")
    dataset.tags.create("trained", dataset.version)
    dataset.insert(rows(_IDENTIFIER))
    dataset.optimize.optimize_indices()
    return ns


def _through_a_mem_wal_shard(root: Path, catalog_pool: Database) -> LanceNamespace:
    """The subject arrives through a MemWAL shard writer, so the base table never holds it."""
    ns = _table(root, rows(*(f"person-{i}" for i in range(19))), catalog_pool=catalog_pool)
    dataset = open_by_name(ns, StorageOptions(), _TABLE_ID)
    dataset.initialize_mem_wal(unsharded=True)
    writer = open_by_name(ns, StorageOptions(), _TABLE_ID).mem_wal_writer("6f1d9a52-3c1e-4c5e-9a43-0b6f3c2d7e10")
    writer.put(rows(_IDENTIFIER))
    writer.close()
    return ns


def _tagged_over_a_stale_index_segment(root: Path, catalog_pool: Database) -> LanceNamespace:
    """The subject's row is gone, but a tagged version's ZONEMAP segment holds its key as the bound of a zone.

    ZONEMAP, because a compaction on pylance 15.0.0 rewrites a BTREE, BITMAP, INVERTED, NGRAM or BLOOMFILTER index
    without the deleted row.
    """
    ns = _indexed("ZONEMAP")(root, catalog_pool)
    dataset = open_by_name(ns, StorageOptions(), _TABLE_ID)
    dataset.delete(f"pii = '{_IDENTIFIER}'")
    dataset.optimize.compact_files(materialize_deletions_threshold=0.0)
    dataset.cleanup_old_versions(timedelta(0))
    dataset.tags.create("trained", dataset.version)
    return ns


def _tagged_after_a_plain_delete(root: Path, catalog_pool: Database) -> LanceNamespace:
    """The subject was deleted at v2, behind a deletion vector, and a tag names v2."""
    ns = _table(root, _UNDER_THE_THRESHOLD, catalog_pool=catalog_pool)
    open_by_name(ns, StorageOptions(), _TABLE_ID).delete(f"pii = '{_IDENTIFIER}'")
    open_by_name(ns, StorageOptions(), _TABLE_ID).tags.create("trained", 2)
    return ns


def _deleted_by_name(condition: str) -> Callable[[Path, Database], LanceNamespace]:
    """The subject's row, alone in its data file, was deleted by `condition`, and that delete made the newest version."""

    def build(root: Path, catalog_pool: Database) -> LanceNamespace:
        ns = _table(root, rows("bob"), rows(_IDENTIFIER), catalog_pool=catalog_pool)
        open_by_name(ns, StorageOptions(), _TABLE_ID).delete(condition)
        return ns

    return build


@pytest.mark.parametrize(
    ("build", "compacts", "expected"),
    [
        pytest.param(
            lambda root, catalog_pool: _table(root, _UNDER_THE_THRESHOLD, catalog_pool=catalog_pool),
            True,
            (True, True, [], []),
            id="under-the-rewrite-threshold",
        ),
        pytest.param(
            lambda root, catalog_pool: _table(root, rows(*(f"person-{i}" for i in range(10))), rows(_IDENTIFIER, _IDENTIFIER), catalog_pool=catalog_pool),
            True,
            (True, True, [], []),
            id="a-whole-fragment",
        ),
        pytest.param(
            lambda root, catalog_pool: _table(root, rows(*(f"x-{i}" for i in range(60_000))), rows(_IDENTIFIER, "carol"), catalog_pool=catalog_pool),
            True,
            (True, True, [], []),
            id="beside-a-large-fragment",
        ),
        pytest.param(
            lambda root, catalog_pool: _table(root, rows(*(f"x-{i}" for i in range(20_000)), _IDENTIFIER), catalog_pool=catalog_pool),
            True,
            (True, True, [], []),
            id="in-a-large-fragment",
        ),
        pytest.param(_indexed("BTREE"), True, (True, True, [], []), id="a-btree-indexed-column"),
        pytest.param(_indexed("BITMAP"), True, (True, True, [], []), id="a-bitmap-indexed-column"),
        pytest.param(_tagged_before_the_subject_arrived, True, (True, True, [], []), id="a-tag-over-an-indexed-version-the-subject-never-touched"),
        pytest.param(
            _deleted_by_name(f"pii = '{_IDENTIFIER}'"), True, (False, False, [], ["history:main", "main", "verify"]), id="the-filter-of-the-newest-delete"
        ),
        pytest.param(_deleted_by_name("pii <> 'bob'"), True, (True, True, [], []), id="a-newest-delete-that-names-someone-else"),
        pytest.param(_tagged_after_a_plain_delete, True, (False, False, ["pinned_by"], ["verify"]), id="a-tag-over-an-earlier-plain-delete"),
        pytest.param(_tagged_over_a_stale_index_segment, True, (False, False, ["pinned_by"], ["verify"]), id="a-tag-over-a-stale-index-segment"),
        pytest.param(_external_payloads, True, (False, False, ["external_base"], []), id="an-external-payload"),
        pytest.param(_external_payloads_in_a_list, True, (False, False, ["external_base"], []), id="an-external-payload-beneath-a-list"),
        pytest.param(_external_payloads_deleted_first(False), True, (False, False, ["external_base"], []), id="an-external-payload-deleted-first"),
        pytest.param(_external_payloads_deleted_first(True), True, (False, False, ["external_base"], []), id="an-external-payload-deleted-and-compacted-first"),
        pytest.param(
            _data_base,
            False,
            (False, False, ["data_base"], ["compact:main", "history:main", "index:main", "verify"]),
            id="a-data-base-whose-compaction-is-refused",
        ),
        pytest.param(_through_a_mem_wal_shard, True, (False, False, ["mem_wal"], []), id="a-mem-wal-shard"),
    ],
)
def test_no_object_under_the_table_root_holds_the_identifier_or_the_report_names_what_keeps_it(
    tmp_path: Path,
    build: Callable[[Path, Database], LanceNamespace],
    compacts: bool,
    expected: tuple[bool, bool, list[str], list[str]],
    erasure_job: Any,  # noqa: ANN401 — conftest.ErasureJob
    catalog_pool: Database,
) -> None:
    """An identifier can outlast its row in many places, and `complete: true` must mean none of them holds it.

    Lance writes a delete's filter in its transaction and manifest, and leaves a fragment with one deleted row as it was.
    An index segment, an external payload, a data file under a data base, a MemWAL shard and a tagged version can each
    keep the bytes too. The table with a data base is not compacted, since the catalog refuses that compaction.
    """
    root = tmp_path / "data"
    predicate = f"pii = '{_IDENTIFIER}'"
    settings = catalog_settings(LANCE_CONTROL_ROOT=str(_control(root)))
    namespace = build(root, catalog_pool)
    assert _stored_under(root), "the byte oracle must find the identifier before the erasure"
    with _door(namespace, settings) as client:
        recorded = client.post("/management/v1/table/db$subjects/erasure", json={"predicate": predicate})
        assert recorded.status_code == 202, recorded.text
        job = erasure_job(open_by_name(namespace, StorageOptions(), _TABLE_ID).uri, predicate)
        job.delete()
        if compacts:
            job.compact()
        job.drop_indices()
        response = client.post(f"/management/v1/table/db$subjects/erasure/{recorded.json()['obligation_id']}/verify", json={"predicate": predicate})

    assert response.status_code == 200, response.text
    report = response.json()["report"]
    holders = _stored_under(root)
    named = [field for field in ("held_by_retention", "pinned_by") if report[field]]
    named += sorted({s["surface"].split(":", 1)[0] for s in report["surfaces"] if s["outcome"] == "held"})
    unclean = sorted(s["surface"] for s in report["surfaces"] if s["outcome"] in ("failed", "skipped"))
    assert (holders == [], report["complete"], named, unclean) == expected, (holders, report)


@pytest.mark.parametrize(
    ("change", "condition", "files"),
    [
        pytest.param(lambda uri: lance.dataset(uri).add_columns(pa.schema([("city", pa.string())])), "city IS NULL", 20, id="a-column-added-since"),
        pytest.param(lambda uri: _alter(uri, path="lat", data_type=pa.float32()), "lat = 59.32932662963867", 20, id="a-column-rounded-since"),
        pytest.param(
            lambda uri: lance.dataset(uri).add_columns(pa.schema([("people", pa.list_(pa.struct([("city", pa.string())])))])),
            "array_any_match(people, p -> p['city'] IS NULL)",
            21,
            id="a-list-that-gained-a-field-since",
        ),
    ],
)
def test_the_external_payload_of_a_version_with_other_columns_is_held(
    change: Callable[[str], None], condition: str, files: int, tmp_path: Path, catalog_pool: Database
) -> None:
    """Only the tag's version names it, from a deleted row that no scan there finds.

    The one file of the other fragment, which does not hold the subject, counts only if its old values cannot be compared.
    """
    uri = open_by_name(_external_payloads(tmp_path / "data", catalog_pool), StorageOptions(), _TABLE_ID).uri
    lance.dataset(uri).add_columns({"lat": "59.329326631", "people": "make_array(named_struct('name', pii))"})
    lance.dataset(uri).delete(f"pii = '{_IDENTIFIER}'")
    other = tmp_path / "data" / "bases" / "payloads" / "zed.bin"
    other.write_bytes(b"zed")
    late = {"pii": ["zed"], "scan": lance.blob_array([str(other)]), "lat": [59.329326631], "people": [[{"name": "zed"}]]}
    lance.write_dataset(pa.table(late), uri, mode="append")
    _tagged(uri)
    lance.dataset(uri).optimize.compact_files(materialize_deletions_threshold=0.0)
    change(uri)
    lance.dataset(uri).cleanup_old_versions(timedelta(0), error_if_tagged_old_versions=False)

    report = _verify(uri, predicate=f"pii = '{_IDENTIFIER}' AND {condition}")

    held = [s.detail for s in report.surfaces if s.surface.startswith("external_base:")]
    assert [(detail.startswith(f"{files} files "), f"/{_IDENTIFIER}.bin" in detail) for detail in held] == [(True, True)], report


def test_a_store_that_does_not_answer_costs_no_version_that_names_an_external_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, catalog_pool: Database
) -> None:
    """The cleanup deletes the last version that names the payload, and nothing would ever report it again."""
    uri = open_by_name(_external_payloads_deleted_first(True)(tmp_path / "data", catalog_pool), StorageOptions(), _TABLE_ID).uri

    def _no_answer(*_: object, **__: object) -> None:
        raise OSError("LanceError(IO): Generic S3 error: error sending request for url (http://store/t)")

    with monkeypatch.context() as away, suppress(ServiceUnavailableError):
        away.setattr(erasure_outside, "_held_outside", _no_answer)
        _verify(uri, predicate=f"pii = '{_IDENTIFIER}'")
    report = _verify(uri, predicate=f"pii = '{_IDENTIFIER}'")

    assert (report.complete, [s.surface.split(":", 1)[0] for s in report.surfaces if s.outcome == "held"]) == (False, ["external_base"])


def _stored_under(root: Path) -> list[str]:
    """The objects under `root` that hold the identifier.

    Lance compresses a large string page, so every `.lance` file is decoded as well as searched as raw bytes.
    """
    return sorted(str(path.relative_to(root)) for path in root.rglob("*") if path.is_file() and _holds_identifier(path))


def _holds_identifier(path: Path) -> bool:
    if _IDENTIFIER.encode() in path.read_bytes():
        return True
    if path.suffix != ".lance":
        return False
    try:
        decoded = LanceFileReader(str(path)).read_all().to_table()
    except ValueError as refused:
        # Lance's file reader cannot project a file holding a blob-v2 column, so that one is judged on its raw bytes. Any
        # other refusal is raised, since a file that cannot be read may hold the identifier.
        if "projection specified the column index" not in str(refused):
            raise
        return False
    return any(_IDENTIFIER in str(value) for column in decoded.columns for value in column.to_pylist())


def _history(location: str) -> tuple[dict[str, Any], list[int], list[int], int]:
    """What an erasure can destroy: the tags, each ref's versions, and the subject's rows on main."""
    dataset = lance.dataset(location)
    return (
        dict(dataset.tags.list()),
        [entry["version"] for entry in dataset.versions()],
        [entry["version"] for entry in dataset.checkout_version(("work", None)).versions()],
        dataset.count_rows(filter=PREDICATE),
    )


@pytest.mark.parametrize(
    "predicate",
    [
        pytest.param("pii_typo = 'alice'", id="an-unknown-column"),
        pytest.param("CAST(pii AS INT) = 1", id="a-cast-that-fails"),
        pytest.param("count(*) > 0", id="an-aggregate"),
        pytest.param("_ROWID = 1", id="a-column-lance-adds-itself"),
    ],
)
def test_a_predicate_lance_refuses_answers_400_and_records_nothing(tmp_path: Path, predicate: str, catalog_pool: Database) -> None:
    """No job could fulfil such an obligation, and verifying it would drop tags and history it could not probe."""
    ns = _namespace(tmp_path / "data", catalog_pool=catalog_pool)
    location = open_by_name(ns, StorageOptions(), _TABLE_ID).uri
    before = _history(location)
    with _door(ns, _settings(tmp_path)) as client:
        response = client.post("/management/v1/table/db$subjects/erasure", json={"predicate": predicate})
        listed = client.get("/management/v1/erasures").json()["obligations"]

    assert (response.status_code, response.json().get("title")) == (400, "InvalidInputError"), response.text
    assert (_history(location), listed) == (before, [])
