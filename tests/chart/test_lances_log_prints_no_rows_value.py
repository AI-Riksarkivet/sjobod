"""The `LANCE_LOG` the chart gives the catalog keeps Lance's event lines on stderr, and prints there neither a row's value
nor a failure that did not happen.

pylance reads `LANCE_LOG` once, at its import, so each call runs in a process of its own.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Final

from tests.chart.chart_render import DEFAULT_ARGS, containers, env_of, render


_ROWS_VALUE: Final = "19800101-1234"

#: Analyzes a plan whose filter casts a text column to a number, and prints the refusal's class.
_REFUSED_CAST: Final = f"""
import io, tempfile
import pyarrow as pa
from lance_namespace import AnalyzeTableQueryPlanRequest, CreateTableRequest, connect

ns = connect("dir", {{"root": tempfile.mkdtemp()}})
vectors = pa.array([[0.0, 1.0], [1.0, 0.0]], pa.list_(pa.float32(), 2))
table = pa.table({{"id": [1, 2], "s": ["{_ROWS_VALUE}", "7"], "v": vectors}})
stream = io.BytesIO()
with pa.ipc.new_stream(stream, table.schema) as writer:
    writer.write_table(table)
ns.create_table(CreateTableRequest(id=["t"]), stream.getvalue())
asked = {{"id": ["t"], "filter": "cast(s as bigint) > 1", "k": 1, "vector": {{"single_vector": [0.0, 1.0]}}, "vector_column": "v"}}
try:
    ns.analyze_table_query_plan(AnalyzeTableQueryPlanRequest.from_dict(asked))
except Exception as refused:
    print("{_ROWS_VALUE}" in str(refused))
"""


#: Takes the commit of a delete from Lance, as the catalog does for every delete, and prints the operation it got.
_TAKEN_COMMIT: Final = """
import tempfile
from typing import NamedTuple
import lance
import pyarrow as pa
from catalog.services.tables.commits import captured
from lakehouse.storage.options import StorageOptions


class Held(NamedTuple):
    location: str
    segments: list[str]


table = Held(tempfile.mkdtemp() + "/t", ["warehouse", "t"])
written = lance.write_dataset(pa.table({"id": [1, 2]}), table.location)
transaction, _ = captured(table, StorageOptions(), lambda held: held.delete("id = 1"), branch=None)(written)
print(type(transaction.operation).__name__)
"""


def _run(code: str, tmp_path: Path) -> tuple[str, str]:
    """What `code` prints, and what is on stderr, under the `LANCE_LOG` of the rendered catalog."""
    (rendered,) = {env_of(container).get("LANCE_LOG", "") for _, name, container in containers(render(*DEFAULT_ARGS)) if name == "catalog"}
    ran = subprocess.run(
        [sys.executable, "-c", code],
        env={**os.environ, "LANCE_LOG": rendered, "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    return ran.stdout, ran.stderr


def test_a_refused_cast_leaves_the_rows_value_out_of_the_catalogs_log_and_keeps_lances_events(tmp_path: Path) -> None:
    said, logged = _run(_REFUSED_CAST, tmp_path)

    # The refusal itself quotes the value, so the log had it to print.
    assert said == "True\n"
    assert _ROWS_VALUE not in logged
    assert "lance::events" in logged


def test_a_commit_the_catalog_takes_from_lance_is_not_logged_as_a_failed_one(tmp_path: Path) -> None:
    said, logged = _run(_TAKEN_COMMIT, tmp_path)

    assert said == "Delete\n"
    assert "WARN" not in logged
