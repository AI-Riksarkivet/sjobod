"""The lint that keeps refused names out of this repository finds each one however it is spelled, and only where its rule judges.

This file spells the names it plants, so the lint skips it for the rules that find them. The former name is the exception:
only vendored files may hold it, so it is decoded here as the lint decodes it. The test's tree has no `.git`, as in CI.
"""

import codecs
from pathlib import Path
from typing import Final

import pytest

from tests.script_module import script


_LOWER: Final = codecs.decode("enfx", "rot13")
_CAPITAL: Final = _LOWER.capitalize()
_UPPER: Final = _LOWER.upper()

_REFERENCE_PRODUCT: Final = "place(s) where code names a reference product; write the rationale itself and keep the comparison in docs/ or an ADR"
_INSTITUTION: Final = "place(s) where a file names an institution outside an address; describe Sjöbod by what it is"
_FORMER_NAME: Final = "place(s) hold the product's former name; people read Sjöbod, machines read sjobod"
_DAPR: Final = "place(s) where code names Dapr: the lakehouse runs none (ADR 0207; the sjobod-architecture skill names where each need is met)"


@pytest.mark.parametrize(
    ("planted", "hits", "says"),
    [
        pytest.param(
            {
                "services/catalog/src/catalog/doors.py": "LIMIT = 1000  # the ceiling Lakekeeper's batch check uses\n",
                "tests/unit/test_doors.py": "# LAKEKEEPER parity\n",
                "docs/research.md": "Lakekeeper's console keeps its notifications in the browser.\n",
                "deploy/fixtures/nats/chart/charts/nats/values.yaml": "# vendored upstream: lakekeeper\n",
                "frontend/console/node_modules/pkg/index.js": "// lakekeeper\n",
                "frontend/console/build/app.js": "// lakekeeper\n",
                # The surrogate is written as a single byte, so the file is not UTF-8.
                "scripts/latin1.sh": "# caf\udce9 lakekeeper\n",
                "deploy/hyphen.yaml": "# Lake-keeper\n",
                "chart/templates/build/cyrillic.yaml": "# l\u0430kekeeper\n",
                ".github/zero-width.yml": "# lake\u200bkeeper\n",
                ".dagger/wrapped.go": "// the Lake\n// keeper batch check\n",
                "operator/charts/operator/values.yaml": "# as Lakekeeper's chart does\n",
                "tests/lance_docs/note.md": "as Lakekeeper does\n",
            },
            [
                ".dagger/wrapped.go:1: 'Lake\\n// keeper'",
                ".github/zero-width.yml:1: 'lakekeeper'",
                "chart/templates/build/cyrillic.yaml:1: 'lakekeeper'",
                "deploy/hyphen.yaml:1: 'Lake-keeper'",
                "operator/charts/operator/values.yaml:1: 'Lakekeeper'",
                "scripts/latin1.sh:1: 'lakekeeper'",
                "services/catalog/src/catalog/doors.py:1: 'Lakekeeper'",
                "tests/lance_docs/note.md:1: 'Lakekeeper'",
                "tests/unit/test_doors.py:1: 'LAKEKEEPER'",
            ],
            [f"9 {_REFERENCE_PRODUCT}"],
            id="a-reference-product-in-code",
        ),
        pytest.param(
            {
                "chart/Chart.yaml": "maintainers:\n  - name: Riksarkivet\n",
                "frontend/console/src/app.css": "@import '@riksarkivet/ui/styles.css';\n",
                "frontend/console/vite.config.ts": "import { riksarkivetUi } from 'x';\n",
                "docs/hyphen.md": "Built at Riks-arkivet.\n",
                "docs/cyrillic.md": "R\u0456ksarkivet\n",
                "README.md": (
                    "https://github.com/AI-Riksarkivet/sjobod and `gh issue list -R AI-Riksarkivet/sjobod`\n"
                    "https://ai-riksarkivet.github.io/sjobod/ and ghcr.io/ai-riksarkivet/lance-rest-catalog\n"
                    '"@ui-kit/core": "github:AI-Riksarkivet/ui#abc", "AI-Riksarkivet-ui-efac05b"\n'
                    'REGISTRY = "ghcr.io/ai-riksarkivet"\n'
                    "Copyright 2026 AI-Riksarkivet\n"
                ),
                "chart/charts/nats/values.yaml": "# Riksarkivet\n",
                "lance_docs/lance/index.md": "Riksarkivet\n",
            },
            [
                "README.md:5: 'Riksarkivet'",
                "chart/Chart.yaml:2: 'Riksarkivet'",
                "docs/cyrillic.md:1: 'Riksarkivet'",
                "docs/hyphen.md:1: 'Riks-arkivet'",
                "frontend/console/src/app.css:1: 'riksarkivet'",
                "frontend/console/vite.config.ts:1: 'riksarkivet'",
            ],
            [f"6 {_INSTITUTION}"],
            id="an-institution-outside-an-address",
        ),
        pytest.param(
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
            },
            [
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
            ],
            [f"12 {_FORMER_NAME}"],
            id="the-former-name-in-a-file-or-a-path",
        ),
        pytest.param(
            {
                "deploy/fixtures/nats/chart/templates/bus.yaml": '    dapr.io/enabled: "true"\n',
                ".dagger/engine.go": "// DAPR control plane for the lane\n",
                "scripts/latin1.sh": "# caf\udce9 dapr sidecar\n",
                "pyproject.toml": '"dapr".msg = "banned"\n',
                "docs/adr/0207-the-lakehouse-runs-no-dapr.md": "The lakehouse runs no Dapr.\n",
                "deploy/fixtures/nats/chart/charts/nats/values.yaml": "# dapr\n",
                "operator/main.go": "// the Dapr sidecar\n",
            },
            [
                ".dagger/engine.go:1: 'DAPR'",
                "deploy/fixtures/nats/chart/templates/bus.yaml:1: 'dapr'",
                "operator/main.go:1: 'Dapr'",
                "scripts/latin1.sh:1: 'dapr'",
            ],
            [f"4 {_DAPR}"],
            id="dapr-in-code",
        ),
        pytest.param(
            {"Makefile": f"# dapr\n# {_LOWER}\n# riksarkivet\n# polaris\n"},
            [
                "Makefile:4: 'polaris'",
                "Makefile:3: 'riksarkivet'",
                f"Makefile:2: '{_LOWER}'",
                "Makefile:1: 'dapr'",
            ],
            [f"1 {_REFERENCE_PRODUCT}", f"1 {_INSTITUTION}", f"1 {_FORMER_NAME}", f"1 {_DAPR}"],
            id="every-rule-in-one-run",
        ),
    ],
)
def test_the_lint_reports_each_place_a_refused_name_stands(
    planted: dict[str, str], hits: list[str], says: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for name, text in planted.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8", errors="surrogateescape"))

    assert script("refused_names", monkeypatch).main(["--root", str(tmp_path)]) == 1

    printed = capsys.readouterr()
    assert (printed.out.splitlines(), printed.err.splitlines()) == (hits, says)
