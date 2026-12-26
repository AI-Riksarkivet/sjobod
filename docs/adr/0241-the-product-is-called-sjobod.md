# 0241. The product is called Sjöbod (2026-12-26)

**Status:** accepted.

## Context

The owner asked for a Swedish name that says what the product does, which the one it had until this day did not. A *sjöbod* is the shed by
the water where the nets, the gear and the catch are kept: *sjö* is a lake or the sea, *bod* a store house.

The name is in places a client reads: settings, request headers, the keys on a commit, event types, the API group of the resources in git.
Changing it later would break every client that exists by then. Today there is one, and the running system holds test data.

## Decision

- **People read *Sjöbod*, machines read `sjobod`.** Host names, Kubernetes names, SQL names and settings hold no ö.
- **Everything changes at once, and no former name keeps working beside the new one.** No setting, header, key or event is read under two
  names.
- **The former name stands nowhere in this repository, this record included.** Git's history, closed issues and the releases of before keep
  it: a commit cannot be written again without changing the id of every commit after it.
- **The resources' API group is `sjobod.dev`.** Nothing looks that address up.
- **An installation under the former name is not upgraded.** A Helm release cannot be renamed, the keys on a table's commits are part of the
  table's history, and the permission store names the estate after the product. A new installation starts empty, and the pipelines write
  their tables again.
- **What stays:** the doors' paths, the bus subjects, the images' names, `@ui-kit/core`, the identity provider ids and the estate's own
  warehouse `lance_catalog`.

## Where a client meets the name

| Where | Name |
| --- | --- |
| Settings | `SJOBOD_*` |
| Request headers | `x-sjobod-inputs`, `x-sjobod-job`, `x-sjobod-job-namespace`, `x-sjobod-run-id` |
| Keys on a commit, a table, a namespace or a column | `sjobod.*` |
| The catalog's own tags | `sjobod.clone.`, `sjobod.trash.` |
| Event types and sources | `sjobod.lineage.*`, `sjobod.catalog.control.*`, `sjobod/lineage` |
| Facets of an event | `sjobod_lance`, `sjobod_author`, `sjobod_signature` |
| Dataset and job namespaces, facet schemas | `urn:sjobod:*` |
| Resources in git | `sjobod.dev/v1alpha1` |
| Sign-in clients and audiences | `sjobod-console`, `sjobod-lakehouse`, `sjobod-catalog`, `sjobod-bus`, … |
| The estate in the permission store | `estate:sjobod` |
| Database schemas and roles | `sjobod`, `sjobod_revocation`, `sjobod_catalog`, … |
| Helm release, objects and paths in a container | `sjobod`, `sjobod-*`, `/var/run/secrets/sjobod/` |
| Repository | `AI-Riksarkivet/sjobod` |

## Consequences

- `scripts/the_former_name_is_gone.py` refuses the former name in every file and in every path (`make lint`). It holds the name in rot13, so
  that a search for it finds nothing.
- The lanes that upgrade a previous release start from this change, since no earlier release has the new names.
- An event or a commit written under the former name is not read as provenance by an installation of this one.

## Options not taken

- **The new name on the outside and the former one inside.** A client would still meet the former name in headers, settings, event types and
  tables of the database, and the two names would have to be explained for as long as the product lives.
- **Reading both names for a while.** Nobody outside the owner's own system runs the product, so it would serve nobody.
