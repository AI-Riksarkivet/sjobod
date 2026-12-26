# 0241. The product is called Sjöbod (2026-12-26)

**Status:** accepted. This record is the one file in which the former name, rask, may stand.

## Context

The owner asked for a Swedish name that says what the product does. *Rask* means quick and says nothing about it. A *sjöbod* is the shed by
the water where the nets, the gear and the catch are kept: *sjö* is a lake or the sea, *bod* a store house.

The name is in places a client reads: settings, request headers, the keys on a commit, event types, the API group of the resources in git.
Changing it later would break every client that exists by then. Today there is one, and the running system holds test data.

## Decision

- **People read *Sjöbod*, machines read `sjobod`.** Host names, Kubernetes names, SQL names and settings hold no ö.
- **Everything changes in one commit, and no former name keeps working beside the new one.** No setting, header, key or event is read under
  two names.
- **The resources' API group is `sjobod.dev`**, a domain the owner holds.
- **An installation under the former name is not upgraded.** A Helm release cannot be renamed, the keys on a table's commits are part of the
  table's history, and the permission store names the estate `estate:rask`. A new installation starts empty, and the pipelines write
  their tables again.
- **What stays:** the doors' paths, the bus subjects, the images' names, `@ui-kit/core`, the identity provider ids and the estate's own
  warehouse `lance_catalog`. Images and charts published under the former name stay where they are.

## What a client changes

| Where | Former name | Name |
| --- | --- | --- |
| Settings | `RASK_*` | `SJOBOD_*` |
| Request headers | `x-rask-inputs`, `x-rask-job`, `x-rask-job-namespace`, `x-rask-run-id` | `x-sjobod-…` |
| Keys on a commit, a table, a namespace or a column | `rask.*` | `sjobod.*` |
| The catalog's own tags | `rask.clone.`, `rask.trash.` | `sjobod.clone.`, `sjobod.trash.` |
| Event types and sources | `rask.lineage.*`, `rask.catalog.control.*`, `rask/lineage` | `sjobod.…`, `sjobod/lineage` |
| Facets of an event | `rask_lance`, `rask_author`, `rask_signature` | `sjobod_…` |
| Dataset and job namespaces, facet schemas | `urn:rask:*` | `urn:sjobod:*` |
| Resources in git | `rask.dev/v1alpha1` | `sjobod.dev/v1alpha1` |
| Sign-in clients and audiences | `rask-console`, `rask-lakehouse`, `rask-catalog`, `rask-bus`, … | `sjobod-…` |
| The estate in the permission store | `estate:rask` | `estate:sjobod` |
| Database schemas and roles | `rask`, `rask_revocation`, `rask_catalog`, … | `sjobod`, `sjobod_…` |
| Helm release, objects and paths in a container | `rask`, `rask-*`, `/var/run/secrets/rask/` | `sjobod`, `sjobod-*`, `/var/run/secrets/sjobod/` |
| Repository | `AI-Riksarkivet/rask` | `AI-Riksarkivet/sjobod` |

## Consequences

- `scripts/the_former_name_is_gone.py` refuses the former name in every other file and in every path (`make lint`).
- The lanes that upgrade a previous release start from this change, since no earlier release has the new names.
- An event or a commit written under the former name is not read as provenance by an installation of this one.

## Options not taken

- **The new name on the outside and the former one inside.** A client would still meet the former name in headers, settings, event types and
  tables of the database, and the two names would have to be explained for as long as the product lives.
- **Reading both names for a while.** Nobody outside the owner's own system runs the product, so it would serve nobody.
