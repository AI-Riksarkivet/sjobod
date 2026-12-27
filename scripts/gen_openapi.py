#!/usr/bin/env python
"""Write `docs/catalog-openapi.json` from the catalog's FastAPI app (`make openapi`).

CI fails when the committed spec differs from the routes. The environment set below only lets `Settings` be built at
import: no app starts, so nothing is dialled.
"""

import json
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI


os.environ.setdefault("LANCE_S3_ACCESS_KEY_ID", "spec")
os.environ.setdefault("LANCE_S3_SECRET_ACCESS_KEY", "spec")
os.environ.setdefault("SJOBOD_DATABASE_HOST", "spec")
os.environ.setdefault("SJOBOD_DATABASE_NAME", "spec")
os.environ.setdefault("SJOBOD_DATABASE_CREDENTIALS_DIR", "spec")
os.environ.setdefault("SJOBOD_DATABASE_ROLE", "sjobod_catalog")

_SPEC = Path(__file__).resolve().parents[1] / "docs" / "catalog-openapi.json"


def _dump(app: FastAPI, path: Path) -> int:
    """Write the app's spec to `path` and return how many paths it holds. An interrupted run leaves the old file whole."""
    spec = app.openapi()
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False) as staged:
        staged.write(json.dumps(spec, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
    staged_path = Path(staged.name)
    staged_path.chmod(0o644)  # a temporary file is created 0600
    staged_path.replace(path)
    return len(spec.get("paths", {}))


def main() -> None:
    from catalog.main import app

    print(f"wrote docs/{_SPEC.name} ({_dump(app, _SPEC)} paths)")


if __name__ == "__main__":
    main()
