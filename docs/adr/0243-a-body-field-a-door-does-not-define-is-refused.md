# 0243. A body field a door does not define is refused (2026-12-29)

**Status:** accepted. Extends [ADR 0232](0232-a-request-no-door-can-read-is-400-at-every-door.md) from the query to the body.

## Context

The spec's generated models drop a field they do not know, and the door answers 200 for the request that is left. Measured
through the served app, one request a door:

| Request | What it did |
| --- | --- |
| `update` with a misspelt `predicate` | changed every row |
| `delete`, `update`, `restore`, a column change, a tag or `version/delete` with a misspelt `branch` | acted on main |
| `namespace/create` with misspelt `properties` | made the namespace without the run rule asked for |
| `rename` with `new_namespace` for `new_namespace_id` | renamed the table where it was |
| `access/check` with a misspelt `current_time` | answered for now, not for the moment asked about |

The catalog's own doors and the four that query a table already refused such a field, each by a rule of its own.
`lance_docs/ns_catalog/spec.yaml` does not say what a server does with a field it does not define.

## Decision

- **Every door that reads its body as a model refuses a field the model, or a model inside it, does not define:** 400, code 13,
  each field named in `errors`, before the caller is authorized and before anything is changed. One rule in the router
  (`catalog.api.body_fields`) reads the route's own model, so a new door has it without a line of its own.
- **`schema_metadata/update` reads its body itself,** since the body may be the metadata map. In the form that wraps the map, a
  field beside `metadata` is held to the spec's model in the same way.

## Consequences

- A client written for a later spec is told which field this catalog does not have, where it was answered for another request.
  Moving the installed `lance-namespace` is what admits a field.
- No stock client is refused: every request model holds the fields of `lance_docs/ns_catalog/spec.yaml` and no others, and the
  operations of pylance 12 to 15 and of lancedb 0.41.0 and 0.42.1 send none beside them.
- What a client wants to say beside the spec's fields goes in the request's `context`, a map of text the spec defines.

## Alternatives considered

- **Answer 200 and name the dropped field in a header or a log line.** The rows are changed by then, and nobody reads it.
- **A strict model declared at each door.** The doors that had none were the ones where the harm was done.
