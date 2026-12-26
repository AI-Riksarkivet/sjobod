"""The lint that keeps the product's former name out of this repository finds it as a word, in an identifier and in a path.

The name may stand in vendored files and in the one record of the change. So may it in this file, which the lint skips.
The test's tree has no `.git`, as in CI.
"""

from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

from tests.script_module import script


_PLANTED: Final = frozendict(
    {
        "README.md": "The Rask lakehouse\nNebraska, NEBRASKA\n",
        "Makefile": "export RASK_TOKEN\n",
        "chart/values.yaml": "release: rask\n",
        "docs/headers.md": "`x-rask-job` and `rask.run_id`\n",
        "frontend/console/src/lib/open.ts": "openRask();\n",
        "operator/api/rask_types.go": "package v1alpha1\n",
        "operator/charts/operator/values.yaml": "\n# rask\n",
        "operator/main.go": 'import raskv1alpha1 "sjobod.dev/operator/api"\n',
        "services/catalog/src/catalog/facets.py": "class RaskLanceFacet: ...\nrask_lance = 1\n",
        "chart/charts/nats/values.yaml": "# rask\n",
        "deploy/fixtures/nats/chart/charts/nats/rask.yaml": "# rask\n",
        "docs/adr/0241-the-product-is-called-sjobod.md": "The former name, rask\n",
        "lance_docs/lance/index.md": "rask\n",
    }
)


@pytest.fixture
def lint(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """`scripts/the_former_name_is_gone.py`."""
    return script("the_former_name_is_gone", monkeypatch)


def test_the_lint_reports_each_place_the_former_name_stands(lint: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for name, text in _PLANTED.items():
        planted = tmp_path / name
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_text(text, encoding="utf-8")

    assert lint.main(["--root", str(tmp_path)]) == 1
    assert capsys.readouterr().out.splitlines() == [
        "Makefile:1: 'RASK'",
        "README.md:1: 'Rask'",
        "chart/values.yaml:1: 'rask'",
        "docs/headers.md:1: 'rask'",
        "docs/headers.md:1: 'rask'",
        "frontend/console/src/lib/open.ts:1: 'Rask'",
        "operator/api/rask_types.go: the path holds 'rask'",
        "operator/charts/operator/values.yaml:2: 'rask'",
        "operator/main.go:1: 'rask'",
        "services/catalog/src/catalog/facets.py:1: 'Rask'",
        "services/catalog/src/catalog/facets.py:2: 'rask'",
    ]
