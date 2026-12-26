"""The lint that keeps the product's former name out of this repository finds it as a word, in an identifier and in a path.

Only vendored files may hold the name, so it is decoded here as the lint decodes it. The test's tree has no `.git`, as in CI.
"""

import codecs
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

from tests.script_module import script


_LOWER: Final = codecs.decode("enfx", "rot13")
_CAPITAL: Final = _LOWER.capitalize()
_UPPER: Final = _LOWER.upper()

_PLANTED: Final = frozendict(
    {
        "README.md": f"The {_CAPITAL} lakehouse\nNebraska, NEBRASKA\n",
        "Makefile": f"export {_UPPER}_TOKEN\n",
        "chart/values.yaml": f"release: {_LOWER}\n",
        "docs/adr/0241-the-product-is-called-sjobod.md": f"The former name, {_LOWER}\n",
        "docs/headers.md": f"`x-{_LOWER}-job` and `{_LOWER}.run_id`\n",
        "frontend/console/src/lib/open.ts": f"open{_CAPITAL}();\n",
        f"operator/api/{_LOWER}_types.go": "package v1alpha1\n",
        "operator/charts/operator/values.yaml": f"\n# {_LOWER}\n",
        "operator/main.go": f'import {_LOWER}v1alpha1 "sjobod.dev/operator/api"\n',
        "services/catalog/src/catalog/facets.py": f"class {_CAPITAL}LanceFacet: ...\n{_LOWER}_lance = 1\n",
        "chart/charts/nats/values.yaml": f"# {_LOWER}\n",
        f"deploy/fixtures/nats/chart/charts/nats/{_LOWER}.yaml": f"# {_LOWER}\n",
        "lance_docs/lance/index.md": f"{_LOWER}\n",
        ".localbin/dagger-1.0.0": f"\x7fELF\x00{_LOWER}\x00",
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
        f"Makefile:1: '{_UPPER}'",
        f"README.md:1: '{_CAPITAL}'",
        f"chart/values.yaml:1: '{_LOWER}'",
        f"docs/adr/0241-the-product-is-called-sjobod.md:1: '{_LOWER}'",
        f"docs/headers.md:1: '{_LOWER}'",
        f"docs/headers.md:1: '{_LOWER}'",
        f"frontend/console/src/lib/open.ts:1: '{_CAPITAL}'",
        f"operator/api/{_LOWER}_types.go: the path holds '{_LOWER}'",
        f"operator/charts/operator/values.yaml:2: '{_LOWER}'",
        f"operator/main.go:1: '{_LOWER}'",
        f"services/catalog/src/catalog/facets.py:1: '{_CAPITAL}'",
        f"services/catalog/src/catalog/facets.py:2: '{_LOWER}'",
    ]
