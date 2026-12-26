---
title: Lance's own documentation
description: Where to read the Lance and Lance Namespace documentation Sjöbod is built against, and which version that is.
---

# Lance's own documentation

Sjöbod stores Lance tables and serves the Lance Namespace operations, so what those two projects document is part of its
contract. The repository keeps an unedited copy of both, because upstream changes a page or the specification without a
new version number. A question about Lance is answered from that copy, or by measuring the installed pylance.

| What it covers | Read it at | The copy in the repository |
| --- | --- | --- |
| The file format, the table format and its feature flags | [lance.org/format](https://lance.org/format/) | `lance_docs/lance/format/` |
| Reading and writing, blobs, object stores, tags and branches | [lance.org/guide](https://lance.org/guide/read_and_write/) | `lance_docs/lance/guide/` |
| The catalog and the namespace, their operations and models | [lance.org/format/namespace](https://lance.org/format/namespace/) | `lance_docs/ns_catalog/` |
| The namespace's OpenAPI specification | [spec.yaml](https://github.com/lance-format/lance-namespace/blob/main/docs/src/spec.yaml) | `lance_docs/ns_catalog/spec.yaml` |

**The specification is the contract the catalog serves.** Where the text about the namespace says something else, its REST
paths among them, `spec.yaml` wins. `tests/integration/test_spec_conformance.py` checks that the catalog has a route for
every operation in it.

The links show the newest version, and the copy is older. `lance_docs/PROVENANCE.md` names the commit each part was
taken at, and what the installed pylance does differently from it.
